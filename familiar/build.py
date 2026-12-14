"""The active build file, kept on the Deck and updated by Familiar itself.

The live build file is ~/.config/familiar/builds/<active_build>.md. On first use it
is copied from the repo's builds/ folder; after that the Deck's copy is the one that
counts, and the repo copy is only a starting point.

When an item comparison shows an item marked Equipped that the build file does not
name, the player has swapped gear. Familiar then rewrites that slot's line in the
build file from the screenshot, keeping a dated copy of the old file in history/.

A build review also returns updates from its screens (review_changes): a new
"Current stats" section and line edits to what the character has now, such as the
paragon setup, skills and controller layout. Gear lines and the glyph list are left
to their own updates.
"""

import json
import re
import shutil
import sys
import threading
import time
from pathlib import Path

import llm
import paths
import review
import usage

CONFIG_DIR = paths.CONFIG
BUILDS_DIR = CONFIG_DIR / "builds"
REPO_BUILDS = Path(__file__).resolve().parent.parent / "builds"
SEEN_FILE = CONFIG_DIR / "gear_seen.json"  # when each item was last seen marked Equipped
SEEN_DAYS = 7
TEMPLATE = "_template.md"  # a new build starts from this; reviews and gear swaps fill it
PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "gear_update.md"

UPDATE_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["replace", "add", "no_change"]},
        "old_line": {"type": "string"},
        "new_line": {"type": "string"},
        "slot": {"type": "string"},
    },
    "required": ["action", "old_line", "new_line", "slot"],
    "additionalProperties": False,
}
GEAR_HEADING = "## Current gear"
STATS_HEADING = "## Current stats"
# Sections a build review may not edit: they have their own updates.
REVIEW_LOCKED = (GEAR_HEADING, "## Glyphs owned")

REVIEW_UPDATE_SCHEMA = {
    "type": "object",
    "properties": {
        "same_loadout": {"type": "boolean"},
        "title": {"type": "string"},
        "stats_section": {"type": "string"},
        "new_sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "heading": {"type": "string"},
                    "lines": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["heading", "lines"],
                "additionalProperties": False,
            },
        },
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": {"type": "string"},
                    "action": {"type": "string", "enum": ["replace", "add"]},
                    "old_line": {"type": "string"},
                    "new_line": {"type": "string"},
                },
                "required": ["section", "action", "old_line", "new_line"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["same_loadout", "title", "stats_section", "new_sections", "edits"],
    "additionalProperties": False,
}
# A build review's reply plus the updates for the build file (review_changes).
BUILD_REVIEW_SCHEMA = {
    **review.REVIEW_SCHEMA,
    "properties": {**review.REVIEW_SCHEMA["properties"], "build_file": REVIEW_UPDATE_SCHEMA},
    "required": [*review.REVIEW_SCHEMA["required"], "build_file"],
}

_lock = threading.Lock()       # one update at a time
_seed_lock = threading.Lock()  # one first copy at a time (gear checks read in parallel)


def path(cfg: dict, builds_dir: Path | None = None, repo_builds: Path | None = None,
         name: str | None = None) -> Path:
    """The live build file, copied from the repo the first time. name picks another
    build file than the active one, such as the target build. An active build the repo
    does not have starts from the template, for reviews and gear swaps to fill in."""
    builds_dir = builds_dir or BUILDS_DIR
    live = builds_dir / f"{name or cfg['active_build']}.md"
    if live.exists():
        return live
    with _seed_lock:
        seed = (repo_builds or REPO_BUILDS) / live.name
        if not seed.exists() and name is None:
            seed = (repo_builds or REPO_BUILDS) / TEMPLATE
        if not live.exists() and seed.exists():
            builds_dir.mkdir(parents=True, exist_ok=True)
            tmp = live.with_suffix(".seed")
            shutil.copy2(seed, tmp)
            tmp.replace(live)
    return live


def read(cfg: dict) -> str:
    live = path(cfg)
    return live.read_text() if live.exists() else "(no build file)"


def read_target(cfg: dict) -> str | None:
    """The target build: the one the player is collecting gear for in an Armory loadout,
    not wearing yet. None when there is none."""
    name = cfg.get("target_build")
    if not name:
        return None
    live = path(cfg, name=name)
    return live.read_text() if live.exists() else None


def files(cfg: dict) -> list[Path]:
    """The build files worth keeping: the active one, and the target build if set."""
    out = [path(cfg)]
    if cfg.get("target_build"):
        out.append(path(cfg, name=cfg["target_build"]))
    return out


def updated_at(cfg: dict) -> float | None:
    """When the build file last changed, for the screenshot cleanup."""
    live = path(cfg)
    return live.stat().st_mtime if live.exists() else None


def write(live: Path, text: str) -> Path:
    """Replace the build file, keeping the old one in history/. Returns the backup."""
    history = live.parent / "history"
    history.mkdir(parents=True, exist_ok=True)
    backup = history / f"{live.stem}-{time.strftime('%Y%m%d-%H%M%S')}.md"
    shutil.copy2(live, backup)
    tmp = live.with_suffix(".part")
    tmp.write_text(text)
    tmp.replace(live)
    return backup


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def worn(text: str) -> str:
    """What the gear section says is worn: its lines, minus any "Replaced ..." note
    about the item that was there before. Falls back to the whole file."""
    lines = text.split("\n")
    start = next((i for i, line in enumerate(lines) if line.startswith(GEAR_HEADING)), None)
    if start is None:
        return text
    out = []
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        out.append(re.split(r"\bReplaced\b", line, maxsplit=1)[0])
    return "\n".join(out)


def names_item(text: str, name: str) -> bool:
    """True if the build file's gear section names this item as worn (case and
    punctuation ignored)."""
    key = _words(name)
    return bool(key) and key in _words(worn(text))


def apply(text: str, change: dict) -> str | None:
    """The build file with the change made, or None if it cannot be applied safely."""
    new = change["new_line"].strip()
    if change["action"] == "no_change" or not new.startswith("- ") or "\n" in new:
        return None
    lines = text.split("\n")
    if change["action"] == "replace":
        old = change["old_line"].strip()
        hits = [i for i, line in enumerate(lines) if line.strip() == old]
        if len(hits) != 1 or not old.startswith("- "):
            return None
        lines[hits[0]] = new
        return "\n".join(lines)
    # add: a slot the gear section does not have yet, at the end of that section
    start = next((i for i, line in enumerate(lines) if line.startswith(GEAR_HEADING)), None)
    if start is None:  # no gear section yet: start one at the end
        while lines and not lines[-1].strip():
            lines.pop()
        return "\n".join([*lines, "", GEAR_HEADING, new, ""])
    end = start + 1
    while end < len(lines) and not lines[end].startswith("## "):
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    lines.insert(end, new)
    return "\n".join(lines)


def section_bounds(lines: list[str], heading: str) -> tuple[int, int] | None:
    """(heading line, end) of the one section whose heading starts with heading."""
    heading = heading.strip()
    hits = [i for i, line in enumerate(lines)
            if line.startswith("## ") and line.lower().startswith(heading.lower())]
    if len(hits) != 1 or not heading.startswith("## "):
        return None
    start = hits[0]
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
               len(lines))
    return start, end


def edit_section(text: str, edit: dict) -> str | None:
    """The build file with one line replaced or added inside the named section, or None
    if it cannot be done safely."""
    section, new = edit["section"].strip(), edit["new_line"].strip()
    if (not new or "\n" in new or not new.startswith(("- ", "|"))
            or any(section.lower().startswith(h.lower()) for h in REVIEW_LOCKED)):
        return None
    lines = text.split("\n")
    bounds = section_bounds(lines, section)
    if bounds is None:
        return None
    start, end = bounds
    if edit["action"] == "replace":
        old = edit["old_line"].strip()
        hits = [i for i in range(start + 1, end) if lines[i].strip() == old]
        if len(hits) != 1 or not old:
            return None
        lines[hits[0]] = new
        return "\n".join(lines)
    if not new.startswith("- "):
        return None
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    lines.insert(end, new)
    return "\n".join(lines)


def replace_section(text: str, heading: str, block: str) -> str:
    """The build file with the section starting with heading replaced by block, or
    block added at the end if there is no such section."""
    lines = text.rstrip("\n").split("\n")
    new = block.strip().split("\n")
    bounds = section_bounds(lines, heading)
    if bounds is None:
        return "\n".join(lines) + "\n\n" + "\n".join(new) + "\n"
    start, end = bounds
    rest = lines[end:]
    return "\n".join(lines[:start] + new + ([""] + rest if rest else [])) + "\n"


def review_changes(text: str, update: dict) -> tuple[str, list[str], int]:
    """Apply a build review's updates. Returns the new text, what changed, and how many
    edits were skipped."""
    done, skipped = [], 0
    if not update.get("same_loadout", False):
        return text, done, (len(update.get("edits", [])) + len(update.get("new_sections", []))
                            + bool(update.get("stats_section")))
    title = update.get("title", "").strip()
    first = text.split("\n", 1)[0]
    if title:
        if title.startswith("# ") and "\n" not in title and "<" in first:
            text = title + text[len(first):]
            done.append("title")
        else:
            skipped += 1
    for section in update.get("new_sections", []):
        heading = section["heading"].strip()
        body = [ln.strip() for ln in section["lines"] if ln.strip()]
        lines = text.split("\n")
        name = heading.split(" (")[0]
        bounds = section_bounds(lines, name)
        # a section the file already has with content: change it with edits instead
        exists = (any(ln.lower().startswith(name.lower()) for ln in lines if ln.startswith("## "))
                  and (bounds is None
                       or any(ln.strip() for ln in lines[bounds[0] + 1:bounds[1]])))
        if (not heading.startswith("## ") or "\n" in heading or exists or not body
                or any(heading.lower().startswith(h.lower()) for h in REVIEW_LOCKED)
                or not all(ln.startswith(("- ", "|")) and "\n" not in ln for ln in body)):
            skipped += 1
            continue
        text = replace_section(text, heading, "\n".join([heading, *body]))
        done.append(name.lstrip("# ").lower())
    stats = update.get("stats_section", "").strip()
    if stats:
        if stats.startswith(STATS_HEADING) and "\n- " in stats:
            text = replace_section(text, STATS_HEADING, stats)
            done.append("current stats")
        else:
            skipped += 1
    for edit in update.get("edits", []):
        new = edit_section(text, edit)
        if new is None or new == text:
            skipped += 1
            continue
        text = new
        done.append(edit["section"].strip().lstrip("# ").split(" (")[0].lower())
    return text, done, skipped


def update_from_review(cfg: dict, update: dict) -> str | None:
    """Write a build review's updates into the active build file, keeping the old file
    in history/. Returns a log line, or None if nothing changed."""
    if not cfg.get("build_updates", True) or not update:
        return None
    with _lock:
        live = path(cfg)
        if not live.exists():
            return None
        old = live.read_text()
        text, done, skipped = review_changes(old, update)
        if not update.get("same_loadout", False):
            return "build file left alone: the screens look like another loadout"
        if text == old:
            return f"build file: nothing to update ({skipped} skipped)" if skipped else None
        backup = write(live, text)
    names = ", ".join(dict.fromkeys(done))
    extra = f", {skipped} skipped" if skipped else ""
    return f"build file updated from the review: {names}{extra}; old file in {backup.name}"


def today() -> str:
    t = time.localtime()
    return f"{time.strftime('%b', t)} {t.tm_mday}, {t.tm_year}"


def note_seen(name: str, path: Path | None = None, now: float | None = None) -> None:
    """Remember that this item was just seen marked Equipped."""
    path = path or SEEN_FILE
    try:
        seen = json.loads(path.read_text())
    except (OSError, ValueError):
        seen = {}
    seen[name.strip()] = now or time.time()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(seen, indent=1))
    except OSError:
        pass


def recently_seen(path: Path | None = None, now: float | None = None,
                  days: float = SEEN_DAYS) -> list[str]:
    """Items seen marked Equipped in the last few days, newest first."""
    try:
        seen = json.loads((path or SEEN_FILE).read_text())
    except (OSError, ValueError):
        return []
    now = now or time.time()
    fresh = [(t, n) for n, t in seen.items()
             if isinstance(t, (int, float)) and now - t <= days * 86400]
    return [n for t, n in sorted(fresh, reverse=True)]


def ask_update(client, cfg: dict, text: str, image: Path,
               equipped: str) -> tuple[dict, float | None]:
    others = [n for n in recently_seen() if _words(n) != _words(equipped)]
    seen = (f" Other items seen marked Equipped in the last {SEEN_DAYS} days, so still worn: "
            + "; ".join(others) + "." if others else "")
    ask = f'The item marked Equipped on this screen is "{equipped}". Today is {today()}.{seen}'
    reply = llm.json_reply(client, kind="gear_update", model=cfg["review_model"],
                           schema=UPDATE_SCHEMA, content=[image, ask], effort="medium",
                           system=f"{PROMPT.read_text()}\n\n# The build file now\n\n{text}",
                           cache=False, max_tokens=cfg["review_max_tokens"],
                           what="gear update")
    return reply.data, reply.cost


class SwapWatch:
    """Notices gear swaps in item comparisons and updates the build file in the
    background. Each equipped item is checked at most once per watcher run."""

    def __init__(self, client, cfg: dict):
        self.client = client
        self.cfg = cfg
        self.checked: set[str] = set()

    def seen(self, image: Path, equipped: str) -> bool:
        """Call with the Equipped item's name from an item comparison. Returns True if
        it started an update."""
        key = _words(equipped)
        if key:
            note_seen(equipped)
        if not self.cfg.get("build_updates", True) or not key or key in self.checked:
            return False
        self.checked.add(key)
        if names_item(read(self.cfg), equipped):
            return False
        threading.Thread(target=self.update, args=(image, equipped), daemon=True).start()
        return True

    def update(self, image: Path, equipped: str) -> None:
        try:
            with _lock:
                live = path(self.cfg)
                text = live.read_text()
                if names_item(text, equipped):
                    return
                change, dollars = ask_update(self.client, self.cfg, text, image, equipped)
                updated = apply(text, change)
                if updated is None:
                    self.checked.discard(_words(equipped))  # try again on a later snap
                    print(f"familiar: build file: no change for {equipped} "
                          f"({change['action']}, {usage.money(dollars)})", flush=True)
                    return
                backup = write(live, updated)
            print(f"familiar: build file: {change['slot']} is now {equipped} "
                  f"({usage.money(dollars)}; old file in {backup.name})", flush=True)
        except Exception as e:  # never stop the watcher over this
            print(f"familiar: build file update: {e}", file=sys.stderr, flush=True)
