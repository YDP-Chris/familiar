"""Familiar watcher: screenshot in, short build-aware advice out (toast file + voice).

Every screenshot gets a fast live call that also names the kind of screen.
Build screens (stats, equipment, paragon board, skill tree) are collected too:
when two or more arrive close together, they go out as one build review once
the player has not added another for review_idle_seconds.
"""

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path

import backup
import build
import capture
import cleanup
import cues
import glyphs
import llm
import paths
import review
import session
import settings
import tts
import usage

DEFAULT_QUESTION = "What matters on this screen for my build right now?"

HOME = Path.home()
CONFIG_DIR = paths.CONFIG
CACHE_DIR = paths.CACHE
REPO_DIR = Path(__file__).resolve().parent.parent
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}

SCREEN_TYPES = [
    "gameplay",
    "item_tooltip",
    "character_stats",
    "equipment",
    "paragon_board",
    "glyph_tooltip",
    "skill_tree",
    "other",
]
BUILD_SCREENS = {"character_stats", "equipment", "paragon_board", "skill_tree"}

LIVE_SCHEMA = {
    "type": "object",
    "properties": {
        "screen": {"type": "string", "enum": SCREEN_TYPES},
        "text": {"type": "string"},
        "equipped": {"type": "string"},
    },
    "required": ["screen", "text", "equipped"],
    "additionalProperties": False,
}

# Several screenshots snapped in a row (a gear check): each image gets its own call
# with the live prompt, all at once, and Familiar puts the verdicts together.
VERDICTS = ["swap", "keep_yours", "keep_for_target", "salvage", "none"]
ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "screen": {"type": "string", "enum": SCREEN_TYPES},
        "name": {"type": "string"},
        "verdict": {"type": "string", "enum": VERDICTS},
        "reason": {"type": "string"},
        "equipped": {"type": "string"},
    },
    "required": ["screen", "name", "verdict", "reason", "equipped"],
    "additionalProperties": False,
}
ITEM_QUESTION = (
    "This is one of several screens I snapped in a row to compare. Fill in: screen; name, "
    "the new item's name (not the equipped one), or a short name for the screen; verdict: "
    "swap if I should equip the new item, keep_yours if my equipped item is better, salvage "
    "if the new item is worth nothing to this build, none if it is not an item comparison; "
    "reason, under 15 words, the one stat or affix that decides it. The reason must not "
    "repeat the verdict: no \"Keep it.\" or \"Swap it in.\" at the start. equipped: the full "
    "name of the item marked Equipped, exactly as written, or empty if there is none.")
TARGET_QUESTION = (
    " There is also a target build I am collecting gear for, not worn yet. keep_for_target "
    "if the new item is no upgrade now but fits a slot of the target build; then the reason "
    "names that slot and the affix that makes it fit, such as \"Crit Damage ring for the "
    "crit build.\" Only salvage what neither build can use.")
VERDICT_WORDS = {"swap": "Swap it in", "keep_yours": "Keep yours",
                 "keep_for_target": "Keep for later", "salvage": "Salvage"}


def item_question(cfg: dict) -> str:
    return ITEM_QUESTION + (TARGET_QUESTION if cfg.get("target_build") else "")


def load_config() -> dict:
    with open(CONFIG_DIR / "config.toml", "rb") as f:
        cfg = tomllib.load(f)
    cfg.setdefault("model", "claude-sonnet-5-5")
    cfg.setdefault("live_effort", "low")
    cfg.setdefault("max_tokens", 300)
    cfg.setdefault("poll_seconds", 0.5)
    cfg.setdefault("speak", True)
    # On-screen banner in the top left corner (familiar/banner.py, system Python + GTK).
    cfg.setdefault("banner", True)
    # Delete the game's screenshots once the build file is updated (see cleanup.py).
    cfg.setdefault("cleanup", True)
    cfg.setdefault("cleanup_app_ids", ["2344520"])
    cfg.setdefault("cleanup_check_seconds", 600)
    cfg.setdefault("banner_python", "/usr/bin/python3")
    cfg.setdefault("banner_min_seconds", 6)
    cfg.setdefault("banner_max_seconds", 14)
    cfg.setdefault("screenshot_root", str(HOME / ".local/share/Steam/userdata"))
    cfg.setdefault("review_model", "claude-sonnet-5-5")
    cfg.setdefault("review_max_tokens", 32000)
    cfg.setdefault("review_effort", "medium")
    cfg.setdefault("review_idle_seconds", 45)
    cfg.setdefault("review_min_screens", 2)
    cfg.setdefault("review_max_screens", 40)
    # Glyph catalog (glyphs.py): each glyph tooltip is read into a deduped list that
    # becomes the build file's "Glyphs owned" section.
    cfg.setdefault("glyph_catalog", True)
    cfg.setdefault("glyph_model", "claude-sonnet-5-5")
    # Hold-to-talk. Default grip is R4: byte 13, bit 2 (mask 0x04) of the Deck's
    # controller report. Steam Input must bind that grip to Screenshot.
    cfg.setdefault("voice_enabled", True)
    cfg.setdefault("voice_button_byte", 13)
    cfg.setdefault("voice_button_mask", 0x04)
    cfg.setdefault("voice_min_hold_seconds", 0.5)
    cfg.setdefault("voice_match_seconds", 3.0)
    cfg.setdefault("voice_max_hold_seconds", 20)
    # L5 repeats the last answer (banner and voice). Byte 9, bit 7 (mask 0x80).
    # Leave L5 unbound in Steam Input, so the game never sees it.
    cfg.setdefault("repeat_button_byte", 9)
    cfg.setdefault("repeat_button_mask", 0x80)
    # Self-capture: in Game Mode, Familiar takes the screenshot itself on these grips
    # (L4 and R4), so Steam Input needs no binding. Desktop Mode uses Steam's screenshots.
    cfg.setdefault("self_capture", True)
    cfg.setdefault("capture_buttons", [[13, 0x02], [13, 0x04]])
    cfg.setdefault("whisper_model", "base.en")
    cfg.setdefault("whisper_idle_unload_seconds", 600)
    # Stop calling Claude once this month's spend reaches this many dollars; 0 is no cap.
    cfg.setdefault("monthly_cap", 0.0)
    # Recap after playing (session.py): button log plus a few screenshots in fights.
    cfg.setdefault("recap", True)
    cfg.setdefault("recap_idle_seconds", 300)      # no buttons this long ends a session
    cfg.setdefault("recap_min_minutes", 3)
    cfg.setdefault("recap_min_fights", 1)
    cfg.setdefault("fight_shot_seconds", 20)       # at most one screenshot this often
    cfg.setdefault("fight_shots_per_fight", 3)
    cfg.setdefault("fight_shots_per_session", 8)
    # Update the build file on the Deck when an item comparison shows a gear swap.
    cfg.setdefault("build_updates", True)
    # A build being collected for an Armory loadout (file name in builds/ without .md).
    # The gear check then says "Keep for later." for items that fit it. "" for none.
    cfg.setdefault("target_build", "")
    cfg.setdefault("player_name", "")  # used in answers and recaps if set
    # After each recap, push the build file, recaps and reviews to ~/familiar/data's repo.
    cfg.setdefault("backup", True)
    # When the game starts, say the top change from the last recap.
    cfg.setdefault("focus_line", True)
    # Say "<skill> is up." when these buttons' cooldowns end, in a fight (cues.py).
    # Cooldowns come from the build file. An empty list turns cues off.
    cfg.setdefault("cooldown_cues", ["RT"])  # Chris's Deck: RT, LT and RB
    # Gear check: captures this close together are answered together in one call.
    cfg.setdefault("burst_seconds", 4.0)
    cfg.setdefault("burst_max_images", 12)
    cfg.setdefault("burst_workers", 6)       # calls running at once
    return cfg


SESSION_DIR = paths.DATA / "session"
SESSION_FILE = CACHE_DIR / "session.json"  # the button log, kept across restarts
GAME_FILE = CACHE_DIR / "game.txt"         # the game launch the focus line was for
SESSION_SAVE_SECONDS = 10


def read_text(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def write_text(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    except OSError as e:
        print(f"familiar: {path.name}: {e}", file=sys.stderr, flush=True)
RECAP_NOTICE = "Session over. Your recap is coming."
RECAPS_DIR = paths.DATA / "recaps"
PIPER_BIN = paths.DATA / "piper" / "piper"


class FightShots:
    """Decides when to take a screenshot during a fight, within the limits."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.reset()

    def reset(self) -> None:
        self.total = 0
        self.this_fight = 0
        self.fight = 0
        self.last = float("-inf")
        self.in_fight = False

    def due(self, fighting: bool, now: float) -> bool:
        if not fighting:
            self.in_fight = False
            return False
        if not self.in_fight:
            self.in_fight, self.this_fight = True, 0
            self.fight += 1
        if (self.total >= self.cfg["fight_shots_per_session"]
                or self.this_fight >= self.cfg["fight_shots_per_fight"]
                or now - self.last < self.cfg["fight_shot_seconds"]):
            return False
        self.total += 1
        self.this_fight += 1
        self.last = now
        return True


def take_fight_shot(fight: int) -> None:
    """Runs on its own thread; the capture takes under a second."""
    path = capture.capture(SESSION_DIR)
    if path:
        path.rename(path.with_name(f"fight{fight}_{path.name}"))


def session_shots() -> list[tuple[Path, str]]:
    shots = sorted(SESSION_DIR.glob("fight*.jpg"), key=lambda p: p.stat().st_mtime)
    return [(p, p.name.split("_")[0].replace("fight", "fight ")) for p in shots]


def last_top_changes(recaps_dir: Path = None) -> str | None:
    """The Top changes section of the newest saved recap, so the next recap can say
    what improved instead of repeating itself."""
    recaps = sorted((recaps_dir or RECAPS_DIR).glob("*.md"))
    if not recaps:
        return None
    text = recaps[-1].read_text(errors="replace")
    m = re.search(r"^## Top changes\s*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m and m.group(1).strip() else None


def recap_ask(summary: dict, previous: str | None) -> str:
    ask = ("Here is the button summary for the session I just played:\n\n"
           + json.dumps(summary, indent=1))
    if previous:
        ask += ("\n\nThe top changes from my last recap, for the Since last time section:\n\n"
                + previous)
    return ask + "\n\nRecap it for me."


def run_recap(client, cfg: dict, summary: dict,
              shots: list[tuple[Path, str]]) -> None:
    """Runs on its own thread. Sends the button summary, fight screenshots and the
    last recap's top changes."""
    try:
        started = time.time()
        ask = recap_ask(summary, last_top_changes())
        result = review.review(client, cfg, build_context(cfg, "recap.md"),
                               shots, ask=ask, kind="recap")
        RECAPS_DIR.mkdir(parents=True, exist_ok=True)
        path = RECAPS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}.md"
        path.write_text(f"# Session recap, {time.strftime('%Y-%m-%d %H:%M')}\n\n"
                        f"Model: {result.get('model')}, cost {usage.money(result['cost'])}\n\n"
                        f"{result['report'].strip()}\n\n## Button summary\n\n"
                        f"```json\n{json.dumps(summary, indent=1)}\n```\n")
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        recap = {"ts": time.time(), "toast": result["toast"].strip(),
                 "spoken": result["spoken"].strip(), "report": result["report"].strip(),
                 "path": str(path)}
        tmp = CACHE_DIR / "recap.part"
        tmp.write_text(json.dumps(recap))
        tmp.replace(CACHE_DIR / "recap.json")
        publish(recap["toast"], None, kind="recap", report=str(path))
        print(f"familiar: recap {time.time() - started:.1f}s {usage.money(result['cost'])} "
              f"-> {path}: {recap['toast']}", flush=True)
        speak(cfg, recap["spoken"], name="recap")
    except Exception as e:  # keep the watcher alive
        print(f"familiar: recap error: {e}", file=sys.stderr, flush=True)
    finally:
        for p, _ in shots:
            p.unlink(missing_ok=True)
    if cfg.get("backup", True):
        run_backup(cfg)


def run_backup(cfg: dict) -> None:
    """Push the build files, recaps and reviews off the Deck. Never raises."""
    try:
        summary = backup.run(build.files(cfg), {"recaps": RECAPS_DIR,
                                               "reviews": review.REVIEWS_DIR})
        if summary:
            print(f"familiar: backed up {summary}", flush=True)
    except Exception as e:
        print(f"familiar: backup: {e}", file=sys.stderr, flush=True)


def end_session(client, cfg: dict, recorder, fight_shots: FightShots, why: str) -> None:
    """Take the session from the recorder and recap it if it was a real one."""
    taken = recorder.take()
    fight_shots.reset()
    shots = session_shots()
    if not taken:
        return
    summary = session.summarize(*taken)
    if (summary["minutes_played"] < cfg["recap_min_minutes"]
            or len(summary["fights"]) < cfg["recap_min_fights"]):
        print(f"familiar: session over ({why}), too short for a recap", flush=True)
        for p, _ in shots:
            p.unlink(missing_ok=True)
        return
    print(f"familiar: session over ({why}): {summary['minutes_played']} min, "
          f"{len(summary['fights'])} fights, {len(shots)} screenshots; recapping", flush=True)
    speak(cfg, RECAP_NOTICE, name="recap")
    threading.Thread(target=run_recap, args=(client, cfg, summary, shots), daemon=True).start()


CAP_MESSAGE = "Monthly cap reached. Raise it in Familiar's settings to keep going."


def over_cap(cfg: dict) -> bool:
    return cfg["monthly_cap"] > 0 and usage.month_total() >= cfg["monthly_cap"]


KEY_WAIT_SECONDS = 5


def wait_for_key(cfg: dict) -> str:
    """The API key, waiting for one if there is none yet (a new install, before the
    player saves it in the panel). Waiting beats exiting: the plugin would restart the
    watcher again and again, slower each time."""
    told = False
    while True:
        try:
            key = load_key()
            if key:
                return key
        except FileNotFoundError:
            pass
        if not told:
            print("familiar: no API key yet; add one in Familiar's panel", flush=True)
            settings.write_status({"key_ok": None, "model": cfg["model"],
                                   "last_error": "No API key yet. Add one under API key."})
            told = True
        time.sleep(KEY_WAIT_SECONDS)


def load_key() -> str:
    return (CONFIG_DIR / "key").read_text().strip()


def find_screenshots(root: Path, captures: Path = capture.CAPTURE_DIR) -> dict[Path, float]:
    """Steam screenshots under userdata/*/760/remote/**/screenshots, plus Familiar's captures."""
    found = {}
    for p in captures.glob("*.jpg"):
        try:
            found[p] = p.stat().st_mtime
        except FileNotFoundError:
            pass
    for remote in root.glob("*/760/remote"):
        for p in remote.rglob("*"):
            if p.suffix.lower() in IMAGE_SUFFIXES and "thumbnails" not in p.parts:
                try:
                    found[p] = p.stat().st_mtime
                except FileNotFoundError:
                    pass
    return found


def wait_until_written(path: Path, settle: float = 0.3) -> None:
    last = -1
    while True:
        size = path.stat().st_size
        if size == last and size > 0:
            return
        last = size
        time.sleep(settle)


def build_context(cfg: dict, prompt: str) -> str:
    system = (REPO_DIR / "prompts" / prompt).read_text()
    text = system
    if cfg.get("player_name"):
        text += (f"\n\nThe player's name is {cfg['player_name']}. Use it now and then, "
                 "not in every answer.")
    text += f"\n\n# Active character and build\n\n{build.read(cfg)}"
    target = build.read_target(cfg)
    if target:
        text += ("\n\n# Target build (collecting gear for it in an Armory loadout; not worn, "
                 f"not what to judge upgrades against)\n\n{target}")
    return text


def question_text(question: str | None) -> str:
    if not question:
        return DEFAULT_QUESTION
    return (f'The player held the talk button and asked out loud: "{question}" '
            "Answer that question about this screen.")


def ask(client, cfg: dict, image: Path,
        question: str | None = None) -> tuple[str, str, float | None, str]:
    """Live call. Returns (screen type, advice text, cost in dollars, name of the
    item marked Equipped on screen or "")."""
    reply = llm.json_reply(client, kind="live", model=cfg["model"], schema=LIVE_SCHEMA,
                           system=build_context(cfg, "system.md"),
                           content=[image, question_text(question)], effort=cfg["live_effort"],
                           max_tokens=cfg["max_tokens"], fast=True, what="live reply")
    data = reply.data
    text = data["text"].strip()
    if not text:
        raise RuntimeError(f"empty reply for a {data['screen']} screen")
    return data["screen"], text, reply.cost, data.get("equipped", "").strip()


class Burst:
    """Groups screenshots snapped in quick succession, such as a run of item tooltips.

    The first one is answered on its own as usual, so a single press is never slowed
    down. When the next one comes within `gap` seconds, both join a burst, and so does
    every one after that until `gap` seconds pass without a new one. Then `due` hands
    back the whole burst for one combined answer.
    """

    def __init__(self, gap: float, max_images: int):
        self.gap = gap
        self.max_images = max_images
        self.images: list[Path] = []
        self.last_at = float("-inf")
        self.prev: tuple[Path, float] | None = None  # last image answered on its own
        self.dropped = 0       # past max_images in the burst being collected
        self.dropped_last = 0  # how many the burst `due` just handed back left out

    def add(self, image: Path, at: float) -> bool:
        """True if the image joined a burst (do not answer it on its own)."""
        if self.images:
            if len(self.images) < self.max_images:
                self.images.append(image)
            else:
                self.dropped += 1
            self.last_at = at
            return True
        if self.prev and at - self.prev[1] <= self.gap:
            self.images, self.last_at = [self.prev[0], image], at
            return True
        self.prev = (image, at)
        return False

    def due(self, now: float) -> list[Path] | None:
        if not self.images or now - self.last_at <= self.gap:
            return None
        images, self.images, self.prev = self.images, [], None
        self.dropped_last, self.dropped = self.dropped, 0
        return images


def glyph_line(n: int) -> str:
    """Said for a gear check made only of glyph tooltips."""
    return f"Adding {n} glyph{'s' if n != 1 else ''} to your glyph list."


def review_full(cfg: dict, left_out: int = 1) -> str:
    """Said instead of the screen count once the build review holds review_max_screens."""
    what = "This screen was" if left_out == 1 else f"{left_out} screens were"
    return f"Build review is full at {cfg['review_max_screens']} screens. {what} not added."


def burst_full(cfg: dict, left_out: int) -> str:
    """Said after a gear check that had more images than burst_max_images."""
    what = "1 more was" if left_out == 1 else f"{left_out} more were"
    return f"Only the first {cfg['burst_max_images']} were checked; {what} not."


def ask_item(client, cfg: dict, image: Path) -> dict:
    """One image of a gear check, with the same cached prompt as a live press."""
    reply = llm.json_reply(client, kind="burst", model=cfg["model"], schema=ITEM_SCHEMA,
                           system=build_context(cfg, "system.md"),
                           content=[image, item_question(cfg)], effort=cfg["live_effort"],
                           max_tokens=cfg["max_tokens"], fast=True, what="gear check reply")
    return {"cost": reply.cost, **reply.data}


def item_line(item: dict) -> str:
    words = VERDICT_WORDS.get(item["verdict"])
    head = f"{item['name'].strip()}: {words}." if words else f"{item['name'].strip()}:"
    reason = item["reason"].strip()
    first, _, rest = reason.partition(". ")
    if words and rest and len(first.split()) <= 4:  # a verdict repeated, like "Keep it."
        reason = rest
    return f"{head} {reason}".strip()


def combine(items: list[dict]) -> str:
    """The banner and spoken line for a gear check: only what is worth acting on."""
    names = []
    for item in items:
        if item["verdict"] == "swap" and item["name"].strip() not in names:
            names.append(item["name"].strip())
    later = []
    for item in items:
        if item["verdict"] == "keep_for_target" and item["name"].strip() not in later + names:
            later.append(item["name"].strip())
    kept = any(i["verdict"] in ("keep_yours", "salvage") for i in items)
    hold = f" Keep {join_names(later)} for later." if later else ""
    if not names:
        if later:
            return f"Nothing to swap.{hold}" + (" Keep everything you have on." if kept else "")
        return "Keep everything you have on." if kept else "Nothing to act on here."
    return f"Swap in {join_names(names)}.{hold}" + (" Keep everything else." if kept else "")


def join_names(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def ask_burst(client, cfg: dict,
              images: list[Path]) -> tuple[list[str], list[str], str, float, list[str]]:
    """A gear check: every image at once. Returns (screen per image, line per image,
    combined verdict, cost, Equipped item name per image). An image whose call fails
    is left out."""
    from concurrent.futures import ThreadPoolExecutor

    def one(image: Path) -> dict | None:
        try:
            return ask_item(client, cfg, image)
        except Exception as e:
            print(f"familiar: gear check {image.name}: {e}", file=sys.stderr, flush=True)
            return None

    with ThreadPoolExecutor(max_workers=cfg["burst_workers"]) as pool:
        results = list(pool.map(one, images))
    if not any(results):
        raise RuntimeError("every call in the gear check failed")
    items = [r or {"screen": "other", "name": image.name, "verdict": "none",
                   "reason": "Could not read this one.", "cost": 0.0}
             for r, image in zip(results, images, strict=True)]
    cost = sum(i.get("cost") or 0.0 for i in items)
    return ([i["screen"] for i in items], [item_line(i) for i in items],
            combine([i for i in items if i["screen"] == "item_tooltip"]), cost,
            [(i.get("equipped") or "").strip() for i in items])


def publish(text: str, image: Path | None, **extra) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_DIR / f"latest.json.{threading.get_ident()}.tmp"
    payload = {"ts": time.time(), "image": str(image) if image else None, "text": text, **extra}
    tmp.write_text(json.dumps(payload))
    tmp.replace(CACHE_DIR / "latest.json")


BANNER_SCRIPT = Path(__file__).resolve().parent / "banner.py"
_banner_proc: subprocess.Popen | None = None
_banner_lock = threading.Lock()


def banner_seconds(cfg: dict, text: str) -> float:
    """Long enough to read: about 3 seconds plus a third of a second per word."""
    seconds = 3 + 0.35 * len(text.split())
    return max(cfg["banner_min_seconds"], min(cfg["banner_max_seconds"], seconds))


def display_env(gamescope: bool = False) -> dict | None:
    """The X display to draw on, or None if there is none.

    Game Mode: gamescope's Xwayland on :0, which needs no X authority file.
    Desktop Mode: the KDE session's display and its xauth file.
    """
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0")
    if gamescope:
        env["DISPLAY"] = ":0"
        if not Path(env.get("XAUTHORITY", "")).is_file():
            env.pop("XAUTHORITY", None)  # a stale Desktop Mode path would only confuse Xlib
        return env
    if not Path(env.get("XAUTHORITY", "")).is_file():
        found = sorted(glob.glob(f"/run/user/{os.getuid()}/xauth_*"), key=os.path.getmtime)
        if not found:
            return None
        env["XAUTHORITY"] = found[-1]
    return env


def show_banner(cfg: dict, text: str) -> None:
    """Show text in the top left corner. A new banner replaces the one on screen."""
    global _banner_proc
    if not (cfg["banner"] and BANNER_SCRIPT.exists() and Path(cfg["banner_python"]).exists()):
        return
    gamescope = capture.gamescope_env() is not None
    env = display_env(gamescope)
    if env is None:
        return
    args = [cfg["banner_python"], str(BANNER_SCRIPT), text, f"{banner_seconds(cfg, text):.0f}"]
    if gamescope:
        args.append("--gamescope")
    with _banner_lock:
        if _banner_proc and _banner_proc.poll() is None:
            _banner_proc.terminate()
        _banner_proc = subprocess.Popen(
            args,
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )


_last_said: tuple[str, Path] | None = None  # (text, wav) of the last answer spoken


def repeat_last(cfg: dict) -> None:
    """Show and say the last answer again. Costs nothing: no API call."""
    if _last_said is None:
        return
    text, wav = _last_said
    print(f"familiar: repeat: {text}", flush=True)
    try:
        show_banner(cfg, text)
    except Exception as e:
        print(f"familiar: banner: {e}", file=sys.stderr, flush=True)
    if wav.exists() and shutil.which("pw-play"):
        tts.speaker.cut_off()
        subprocess.Popen(["pw-play", str(wav)])


def speak(cfg: dict, text: str, name: str = "latest", since: float | None = None) -> None:
    """Banner and voice. since is when the screenshot was taken (its mtime): the log
    then says how long it took from the press to the first sound."""
    global _last_said
    began = time.monotonic()
    try:
        show_banner(cfg, text)
    except Exception as e:  # the banner is a nice-to-have; never lose the spoken answer
        print(f"familiar: banner: {e}", file=sys.stderr, flush=True)
    piper = Path(cfg.get("piper_bin", PIPER_BIN))
    voice = cfg.get("piper_voice")
    if not (cfg["speak"] and piper.exists() and voice and shutil.which("pw-play")):
        return
    wav = CACHE_DIR / f"{name}.wav"
    first = tts.speaker.say(str(piper), str(voice), text, wav)
    if first is None:
        return
    _last_said = (text, wav)
    line = f"familiar: voice {first - began:.2f}s"
    if since is not None:
        sounded = time.time() - (time.monotonic() - first)  # wall clock at the first sound
        line += f", press to first sound {sounded - since:.1f}s"
    print(line, flush=True)


_cue_wavs: dict[str, Path] = {}
_cue_lock = threading.Lock()  # cues play one after another, never over each other


def say_cue(cfg: dict, text: str, play: bool = True) -> None:
    """A short cue, voice only: no banner, and L5 still repeats the last answer. The
    audio is made once per line and replayed, so the cue is instant. play=False only
    makes the audio."""
    piper = Path(cfg.get("piper_bin", PIPER_BIN))
    voice = cfg.get("piper_voice")
    if not (cfg["speak"] and piper.exists() and voice and shutil.which("pw-play")):
        return
    # Each line gets its own file, named after its text: the lines are made at the
    # same time at start, and a shared counter once gave them all one file.
    wav = CACHE_DIR / f"cue-{hashlib.sha1(text.encode()).hexdigest()[:12]}.wav"
    if _cue_wavs.get(text) != wav or not wav.exists():
        if tts.piper.make(str(piper), str(voice), text, wav):
            _cue_wavs[text] = wav
    if play:
        with _cue_lock:
            subprocess.run(["pw-play", str(wav)], check=False, timeout=15)


def load_cues(cfg: dict, cue_set: "cues.Cues") -> None:
    try:
        cue_set.load(build.read(cfg))
    except OSError as e:
        print(f"familiar: cues: {e}", file=sys.stderr, flush=True)


PENDING_FILE = CACHE_DIR / "pending_review.json"


def save_pending(shots: list[tuple[Path, str]], last_build: float) -> None:
    """Keep build screens waiting for a review on disk, so a restart resumes them."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if not shots:
        PENDING_FILE.unlink(missing_ok=True)
        return
    rows = [{"image": str(p), "screen": screen} for p, screen in shots]
    tmp = PENDING_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"last_build": last_build, "shots": rows}))
    tmp.replace(PENDING_FILE)


def load_pending() -> tuple[list[tuple[Path, str]], float]:
    try:
        data = json.loads(PENDING_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return [], 0.0
    shots = [(Path(r["image"]), r["screen"]) for r in data["shots"] if Path(r["image"]).exists()]
    return shots, float(data["last_build"])


def run_review(client, cfg: dict, shots: list[tuple[Path, str]]) -> None:
    """Runs on its own thread so live presses are not held up."""
    try:
        notice = f"Reviewing {len(shots)} build screens."
        publish(notice, None, kind="review_started", screens=len(shots))
        print(f"familiar: {notice} ({cfg['review_model']})", flush=True)
        speak(cfg, notice, name="review")
        started = time.time()
        result = review.review(client, cfg, build_context(cfg, "review.md"), shots,
                               ask=f"Review my build from these screens. Today is {build.today()}.",
                               schema=build.BUILD_REVIEW_SCHEMA)
        path = review.save_report(result, shots, cfg)
        publish(result["toast"].strip(), None, kind="review", report=str(path))
        print(f"familiar: review {time.time() - started:.1f}s {usage.money(result['cost'])} "
              f"-> {path}: {result['toast']}", flush=True)
        try:
            line = build.update_from_review(cfg, result.get("build_file"))
            if line:
                print(f"familiar: {line}", flush=True)
                with path.open("a") as f:
                    f.write(f"\n## Build file\n{line[0].upper()}{line[1:]}.\n")
        except Exception as e:  # the review itself is done; never lose it over this
            print(f"familiar: build file update from review: {e}", file=sys.stderr, flush=True)
        speak(cfg, result["spoken"].strip(), name="review")
    except Exception as e:  # keep the watcher alive
        print(f"familiar: review error: {e}", file=sys.stderr, flush=True)
        publish("Build review failed. Check the journal.", None, kind="review_error")


def voice_question(cfg: dict, listener, transcriber, shot_time: float) -> str | None:
    """If this screenshot came from holding the talk grip, wait for release and transcribe."""
    import voice

    hold = listener.hold_for(shot_time, cfg["voice_match_seconds"])
    if hold is None:
        return None
    if not hold.done.wait(cfg["voice_max_hold_seconds"]):
        print("familiar: talk grip held too long; answering without a question", flush=True)
        return None
    if hold.seconds < cfg["voice_min_hold_seconds"] or not voice.QUESTION_WAV.exists():
        return None  # a quick tap is a normal press
    started = time.time()
    question = transcriber.transcribe(voice.QUESTION_WAV)
    print(f"familiar: heard in {time.time() - started:.1f}s "
          f"(held {hold.seconds:.1f}s): {question!r}", flush=True)
    return question or None


def take_capture() -> None:
    started = time.time()
    try:
        image = capture.capture()
    except Exception as e:
        print(f"familiar: capture: {e}", file=sys.stderr, flush=True)
        return
    if image:
        print(f"familiar: captured {image.name} in {time.time() - started:.1f}s", flush=True)


def skip_steam_duplicate(cfg: dict, image: Path, warned: set) -> bool:
    """In Game Mode with self-capture, Steam's own screenshots would answer twice. Skip them."""
    if not cfg["self_capture"] or image.parent == capture.CAPTURE_DIR:
        return False
    if capture.gamescope_env() is None:
        return False  # Desktop Mode: Steam's screenshots are the only ones
    if not warned:
        warned.add(True)
        print("familiar: Steam also took a screenshot. Familiar captures by itself in Game "
              "Mode, so set L4 and R4 to nothing in Steam Input to avoid this. Skipping it.",
              flush=True)
    return True


LOCK_FILE = CACHE_DIR / "watcher.lock"
ALREADY_RUNNING = 3  # exit code the Decky plugin knows: another watcher is running


def take_lock(path: Path = LOCK_FILE):
    """Hold a lock for as long as this watcher runs, so two never answer the same grip
    (the Decky plugin and the systemd service, say). None if another holds it."""
    import fcntl  # Linux only; the tests also run on Windows

    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def main() -> int:
    lock = take_lock()
    if lock is None:
        print("familiar: another watcher is already running; exiting", flush=True)
        return ALREADY_RUNNING
    base = load_config()
    cfg = dict(base)
    settings.apply(cfg, base)
    settings_mtime = settings.mtime()
    key = wait_for_key(cfg)
    client = llm.make_client(key)
    status = {"key_ok": llm.check_key(client), "model": cfg["model"], "last_error": None}
    settings.write_status(status)
    last_status = time.time()
    root = Path(cfg["screenshot_root"])
    seen = find_screenshots(root)
    print(f"familiar: watching {root} ({len(seen)} existing screenshots)", flush=True)

    listener = transcriber = None
    import voice  # the grip listener; Whisper loads only when hold-to-talk is used

    transcriber = voice.Transcriber(cfg)  # loads Whisper only when first used
    if cfg["voice_enabled"] and not voice.talk_available():
        print("familiar: hold to talk is not installed; R4 does nothing until it is",
              flush=True)
    cue_set = cues.Cues(cfg["cooldown_cues"])
    load_cues(cfg, cue_set)
    if cue_set.cues:
        print(f"familiar: cooldown cues: {cue_set.describe()}", flush=True)
        for text in {f"{cues.short_name(c.skill)} is up." for c in cue_set.cues.values()}:
            threading.Thread(target=say_cue, args=(cfg, text, False), daemon=True).start()
    else:  # start Piper now anyway: a cold start costs the first answer about 0.8 s
        threading.Thread(target=say_cue, args=(cfg, "Ready.", False), daemon=True).start()
    recorder = session.Recorder(on_press=cue_set.press, path=SESSION_FILE)
    if restored := recorder.restore():
        print(f"familiar: resuming the session ({restored} presses, "
              f"{recorder.idle_seconds() / 60:.0f} min since the last)", flush=True)
    fight_shots = FightShots(cfg)
    game_seen, last_game_check, last_save = False, 0.0, 0.0
    listener = voice.GripListener(cfg, transcriber, on_repeat=lambda: repeat_last(cfg),
                                  on_capture=take_capture if cfg["self_capture"] else None,
                                  on_report=recorder.feed)
    listener.start()
    print("familiar: grips: L4 answer, R4 hold to talk, L5 repeat; self-capture "
          f"{'on in Game Mode' if cfg['self_capture'] else 'off'}", flush=True)
    steam_warned: set = set()

    last_cleanup = 0.0
    shots, last_build = load_pending()  # build screens waiting for a review
    swaps = build.SwapWatch(client, cfg)
    glyph_watch = glyphs.GlyphWatch(client, cfg)
    print(f"familiar: build file {build.path(cfg)}", flush=True)
    burst = Burst(cfg["burst_seconds"], cfg["burst_max_images"])
    if shots:
        print(f"familiar: resuming {len(shots)} build screens waiting for a review", flush=True)

    while True:
        time.sleep(cfg["poll_seconds"])
        current = find_screenshots(root)
        new = [p for p, m in current.items() if p not in seen]
        seen = current
        for image in sorted(new, key=lambda p: current[p]):
            try:
                if skip_steam_duplicate(cfg, image, steam_warned):
                    continue
                wait_until_written(image)
                if over_cap(cfg):
                    publish(CAP_MESSAGE, image, kind="cap")
                    print(f"familiar: {image.name}: monthly cap of "
                          f"${cfg['monthly_cap']:.2f} reached, not asking", flush=True)
                    speak(cfg, CAP_MESSAGE)
                    continue
                question = None
                if cfg["voice_enabled"] and voice.talk_available():
                    question = voice_question(cfg, listener, transcriber, current[image])
                if not question and burst.add(image, current[image]):
                    print(f"familiar: {image.name} joins a gear check of {len(burst.images)}",
                          flush=True)
                    continue
                started = time.time()
                screen, text, dollars, equipped = ask(client, cfg, image, question)
                if screen == "item_tooltip" and equipped:
                    swaps.seen(image, equipped)
                if screen == "glyph_tooltip":
                    glyph_watch.seen([image])
                if question:
                    publish(text, image, kind="voice", screen=screen, question=question)
                    print(f"familiar: {time.time() - started:.1f}s {usage.money(dollars)} "
                          f"{image.name} [voice] Q: {question} A: {text}", flush=True)
                    speak(cfg, text, since=current[image])
                    continue
                if screen in BUILD_SCREENS:
                    full = len(shots) >= cfg["review_max_screens"]
                    if not full:
                        shots.append((image, screen))
                    last_build = time.time()
                    save_pending(shots, last_build)
                    if full:
                        text = review_full(cfg)
                    elif len(shots) >= 2:
                        label = review.label(screen)
                        text = f"Saved for build review: {label}, {len(shots)} screens."
                publish(text, image, kind="live", screen=screen)
                print(f"familiar: {time.time() - started:.1f}s {usage.money(dollars)} "
                      f"{image.name} [{screen}]: {text}", flush=True)
                speak(cfg, text, since=current[image])
            except Exception as e:  # keep the loop alive mid-session
                print(f"familiar: error on {image}: {e}", file=sys.stderr, flush=True)
                status["last_error"] = f"{time.strftime('%H:%M')} {e}"[:200]

        group = burst.due(time.time())
        if group:
            try:
                if over_cap(cfg):
                    raise RuntimeError(f"monthly cap of ${cfg['monthly_cap']:.2f} reached")
                started = time.time()
                screens, items, text, dollars, equipped = ask_burst(client, cfg, group)
                for p, s, name in zip(group, screens, equipped, strict=True):
                    if s == "item_tooltip" and name:
                        swaps.seen(p, name)
                glyph_shots = [p for p, s in zip(group, screens, strict=True)
                                   if s == "glyph_tooltip"]
                glyph_watch.seen(glyph_shots)
                screens_for_review = [(p, s) for p, s in zip(group, screens, strict=True)
                                      if s in BUILD_SCREENS]
                known = {p for p, _ in shots}
                left_out = 0
                for p, s in screens_for_review:
                    if p in known:
                        continue
                    if len(shots) < cfg["review_max_screens"]:
                        shots.append((p, s))
                    else:
                        left_out += 1
                if screens_for_review:
                    last_build = time.time()
                    save_pending(shots, last_build)
                if len(screens_for_review) == len(group):
                    text = f"Saved for build review: {len(shots)} screens."
                if glyph_shots and len(glyph_shots) == len(group):
                    text = glyph_line(len(glyph_shots))
                if left_out:
                    text = f"{text} {review_full(cfg, left_out)}"
                if burst.dropped_last:
                    text = f"{text} {burst_full(cfg, burst.dropped_last)}"
                publish(text, group[-1], kind="burst", items=items, screens=len(group))
                print(f"familiar: {time.time() - started:.1f}s {usage.money(dollars)} "
                      f"gear check of {len(group)}: {text}", flush=True)
                for p, line in zip(group, items, strict=True):
                    print(f"familiar:   {p.name}: {line}", flush=True)
                speak(cfg, text, since=max(current.get(p, 0) for p in group) or None)
            except Exception as e:
                print(f"familiar: gear check error: {e}", file=sys.stderr, flush=True)
                status["last_error"] = f"{time.strftime('%H:%M')} {e}"[:200]

        if settings.mtime() != settings_mtime:
            settings_mtime = settings.mtime()
            was = (cfg["active_build"], cfg.get("target_build", ""))
            changed = settings.apply(cfg, base)
            status["model"] = cfg["model"]
            print(f"familiar: settings changed: {changed}", flush=True)
            if (cfg["active_build"], cfg.get("target_build", "")) != was:
                load_cues(cfg, cue_set)  # the new build's skills and cooldowns
                swaps.checked.clear()
                target = cfg.get("target_build") or "none"
                print(f"familiar: build file {build.path(cfg)}, target {target}", flush=True)

        if time.time() - last_status >= 5:
            last_status = time.time()
            try:
                settings.write_status(status)
            except OSError:
                pass

        transcriber.unload_if_idle()

        now = time.time()
        if now - last_game_check >= 10:
            last_game_check = now
            pid = session.game_pid()
            running = pid is not None
            if running and not game_seen:
                load_cues(cfg, cue_set)
                cue_set.reset()
                launch = session.game_launch(pid)
                new = read_text(GAME_FILE) != launch  # not a watcher restart mid-game
                write_text(GAME_FILE, launch)
                line = (cues.focus_line(CACHE_DIR / "recap.json")
                        if cfg["focus_line"] and new else None)
                print(f"familiar: game {'started' if new else 'running'}"
                      f"{f': {line}' if line else ''}", flush=True)
                if line:
                    threading.Thread(target=speak, args=(cfg, line, "focus"),
                                     daemon=True).start()
            if game_seen and not running and cfg["recap"]:
                end_session(client, cfg, recorder, fight_shots, "game closed")
            game_seen = running
        if game_seen and cue_set.cues:
            for text in cue_set.due(now, recorder.in_fight()):
                print(f"familiar: cue: {text}", flush=True)
                threading.Thread(target=say_cue, args=(cfg, text), daemon=True).start()

        if cfg["recap"]:
            if now - last_save >= SESSION_SAVE_SECONDS:
                last_save = now
                try:
                    recorder.save()
                except OSError as e:
                    print(f"familiar: session save: {e}", file=sys.stderr, flush=True)
            if fight_shots.due(recorder.in_fight(), now) and capture.gamescope_env():
                threading.Thread(target=take_fight_shot, args=(fight_shots.fight,),
                                 daemon=True).start()
            if recorder.idle_seconds() >= cfg["recap_idle_seconds"]:
                end_session(client, cfg, recorder, fight_shots, "idle")
        else:
            recorder.take()

        if cfg["cleanup"] and time.time() - last_cleanup >= cfg["cleanup_check_seconds"]:
            last_cleanup = time.time()
            try:
                count, freed = cleanup.run(cfg, PENDING_FILE)
                if count:
                    print(f"familiar: build file updated; deleted {count} older screenshots "
                          f"({freed / 1e6:.1f} MB)", flush=True)
            except Exception as e:
                print(f"familiar: cleanup: {e}", file=sys.stderr, flush=True)

        if shots and time.time() - last_build >= cfg["review_idle_seconds"]:
            batch, shots = shots, []
            save_pending(shots, last_build)
            if len(batch) >= cfg["review_min_screens"]:
                threading.Thread(target=run_review, args=(client, cfg, batch), daemon=True).start()


if __name__ == "__main__":
    sys.exit(main())
