"""Settings changed from the Decky plugin's panel, on top of config.toml.

The panel writes ~/.config/familiar/settings.json; the watcher reads it on start
and again whenever it changes, so nothing restarts. config.toml stays the base
and is never rewritten. Unknown keys and wrong types are ignored.

The watcher also writes ~/.cache/familiar/status.json every few seconds, so the
panel can tell whether Familiar is running and whether the API key works.
"""

import json
import os
import re
import time
from pathlib import Path

import paths

SETTINGS_FILE = paths.CONFIG / "settings.json"
STATUS_FILE = paths.CACHE / "status.json"

# Answer quality: the model for live answers. Effort stays low for speed.
QUALITY = {
    "fast": "claude-haiku-5-5",
    "balanced": "claude-sonnet-5-5",
    "best": "claude-opus-5-5",
}
BUILD_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,59}$")  # a file in builds/, without .md
SWITCHES = ("speak", "banner", "voice_enabled", "cleanup", "recap")


def load(path: Path = SETTINGS_FILE) -> dict:
    """The panel's settings that are valid; {} if the file is missing or broken."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out = {}
    if raw.get("quality") in QUALITY:
        out["quality"] = raw["quality"]
    for key in SWITCHES:
        if isinstance(raw.get(key), bool):
            out[key] = raw[key]
    name = raw.get("player_name")
    if isinstance(name, str) and len(name.strip()) <= 40:
        out["player_name"] = name.strip()
    for key in ("active_build", "target_build"):  # "" for active means config.toml's
        value = raw.get(key)
        if isinstance(value, str) and (value == "" or BUILD_NAME.match(value)):
            out[key] = value
    cap = raw.get("monthly_cap")
    if isinstance(cap, (int, float)) and not isinstance(cap, bool) and cap >= 0:
        out["monthly_cap"] = float(cap)
    return out


def apply(cfg: dict, base: dict, path: Path = SETTINGS_FILE) -> dict:
    """Reset cfg to base, then lay the panel's settings over it. Changes cfg in place,
    so every part of the watcher holding it sees the new values."""
    s = load(path)
    cfg.clear()
    cfg.update(base)
    if "quality" in s:
        cfg["model"] = QUALITY[s["quality"]]
    for key in SWITCHES:
        if key in s:
            cfg[key] = s[key]
    if "monthly_cap" in s:
        cfg["monthly_cap"] = s["monthly_cap"]
    if "player_name" in s:
        cfg["player_name"] = s["player_name"]
    if s.get("active_build"):
        cfg["active_build"] = s["active_build"]
    if "target_build" in s:
        cfg["target_build"] = s["target_build"]
    if cfg.get("target_build") and cfg["target_build"] == cfg.get("active_build"):
        cfg["target_build"] = ""
    return s


def mtime(path: Path = SETTINGS_FILE) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def write_status(status: dict, path: Path = STATUS_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps({**status, "ts": time.time(), "pid": os.getpid()}))
    tmp.replace(path)
