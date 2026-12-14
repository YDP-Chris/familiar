"""Spoken cues while playing, worked out on the Deck with no API call.

Focus line: when the game starts, Familiar says the top change from the last recap.

Cooldown cues: the build file's controller layout says which skill is on which
button, and its skill lines say each skill's cooldown. The first press of a cued
button starts the timer; presses while it runs are ignored, because the skill was
still on cooldown. When the timer ends, Familiar says "Wrath is up." once, in a
fight: right away if one is on, or when the next one starts. A new session starts
with every cued skill ready, so the first fight gets a cue too.

Cooldown reduction can bring a skill back sooner than its listed cooldown, so a cue
can be late, never early. Only the controller is read; nothing is sent to the game.
"""

import json
import re
import threading
from pathlib import Path

# Controller layout names in the build file -> button names in session.py.
LAYOUT_BUTTONS = {
    "A": "A", "B": "B", "X": "X", "Y": "Y",
    "RB": "R1", "LB": "L1", "RT": "R2", "LT": "L2",
    "R1": "R1", "L1": "L1", "R2": "R2", "L2": "L2",
}
COOLDOWN = re.compile(r"(\d+(?:\.\d+)?)\s*second cooldown", re.I)


def cooldowns(build_text: str) -> dict[str, tuple[str, float]]:
    """{button: (skill, seconds)} for skills on the controller layout whose skill line
    in the build file gives a cooldown."""
    lines = build_text.split("\n")
    layout: dict[str, str] = {}
    in_layout = False
    for line in lines:
        if line.startswith("## "):
            in_layout = line.lower().startswith("## controller layout")
            continue
        m = re.match(r"\s*-\s*([A-Za-z0-9]+):\s*(.+?)\s*$", line)
        if in_layout and m and m.group(1).upper() in LAYOUT_BUTTONS:
            layout[LAYOUT_BUTTONS[m.group(1).upper()]] = m.group(2).rstrip(".")
    found = {}
    for button, skill in layout.items():
        for line in lines:
            if skill.lower() in line.lower() and (m := COOLDOWN.search(line)):
                found[button] = (skill, float(m.group(1)))
                break
    return found


def short_name(skill: str) -> str:
    """What to call the skill out loud: the name up to " of ", so "Wrath of the
    Berserker" is "Wrath" and "War Cry" stays "War Cry"."""
    return skill.split(" of ", 1)[0].strip() or skill


class CooldownCue:
    def __init__(self, skill: str, seconds: float):
        self.skill = skill
        self.seconds = seconds
        self.ready_at = 0.0   # ready from the start
        self.cued = False     # said already for this ready spell

    def press(self, t: float) -> None:
        if t >= self.ready_at:  # a press while cooling down did nothing in game
            self.ready_at = t + self.seconds
            self.cued = False

    def due(self, now: float, fighting: bool) -> bool:
        if fighting and not self.cued and now >= self.ready_at:
            self.cued = True
            return True
        return False


class Cues:
    """The cooldown cues for one build file. Thread safe: presses come from the
    controller thread, due() from the watcher's loop."""

    def __init__(self, buttons: list[str]):
        self.buttons = {LAYOUT_BUTTONS.get(b.upper(), b) for b in buttons}
        self.lock = threading.Lock()
        self.cues: dict[str, CooldownCue] = {}
        self.source = None

    def load(self, build_text: str) -> None:
        """Read the cooldowns from the build file, if it changed. Keeps running timers."""
        if build_text == self.source:
            return
        self.source = build_text
        with self.lock:
            old, self.cues = self.cues, {}
            for button, (skill, seconds) in cooldowns(build_text).items():
                if button in self.buttons:
                    cue = CooldownCue(skill, seconds)
                    if button in old and old[button].skill == skill:
                        cue.ready_at, cue.cued = old[button].ready_at, old[button].cued
                    self.cues[button] = cue

    def reset(self) -> None:
        """A new session: every skill is ready and gets a cue at the first fight."""
        with self.lock:
            for cue in self.cues.values():
                cue.ready_at, cue.cued = 0.0, False

    def press(self, name: str, t: float, after_menu: bool) -> None:
        if after_menu:
            return  # moving through a menu, not casting
        with self.lock:
            if name in self.cues:
                self.cues[name].press(t)

    def due(self, now: float, fighting: bool) -> list[str]:
        with self.lock:
            return [f"{short_name(c.skill)} is up." for c in self.cues.values()
                    if c.due(now, fighting)]

    def describe(self) -> str:
        with self.lock:
            return ", ".join(f"{b} {c.skill} {c.seconds:g} s" for b, c in self.cues.items())


def focus_line(recap_file: Path) -> str | None:
    """The top change from the last recap, to say when the game starts."""
    try:
        toast = str(json.loads(recap_file.read_text()).get("toast") or "").strip()
    except (OSError, ValueError):
        return None
    return f"From your last recap: {toast}" if toast else None
