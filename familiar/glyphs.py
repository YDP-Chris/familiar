"""The glyph catalog: every glyph the character owns, one entry per glyph.

A glyph's icon is too small to read on the board, so the player opens each glyph's
tooltip in the paragon glyph tab and snaps it. Each glyph tooltip is read once more
(a small structured call) into ~/.config/familiar/glyphs.json, keyed by glyph name:
snapping a glyph again replaces its entry, so the list never holds duplicates and a
glyph that leveled up shows its new level.

The list is written into the build file as a "## Glyphs owned" section (the old file
kept in history/, as for a gear swap), so every live answer, review and recap sees
it and the backup after a recap carries it off the Deck.
"""

import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import build
import llm
import usage

CATALOG_FILE = build.CONFIG_DIR / "glyphs.json"
HEADING = "## Glyphs owned"

GLYPH_SCHEMA = {
    "type": "object",
    "properties": {
        "glyph": {"type": "boolean"},
        "name": {"type": "string"},
        "rarity": {"type": "string", "enum": ["Magic", "Rare", "Legendary", "Mythic", ""]},
        "level": {"type": "integer"},
        "radius": {"type": "integer"},
        "bonus": {"type": "string"},
        "additional": {"type": "string"},
        "requirement": {"type": "string"},
        "legendary": {"type": "string"},
    },
    "required": ["glyph", "name", "rarity", "level", "radius", "bonus", "additional",
                 "requirement", "legendary"],
    "additionalProperties": False,
}
FIELDS = ["name", "rarity", "level", "radius", "bonus", "additional", "requirement",
          "legendary"]
ASK = (
    "If a Diablo 4 glyph tooltip is open on this screen, copy it: name; rarity, the word "
    "before \"Glyph\"; level; radius, the Radius Size number; bonus, what it grants to nodes "
    "in range; additional, the Additional Bonus text; requirement, the Required (purchased "
    "in range) numbers and attribute, such as \"34 / +25 Dexterity\"; legendary, the "
    "Legendary Bonus text, then \"Active.\" or \"Locked until level N.\" and nothing more. "
    "Copy numbers exactly as shown. If no glyph tooltip is open, glyph=false and leave the "
    "rest empty or 0.")

_lock = threading.Lock()  # one catalog write at a time


def key(name: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", name.lower()))


def load(path: Path | None = None) -> list[dict]:
    try:
        data = json.loads((path or CATALOG_FILE).read_text())
    except (OSError, ValueError):
        return []
    return [g for g in data if isinstance(g, dict) and key(g.get("name", ""))] \
        if isinstance(data, list) else []


def save(catalog: list[dict], path: Path | None = None) -> None:
    path = path or CATALOG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(catalog, indent=1) + "\n")
    tmp.replace(path)


def merge(catalog: list[dict], read: list[dict]) -> list[dict]:
    """The catalog with these reads in, one entry per glyph name. A newer read of a
    glyph replaces the older one. Sorted by level, highest first, then by name."""
    by_key = {key(g["name"]): g for g in catalog}
    for g in sorted(read, key=lambda g: g.get("seen", 0)):
        by_key[key(g["name"])] = g
    return sorted(by_key.values(), key=lambda g: (-int(g.get("level") or 0), g["name"]))


def section(catalog: list[dict], day: str) -> str:
    """The build file's glyph section."""
    lines = [f"{HEADING} ({len(catalog)}, from glyph tooltips, updated {day})",
             "Every glyph the character owns, one line each. Socketed ones are marked on "
             "the paragon notes above; this list is what is on hand to socket or level."]
    for g in catalog:
        head = f"- {g['name']} ({g['rarity'] or 'glyph'}, level {g['level']}, radius {g['radius']})"
        parts = [p.strip().rstrip(".") for p in (g.get("bonus"), g.get("additional"))
                 if p and p.strip()]
        if g.get("requirement"):
            parts.append(f"Needs {g['requirement'].strip()} in range")
        if g.get("legendary"):
            parts.append(f"Legendary bonus: {g['legendary'].strip().rstrip('.')}")
        lines.append(f"{head}: {'. '.join(parts)}." if parts else head)
    return "\n".join(lines)


def with_section(text: str, new: str) -> str:
    """The build file with its glyph section replaced, or added at the end."""
    lines = text.rstrip("\n").split("\n")
    start = next((i for i, line in enumerate(lines) if line.startswith(HEADING)), None)
    if start is None:
        return "\n".join(lines) + "\n\n" + new + "\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
               len(lines))
    rest = lines[end:]
    return "\n".join(lines[:start] + new.split("\n") + ([""] + rest if rest else [])) + "\n"


def read_glyph(client, cfg: dict, image: Path) -> dict | None:
    """The glyph on this screenshot, or None if no glyph tooltip is open."""
    reply = llm.json_reply(client, kind="glyph", model=cfg["glyph_model"], schema=GLYPH_SCHEMA,
                           content=[image, ASK], max_tokens=2000, what="glyph read")
    data = reply.data
    if not data["glyph"] or not key(data["name"]):
        return None
    out = {f: data[f] for f in FIELDS}
    out["name"] = data["name"].strip()
    out["seen"] = image.stat().st_mtime
    out["cost"] = reply.cost
    return out


class GlyphWatch:
    """Reads glyph tooltips into the catalog in the background, a batch at a time."""

    def __init__(self, client, cfg: dict):
        self.client = client
        self.cfg = cfg

    def seen(self, images: list[Path]) -> bool:
        if not self.cfg.get("glyph_catalog", True) or not images:
            return False
        threading.Thread(target=self.update, args=(list(images),), daemon=True).start()
        return True

    def update(self, images: list[Path]) -> None:
        try:
            def one(image: Path) -> dict | None:
                try:
                    return read_glyph(self.client, self.cfg, image)
                except Exception as e:
                    print(f"familiar: glyph {image.name}: {e}", file=sys.stderr, flush=True)
                    return None

            with ThreadPoolExecutor(max_workers=self.cfg.get("burst_workers", 8)) as pool:
                read = [g for g in pool.map(one, images) if g]
            dollars = sum(g.pop("cost") or 0.0 for g in read)
            if not read:
                print(f"familiar: glyphs: none read from {len(images)} screens "
                      f"({usage.money(dollars)})", flush=True)
                return
            with _lock, build._lock:
                catalog = merge(load(), read)
                save(catalog)
                live = build.path(self.cfg)
                text = live.read_text() if live.exists() else ""
                updated = with_section(text, section(catalog, build.today()))
                note = "build file unchanged"
                if live.exists() and updated != text:
                    backup = build.write(live, updated)
                    note = f"build file updated, old file in {backup.name}"
            names = ", ".join(f"{g['name']} {g['level']}" for g in read)
            print(f"familiar: glyphs: read {names}; {len(catalog)} owned; {note} "
                  f"({usage.money(dollars)})", flush=True)
        except Exception as e:  # never stop the watcher over this
            print(f"familiar: glyph catalog: {e}", file=sys.stderr, flush=True)
