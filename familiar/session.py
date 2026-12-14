"""Play session recorder for the recap after playing.

Familiar already reads every controller report for the grips. This module keeps a
log of the game buttons pressed (never the joysticks, never Familiar's own grips),
finds the fights in it (bursts of combat buttons), and turns it into a short summary
for the recap: how often each button was used, in each fight and overall.

The raw log stays on the Deck, saved to ~/.cache/familiar/session.json every few
seconds so a watcher restart does not lose the session, and is dropped after the
recap; only the summary is sent to Claude. It only reads the controller; it never
sends input.
"""

import json
import os
import threading
import time
from pathlib import Path

# Deck controller report (64 bytes, header 01 00 09): (byte, mask) for each button.
# Bytes 8-11 and 12-15 are two little-endian button words; L4, R4, L5 and R5 are
# confirmed on Chris's Deck, the rest follow the same layout.
BUTTONS = {
    "R2": (8, 0x01), "L2": (8, 0x02), "R1": (8, 0x04), "L1": (8, 0x08),
    "Y": (8, 0x10), "B": (8, 0x20), "X": (8, 0x40), "A": (8, 0x80),
    "Up": (9, 0x01), "Right": (9, 0x02), "Left": (9, 0x04), "Down": (9, 0x08),
    "View": (9, 0x10), "Menu": (9, 0x40),
    "Left pad click": (10, 0x02), "Right pad click": (10, 0x04),
    "L3": (10, 0x40), "R3": (11, 0x04),
}
# Buttons that mean a fight is on: the skill bar, evade and potion live here.
COMBAT = {"A", "B", "X", "Y", "R1", "R2", "L1", "L2", "R3", "L3"}

FIGHT_GAP = 8.0         # seconds without combat presses that end a fight
MENU_BUTTONS = {"View", "Menu"}  # open the map, character screen or game menu
MENU_SECONDS = 20.0     # combat-button presses this soon after a menu opens are menu use
FIGHT_MIN_PRESSES = 6   # combat presses that make a burst a fight
HEADER = b"\x01\x00\x09"


def pressed(report: bytes, held: dict[str, bool]) -> list[str]:
    """Buttons that went down in this report. Updates held."""
    if len(report) < 16 or not report.startswith(HEADER):
        return []
    down = []
    for name, (byte, mask) in BUTTONS.items():
        now = bool(report[byte] & mask)
        if now and not held.get(name):
            down.append(name)
        held[name] = now
    return down


def find_fights(events: list[tuple[float, str]]) -> list[tuple[float, float]]:
    """(start, end) of each burst of combat presses, leaving out menu use: face
    buttons pressed soon after View or Menu are moving through a menu."""
    fights, start, last, count = [], None, 0.0, 0
    menu_at = float("-inf")
    for t, name in events:
        if name in MENU_BUTTONS:
            menu_at = t
            continue
        if name not in COMBAT or t - menu_at <= MENU_SECONDS:
            continue
        if start is not None and t - last > FIGHT_GAP:
            if count >= FIGHT_MIN_PRESSES:
                fights.append((start, last))
            start, count = None, 0
        if start is None:
            start = t
        last, count = t, count + 1
    if start is not None and count >= FIGHT_MIN_PRESSES:
        fights.append((start, last))
    return fights


def summarize(events: list[tuple[float, str]], start: float, end: float) -> dict:
    """What the recap needs: totals, and per fight the presses of each button, when
    each was first used and the longest stretch without it."""
    counts: dict[str, int] = {}
    for _, name in events:
        counts[name] = counts.get(name, 0) + 1
    found = find_fights(events)
    fights = []
    for i, (f_start, f_end) in enumerate(found, 1):
        inside = [(t, n) for t, n in events if f_start <= t <= f_end]
        per_button: dict[str, dict] = {}
        for t, name in inside:
            b = per_button.setdefault(name, {"presses": 0, "first_at": round(t - f_start, 1),
                                             "_last": f_start, "longest_gap": 0.0})
            b["presses"] += 1
            b["longest_gap"] = max(b["longest_gap"], round(t - b["_last"], 1))
            b["_last"] = t
        for b in per_button.values():
            b["longest_gap"] = max(b["longest_gap"], round(f_end - b.pop("_last"), 1))
        fights.append({
            "fight": i,
            "starts_at_minute": round((f_start - start) / 60, 1),
            "seconds": round(f_end - f_start, 1),
            "buttons": dict(sorted(per_button.items())),
        })
    return {
        "minutes_played": round((end - start) / 60, 1),
        "presses_per_button": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
        "fights": fights,
        "never_pressed_in_fights": sorted(COMBAT - {n for t, n in events
                                                    if any(a <= t <= b for a, b in found)}),
    }


def game_pid(marker: str = "Diablo IV") -> int | None:
    """The lowest process id of the game (it runs under Proton), or None."""
    found = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            continue
        if marker.encode() in cmdline:
            found.append(int(pid))
    return min(found) if found else None


def game_running(marker: str = "Diablo IV") -> bool:
    return game_pid(marker) is not None


def boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def game_launch(pid: int) -> str:
    """One game launch, the same across watcher restarts: boot id and process id."""
    return f"{boot_id()}:{pid}"


class Recorder:
    """Collects button presses from the grip listener's reports, thread safe."""

    def __init__(self, clock=time.time, on_press=None, path: Path | None = None):
        self.clock = clock
        self.path = path  # where the session is saved between watcher restarts
        self._saved = 0   # events in the file
        self.on_press = on_press  # (button, time, right after a menu opened), e.g. cues
        self.lock = threading.Lock()
        self.held: dict[str, bool] = {}
        self.events: list[tuple[float, str]] = []
        self.start: float | None = None
        self.last: float = 0.0
        self._recent: list[float] = []  # combat presses in the last FIGHT_GAP seconds
        self._menu_at = float("-inf")   # last View or Menu press

    def feed(self, report: bytes) -> None:
        names = pressed(report, self.held)
        if not names:
            return
        now = self.clock()
        after_menu = []
        with self.lock:
            if self.start is None:
                self.start = now
            self.last = now
            for name in names:
                self.events.append((now, name))
                if name in MENU_BUTTONS:
                    self._menu_at = now
                elif name in COMBAT and now - self._menu_at > MENU_SECONDS:
                    self._recent.append(now)  # not moving through a map or menu
                after_menu.append(now - self._menu_at <= MENU_SECONDS)
        if self.on_press:
            for name, menu in zip(names, after_menu, strict=True):
                self.on_press(name, now, menu)

    def in_fight(self) -> bool:
        """A fight is on right now: enough combat presses in the last few seconds,
        leaving out presses soon after a menu opens (so fight screenshots are not of
        the map or the inventory)."""
        now = self.clock()
        with self.lock:
            self._recent = [t for t in self._recent if now - t <= FIGHT_GAP]
            return len(self._recent) >= FIGHT_MIN_PRESSES

    def idle_seconds(self) -> float:
        with self.lock:
            return self.clock() - self.last if self.start is not None else 0.0

    def take(self) -> tuple[list[tuple[float, str]], float, float] | None:
        """The session so far (events, start, end), and start a new one."""
        with self.lock:
            if self.path:
                self.path.unlink(missing_ok=True)
                self._saved = 0
            if self.start is None:
                return None
            session = (self.events, self.start, self.last)
            self.events, self.start, self._recent = [], None, []
            return session

    def save(self) -> None:
        """Write the session to its file if it has new presses."""
        if not self.path:
            return
        with self.lock:
            if self.start is None or len(self.events) == self._saved:
                return
            data = {"start": self.start, "last": self.last, "events": self.events}
            self._saved = len(self.events)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(self.path)

    def restore(self) -> int:
        """Pick up a session saved before a restart. Returns the presses restored."""
        if not self.path or not self.path.exists():
            return 0
        try:
            data = json.loads(self.path.read_text())
            events = [(float(t), str(n)) for t, n in data["events"]]
            start, last = float(data["start"]), float(data["last"])
        except (OSError, ValueError, KeyError, TypeError):
            self.path.unlink(missing_ok=True)
            return 0
        with self.lock:
            self.events = events + self.events
            self.start = start if self.start is None else min(start, self.start)
            self.last = max(last, self.last)
            self._saved = len(events)
        return len(events)
