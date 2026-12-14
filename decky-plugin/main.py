"""Familiar's Decky plugin backend: the Quick Access panel.

The Familiar watcher (familiar/watcher.py) does the work. This backend only reads
and writes files in Familiar's three folders (see Folders), the same ones the
watcher uses: CACHE, CONFIG and DATA.

- reads CACHE/latest.json (the last answer) and sends new ones to the panel
- reads CACHE/status.json (is the watcher running, does the key work)
- reads DATA/usage.jsonl (spending)
- writes CONFIG/settings.json, which the watcher picks up within a second
- lists the build files in CONFIG/builds and the shipped builds/, and reads
  CONFIG/config.toml for the build and name the panel has not overridden

It also runs the watcher: starts it when the plugin loads (unless switched off in
the panel), restarts it if it stops, and stops it when the plugin unloads. The
watcher's output goes to CACHE/watcher.log.

Chris's install, with ~/familiar/venv, uses ~/.cache/familiar, ~/.config/familiar
and ~/familiar, as before. A plugin install without ~/familiar/venv (P3) uses the
plugin's own folders instead, the ones setup_env.Layout.familiar_env() gives the
watcher, so a second copy of the plugin (familiar-fresh) never touches Chris's files.
It first sets itself up with setup_env.py: a venv, the core libraries and the voice
under the plugin's data folder. The panel starts it with start_setup and follows it
with setup_status.

It never reads the API key, except in key_entry.py: the panel's Key section saves a
typed key, or one pasted on a phone through a page served on the local network for
a few minutes, checks it with Anthropic and tells the panel only whether it works.
"""

import asyncio
import faulthandler
import json
import os
import re
import signal
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

import decky

sys.path.insert(0, str(Path(__file__).resolve().parent))
import key_entry  # noqa: E402
import log_share  # noqa: E402
import setup_env  # noqa: E402  (next to main.py; Decky only adds py_modules/ to the path)
import updates  # noqa: E402

MAX_VERDICT_WORDS = 4
STALE_STATUS_SECONDS = 20  # the watcher writes status.json every 5 s

QUALITY_MODELS = {
    "fast": "claude-haiku-5-5",
    "balanced": "claude-sonnet-5-5",
    "best": "claude-opus-5-5",
}
# Rough cost of one live answer, used until the usage log has real ones.
ESTIMATED_PER_PRESS = {"fast": 0.0004, "balanced": 0.0045, "best": 0.009}
SWITCHES = ("enabled", "speak", "banner", "voice_enabled", "cleanup", "recap", "updates")
DEFAULTS = {"enabled": True, "quality": "balanced", "speak": True, "banner": True,
            "voice_enabled": True, "cleanup": True, "recap": True, "updates": True,
            "monthly_cap": 0.0}
# Character settings: blank in settings.json means "as config.toml says".
TEXT_SETTINGS = ("active_build", "target_build", "player_name")
BUILD_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,59}$")
MAX_NAME = 40
ALREADY_RUNNING = 3  # watcher.py exits with this when another watcher holds the lock
RESTART_SECONDS = (5, 15, 60)  # wait before each restart after a crash; then every 60 s
MAX_LOG_BYTES = 1_000_000


def home() -> Path:
    return Path(decky.DECKY_USER_HOME)


@dataclass(frozen=True)
class Folders:
    """Familiar's folders, as the watcher sees them (familiar/paths.py)."""

    data: Path  # FAMILIAR_DATA_DIR: usage log, recaps, reviews
    config: Path  # FAMILIAR_CONFIG_DIR: config.toml, settings.json, build files
    cache: Path  # FAMILIAR_CACHE_DIR: last answer, status, recap, the watcher's lock and log
    repo_builds: Path  # the build files that ship with Familiar's code


def folders(home_dir: Path, layout: "setup_env.Layout | None" = None) -> Folders:
    """The plugin's folders for a P3 install, from the same env vars the watcher gets.
    Without a layout, the legacy install's folders in the deck user's home."""
    if layout:
        env = layout.familiar_env()
        return Folders(data=Path(env["FAMILIAR_DATA_DIR"]),
                       config=Path(env["FAMILIAR_CONFIG_DIR"]),
                       cache=Path(env["FAMILIAR_CACHE_DIR"]),
                       repo_builds=layout.watcher.parent.parent / "builds")
    return Folders(data=home_dir / "familiar",
                   config=home_dir / ".config" / "familiar",
                   cache=home_dir / ".cache" / "familiar",
                   repo_builds=home_dir / "familiar" / "repo" / "builds")


def latest_file(f: Folders | None = None) -> Path:
    return (f or folders(home())).cache / "latest.json"


def recap_file(f: Folders | None = None) -> Path:
    return (f or folders(home())).cache / "recap.json"


def status_file(f: Folders | None = None) -> Path:
    return (f or folders(home())).cache / "status.json"


def usage_file(f: Folders | None = None) -> Path:
    return (f or folders(home())).data / "usage.jsonl"


def settings_file(f: Folders | None = None) -> Path:
    return (f or folders(home())).config / "settings.json"


def legacy_python(home_dir: Path) -> Path:
    return home_dir / "familiar" / "venv" / "bin" / "python"


LEGACY_PLUGIN = "familiar"  # Chris's plugin folder, ~/homebrew/plugins/familiar


def plugin_layout(home_dir: Path, environ) -> "setup_env.Layout | None":
    """The plugin's own folders for a P3 install. None for the legacy install (the
    plugin folder named "familiar" with ~/familiar/venv present) and when Decky's
    folder env vars are missing. Any other plugin folder, such as familiar-fresh,
    always uses its own folders, even on a Deck that has ~/familiar/venv."""
    layout = setup_env.Layout.from_env(environ)
    if layout is None:
        return None
    if layout.plugin.name == LEGACY_PLUGIN and legacy_python(home_dir).exists():
        return None
    return layout


def dev_watcher(home_dir: Path, layout: "setup_env.Layout") -> Path | None:
    """A developer's watcher.py, when the file dev_code is in the plugin's settings
    folder: it holds the path of a Familiar repo clone (blank means ~/familiar/repo).
    Code changes then ship with a git pull instead of a plugin reinstall. Players
    never have this file."""
    marker = layout.settings / "dev_code"
    try:
        text = marker.read_text().strip()
    except OSError:
        return None
    watcher = Path(text or home_dir / "familiar" / "repo").expanduser() / "familiar" / "watcher.py"
    return watcher if watcher.exists() else None


def watcher_command(home_dir: Path, layout: "setup_env.Layout | None" = None) -> list[str]:
    """The installed watcher: the venv's Python and watcher.py. Legacy: ~/familiar."""
    if layout:
        return [str(layout.python), str(dev_watcher(home_dir, layout) or layout.watcher)]
    return [str(legacy_python(home_dir)),
            str(home_dir / "familiar" / "repo" / "familiar" / "watcher.py")]


def child_env(environ: dict, home_dir: Path, uid: int,
              layout: "setup_env.Layout | None" = None) -> dict:
    """A clean environment for the watcher. Decky is a bundled app: its library and
    Python paths would break the venv's Python and the tools the watcher runs."""
    env = {k: v for k, v in environ.items()
           if k not in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONHOME", "PYTHONPATH")
           and not k.startswith("_MEI")}
    env.update({
        "HOME": str(home_dir),
        "USER": home_dir.name,
        "XDG_RUNTIME_DIR": f"/run/user/{uid}",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "PYTHONUNBUFFERED": "1",
    })
    env.setdefault("LANG", "C.UTF-8")
    if layout:
        env.update(layout.familiar_env())
    return env


def orphans(procs: list[tuple[int, int, list[str]]], cmd: list[str]) -> list[int]:
    """Pids of watchers a killed plugin left behind: our exact command, parent pid 1.
    A watcher run by the systemd user service has systemd --user as its parent."""
    return [pid for pid, ppid, args in procs if ppid == 1 and args == cmd]


def list_procs(proc: Path = Path("/proc")) -> list[tuple[int, int, list[str]]]:
    out = []
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
            stat = (entry / "stat").read_text()
        except OSError:
            continue
        ppid = int(stat.rsplit(")", 1)[1].split()[1])
        out.append((int(entry.name), ppid, [a.decode(errors="replace") for a in args if a]))
    return out


PR_SET_PDEATHSIG = 1


def die_with_parent() -> None:
    """In the forked watcher before it runs: the kernel sends it SIGTERM when the
    plugin process dies, so a plugin Decky kills cannot leave a second watcher
    reading the controller. Linux only; elsewhere it does nothing."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
    except (OSError, AttributeError):
        pass


def alive(pid: int) -> bool:
    """The process is running. A zombie (exited, not yet reaped) is not: its /proc
    entry stays until it is reaped, which may not happen while Decky unloads."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat.rsplit(")", 1)[-1].split()[0] != "Z"


def restart_delay(crashes: int) -> int:
    return RESTART_SECONDS[min(crashes, len(RESTART_SECONDS) - 1)]


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def watcher_status(path: Path, now: float) -> dict:
    """{'running', 'key_ok', 'model', 'last_error'} from the watcher's status file."""
    data = read_json(path)
    running = now - float(data.get("ts") or 0) < STALE_STATUS_SECONDS
    return {"running": running, "key_ok": data.get("key_ok"),
            "model": data.get("model") or "", "last_error": data.get("last_error") or ""}


def spending(path: Path, now: float) -> dict:
    """Dollars today and this month, and the average live answer per quality level."""
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    month = today[:7]
    spent_today = spent_month = 0.0
    live: dict[str, list[float]] = {}
    try:
        lines = path.read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        cost = row.get("cost_usd") or 0.0
        day = time.strftime("%Y-%m-%d", time.localtime(row.get("ts") or 0))
        if day == today:
            spent_today += cost
        if day[:7] == month:
            spent_month += cost
        if row.get("kind") == "live" and cost:
            live.setdefault(row.get("model") or "", []).append(cost)
    per_press = {}
    for quality, model in QUALITY_MODELS.items():
        recent = live.get(model, [])[-50:]
        per_press[quality] = {
            "dollars": sum(recent) / len(recent) if recent else ESTIMATED_PER_PRESS[quality],
            "measured": bool(recent),
        }
    return {"today": spent_today, "month": spent_month, "per_press": per_press}


def plugin_info(file: str, key: str) -> str:
    """A field of the plugin's own package.json or plugin.json, or "?"."""
    plugin_dir = Path(os.environ.get("DECKY_PLUGIN_DIR", Path(__file__).resolve().parent))
    try:
        return str(json.loads((plugin_dir / file).read_text())[key])
    except (OSError, ValueError, KeyError):
        return "?"


def current_settings(path: Path) -> dict:
    return {**DEFAULTS, **{k: v for k, v in read_json(path).items() if k in DEFAULTS}}


def valid_setting(key: str, value) -> bool:
    if key in ("active_build", "target_build"):
        return isinstance(value, str) and (value == "" or bool(BUILD_NAME.match(value)))
    if key == "player_name":
        return isinstance(value, str) and len(value.strip()) <= MAX_NAME
    if key == "quality":
        return value in QUALITY_MODELS
    if key in SWITCHES:
        return isinstance(value, bool)
    if key == "monthly_cap":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
    return False


def save_setting(path: Path, key: str, value) -> dict:
    """Write one setting; returns all settings. Raises ValueError for a bad one."""
    if not valid_setting(key, value):
        raise ValueError(f"bad setting {key}={value!r}")
    data = read_json(path)
    data[key] = (float(value) if key == "monthly_cap"
                 else value.strip() if key == "player_name" else value)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)
    return current_settings(path)


def build_slug(name: str) -> str:
    """A build file name from what the player typed: "Necro Minions 2" -> "necro-minions-2"."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60].strip("-")


def build_title(path: Path) -> str:
    """The build file's first line without the "# ", or "" if it is still the template's."""
    try:
        first = path.read_text().split("\n", 1)[0]
    except OSError:
        return ""
    return "" if "<" in first else first.lstrip("# ").strip()


def builds(f: Folders, settings_path: Path) -> dict:
    """The build files to pick from, and the active and target build in effect."""
    live = f.config / "builds"
    repo = f.repo_builds
    names: dict[str, str] = {}
    for folder in (repo, live):  # the Deck's copy wins for the title
        for p in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            if not p.stem.startswith("_"):
                names[p.stem] = build_title(p)
    try:
        base = tomllib.loads((f.config / "config.toml").read_text())
    except (OSError, ValueError):
        base = {}
    chosen = read_json(settings_path)
    active = chosen.get("active_build") or base.get("active_build", "")
    target = chosen.get("target_build", base.get("target_build", ""))
    if active and active not in names:
        names[active] = ""  # new: the watcher starts it from the template
    return {
        "list": [{"name": n, "title": t} for n, t in sorted(names.items())],
        "active": active,
        "target": "" if target == active else target,
        "player_name": chosen.get("player_name", base.get("player_name", "")),
    }


def split_verdict(text: str) -> tuple[str, str]:
    """('Keep it.', 'More Fury regen...') when the first sentence is a short verdict."""
    text = text.strip()
    end = text.find(".")
    if end == -1:
        return "", text
    first, rest = text[: end + 1], text[end + 1 :].strip()
    if len(first.split()) > MAX_VERDICT_WORDS:
        return "", text
    return first, rest


def read_new(path: Path, after: float) -> dict | None:
    """The answer in path if it is newer than `after` and has text, else None."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    text = str(data.get("text") or "").strip()
    if not text or float(data.get("ts") or 0) <= after:
        return None
    return data


def answer_payload(data: dict) -> dict:
    text = str(data["text"]).strip()
    verdict, rest = split_verdict(text)
    return {
        "text": text,
        "verdict": verdict,
        "rest": rest,
        "kind": data.get("kind") or "live",
        "question": data.get("question") or "",
        "items": [str(x).strip() for x in data.get("items") or [] if str(x).strip()][:12],
        "ts": float(data.get("ts") or 0),
    }


class Watcher:
    """Runs watcher.py as a child process and keeps it running while enabled."""

    def __init__(self, home_dir: Path, layout: "setup_env.Layout | None" = None):
        self.home = home_dir
        self.layout = layout
        self.proc: asyncio.subprocess.Process | None = None
        self.state = "stopped"  # stopped, running, elsewhere, missing, crashed
        self.crashes = 0
        self.wanted = False

    @property
    def log(self) -> Path:
        return folders(self.home, self.layout).cache / "watcher.log"

    async def start(self) -> None:
        self.wanted = True
        if self.proc and self.proc.returncode is None:
            return
        cmd = watcher_command(self.home, self.layout)
        if not all(Path(part).exists() for part in cmd):
            self.state = "missing"
            decky.logger.error(f"Familiar: watcher not installed: {cmd}")
            return
        for pid in orphans(list_procs(), cmd):
            decky.logger.info(f"Familiar: stopping watcher {pid} left by an earlier plugin")
            try:
                os.killpg(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            for _ in range(50):  # up to 5 s for it to let go of its lock
                if not Path(f"/proc/{pid}").exists():
                    break
                await asyncio.sleep(0.1)
        self.log.parent.mkdir(parents=True, exist_ok=True)
        if self.log.exists() and self.log.stat().st_size > MAX_LOG_BYTES:
            self.log.replace(self.log.with_suffix(".log.old"))
        with open(self.log, "ab") as out:
            self.proc = await asyncio.create_subprocess_exec(
                *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=out, stderr=out,
                env=child_env(dict(os.environ), self.home, os.getuid(), self.layout),
                cwd=str(self.home), start_new_session=True, preexec_fn=die_with_parent)
        self.state = "running"
        decky.logger.info(f"Familiar: watcher started, pid {self.proc.pid}")

    async def stop(self) -> None:
        self.wanted = False
        proc, self.proc = self.proc, None
        self.state = "stopped"
        if not proc or proc.returncode is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)  # the watcher and its banner and voice
        except ProcessLookupError:
            return
        # Check /proc rather than awaiting proc.wait(), which can hang while Decky is
        # unloading, and finish well inside Decky's 5 s before it kills the plugin.
        for _ in range(30):
            if proc.returncode is not None or not alive(proc.pid):
                break
            await asyncio.sleep(0.1)
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        decky.logger.info("Familiar: watcher stopped")

    async def supervise(self) -> None:
        """Restart the watcher if it stops while it should be running."""
        while True:
            await asyncio.sleep(1)
            proc = self.proc
            if not (self.wanted and proc) or proc.returncode is None:
                continue
            self.proc = None
            if proc.returncode == ALREADY_RUNNING:
                self.state = "elsewhere"
                decky.logger.info("Familiar: another watcher is running (systemd?)")
                await asyncio.sleep(60)
            else:
                self.state = "crashed"
                delay = restart_delay(self.crashes)
                self.crashes += 1
                decky.logger.error(f"Familiar: watcher exited ({proc.returncode}), "
                                   f"restarting in {delay} s")
                await asyncio.sleep(delay)
            if self.wanted:
                await self.start()


class Plugin:
    layout: "setup_env.Layout | None" = None
    talk_task: "asyncio.Task | None" = None

    @property
    def folders(self) -> Folders:
        """Where this install's files are: the plugin's own folders, or Chris's."""
        return folders(home(), self.layout)

    async def _main(self):
        # When Decky asks the plugin to stop, write every thread's stack to the log
        # first (then run Decky's own handler), to see what blocks a slow unload.
        faulthandler.register(signal.SIGTERM, all_threads=True, chain=True)
        self.last: dict | None = None
        self.layout = plugin_layout(home(), os.environ)
        self.setup_task: asyncio.Task | None = None
        self.talk_task: asyncio.Task | None = None
        self.watcher = Watcher(home(), self.layout)
        if self.layout:
            await self.start_setup()  # skips finished steps; repairs a broken venv
        elif current_settings(settings_file(self.folders))["enabled"]:
            await self.watcher.start()
        self.supervisor = asyncio.get_event_loop().create_task(self.watcher.supervise())
        seen = time.time()
        decky.logger.info(f"Familiar: watching {latest_file(self.folders)}")
        while True:
            data = read_new(latest_file(self.folders), seen)
            if data:
                seen = float(data["ts"])
                self.last = answer_payload(data)
                await decky.emit("answer", self.last)
            await asyncio.sleep(0.3)

    async def last_answer(self) -> dict | None:
        """The last answer this session, or the newest one on disk."""
        if self.last:
            return self.last
        data = read_new(latest_file(self.folders), 0)
        return answer_payload(data) if data else None

    async def _run_setup(self) -> None:
        status = await asyncio.to_thread(setup_env.run, self.layout)
        if status.get("state") == "done":
            decky.logger.info("Familiar: setup finished")
            if current_settings(settings_file(self.folders))["enabled"]:
                await self.watcher.start()
        else:
            decky.logger.error(f"Familiar: setup failed: {status.get('error')}")

    async def start_setup(self) -> dict:
        """Run first-run setup, or repair it, in the background. The panel polls
        setup_status. Does nothing for the legacy install."""
        if self.layout and not (self.setup_task and not self.setup_task.done()):
            self.setup_task = asyncio.get_event_loop().create_task(self._run_setup())
        return await self.setup_status()

    async def setup_status(self) -> dict:
        """Setup progress for the panel: state (not_needed, needed, running, done,
        failed), the current step, a message, an error and each step's state."""
        if not self.layout:
            return {"state": "not_needed"}
        status = setup_env.read_status(self.layout)
        running = bool(self.setup_task and not self.setup_task.done())
        if status.get("state") == "running" and not running:
            status.update(state="failed", error="Setup stopped before it finished. "
                                                "Run it again.")
        return status

    async def _install_talk(self) -> None:
        status = await asyncio.to_thread(setup_env.install_talk, self.layout)
        if status.get("state") == "done":
            decky.logger.info("Familiar: hold to talk installed")
            if self.watcher.wanted:  # it reads config.toml when it starts
                await self.watcher.stop()
                await self.watcher.start()
        else:
            decky.logger.error(f"Familiar: hold to talk failed: {status.get('error')}")

    async def start_talk_install(self) -> dict:
        """Download hold to talk (about 460 MB) in the background, after setup is done.
        The panel polls talk_status. Does nothing for the legacy install."""
        busy = self.talk_task and not self.talk_task.done()
        if (self.layout and not busy
                and setup_env.read_status(self.layout).get("state") == "done"):
            self.talk_task = asyncio.get_event_loop().create_task(self._install_talk())
        return await self.talk_status()

    async def talk_status(self) -> dict:
        """Hold to talk for the panel: not_needed (Chris's install has it), needed,
        running, done or failed, with the step, message, error and download size."""
        if not self.layout:
            return {"state": "not_needed"}
        status = setup_env.read_talk_status(self.layout)
        running = bool(self.talk_task and not self.talk_task.done())
        if status.get("state") == "running" and not running:
            status.update(state="failed", error="The download stopped before it finished. "
                                                "Try again.")
        return status

    async def get_state(self) -> dict:
        """Everything the panel shows: watcher status, settings and spending."""
        now = time.time()
        f = self.folders
        status = watcher_status(status_file(f), now)
        status["process"] = self.watcher.state
        return {
            "status": status,
            "settings": current_settings(settings_file(f)),
            "spending": spending(usage_file(f), now),
            "recap": read_json(recap_file(f)) or None,
            "builds": builds(f, settings_file(f)),
            "setup": await self.setup_status(),
            "talk": await self.talk_status(),
        }

    async def set_setting(self, key: str, value) -> dict:
        settings = save_setting(settings_file(self.folders), key, value)
        decky.logger.info(f"Familiar: {key} set to {value!r}")
        if key == "enabled":
            await (self.watcher.start() if value else self.watcher.stop())
        return settings

    # The API key (key_entry.py): typed in the panel or pasted on a phone. The panel
    # only ever gets whether there is one, its last 4 characters and whether it works.

    def _keys(self) -> "key_entry.KeyEntry":
        if getattr(self, "keys", None) is None:
            # The watcher's config folder: the plugin's settings folder, or Chris's.
            layout = getattr(self, "layout", None)
            config = layout.settings if layout else home() / ".config" / "familiar"
            self.keys = key_entry.KeyEntry(config, log=decky.logger.info)
            self.loop = asyncio.get_running_loop()
            self.key_page = key_entry.KeyPage(self.keys, on_saved=self._key_saved_on_phone)
        return self.keys

    async def key_status(self) -> dict:
        """{'present', 'last4', 'state', 'page'}: state is works, refused, unchecked or
        missing; page says whether the phone page is up, its URL and expiry."""
        status = await asyncio.to_thread(self._keys().status)
        return {**status, "page": self.key_page.status()}

    async def set_key(self, key: str) -> dict:
        """Check and save a typed key. {'ok', 'state', 'message'}, never the key."""
        result = await asyncio.to_thread(self._keys().set_key, key)
        if result["ok"]:
            await self._restart_for_key()
        return result

    async def start_key_page(self) -> dict:
        """Open the phone page for a few minutes: {'active', 'url', 'expires', ...}."""
        self._keys()
        return await asyncio.to_thread(self.key_page.start)

    async def stop_key_page(self) -> dict:
        self._keys()
        return self.key_page.stop()

    def _key_saved_on_phone(self) -> None:
        """Called on the page's thread after a key from the phone is saved."""
        asyncio.run_coroutine_threadsafe(self._restart_for_key(), self.loop)

    async def _restart_for_key(self) -> None:
        """The watcher reads the key when it starts, so restart it if it should run."""
        if self.watcher.wanted:
            decky.logger.info("Familiar: restarting the watcher for the new key")
            await self.watcher.stop()
            await self.watcher.start()

    # Updates (updates.py): the panel asks on open; GitHub is asked at most once a day.
    async def update_status(self, force: bool = False) -> dict:
        """{'current', 'available', 'version', 'url', 'sha256', 'name', ...}. Asks
        GitHub when the last answer is a day old (an hour after an error), or when
        force is set, and never when the Check for updates switch is off."""
        current = plugin_info("package.json", "version")
        if not current_settings(settings_file(self.folders))["updates"]:
            return {"current": current, "available": False, "off": True}
        last = getattr(self, "update", None)
        age = time.time() - getattr(self, "update_checked", 0.0)
        wait = updates.RETRY_AFTER_ERROR if last and last.get("error") else updates.CHECK_EVERY
        if force or last is None or age >= wait or last.get("current") != current:
            result = await asyncio.to_thread(updates.check, current, setup_env.ssl_context())
            self.update, self.update_checked = result, time.time()
            if result.get("available"):
                decky.logger.info(f"Familiar: {result['version']} is available")
            elif result.get("error"):
                decky.logger.info(f"Familiar: update check failed: {result['error']}")
        return {**self.update, "name": plugin_info("plugin.json", "name"),
                "checked": self.update_checked}

    # Share logs (log_share.py): a text file of the logs for a bug report, downloaded
    # by a phone or laptop on the same Wi-Fi from a one-time link.
    def _log_text(self) -> str:
        f = self.folders
        layout = getattr(self, "layout", None)
        version = plugin_info("package.json", "version")
        os_release = log_share.tail(Path("/etc/os-release"), 0)
        steamos = next((line.split("=", 1)[1].strip('"') for line in os_release.splitlines()
                        if line.startswith("VERSION_ID=")), "?")
        logs = Path(os.environ.get("DECKY_PLUGIN_LOG_DIR", "/nonexistent"))
        plugin_logs = sorted(logs.glob("*.log"), key=lambda p: p.stat().st_mtime)
        sources = [
            log_share.Source("Status", status_file(f), 0),
            log_share.Source("Settings", settings_file(f), 0),
            log_share.Source("config.toml", f.config / "config.toml", 0),
            log_share.Source("Setup", layout.runtime / "setup.json" if layout else None, 0),
            log_share.Source("Hold to talk", layout.runtime / "talk.json" if layout else None, 0),
            log_share.Source("Setup log", layout.runtime / "setup.log" if layout else None, 100),
            log_share.Source("Watcher log", f.cache / "watcher.log"),
            log_share.Source("Plugin log", plugin_logs[-1] if plugin_logs else None),
        ]
        header = {"Version": version, "SteamOS": steamos,
                  "Install": "plugin" if layout else "developer",
                  "Watcher": getattr(getattr(self, "watcher", None), "state", "?")}
        name = builds(f, settings_file(f))["player_name"]
        return log_share.collect(header, sources, usage_file(f), player_name=name)

    def _log_page(self) -> "log_share.LogPage":
        if getattr(self, "log_page", None) is None:
            self.log_page = log_share.LogPage(self._log_text, log=decky.logger.info)
        return self.log_page

    async def start_log_page(self) -> dict:
        """Open the logs page for a few minutes: {'active', 'url', 'expires', ...}."""
        return await asyncio.to_thread(self._log_page().start)

    async def stop_log_page(self) -> dict:
        return self._log_page().stop()

    async def log_page_status(self) -> dict:
        return self._log_page().status()

    async def _unload(self):
        """Decky kills the plugin 5 s after asking it to stop, so every part here is
        quick and bounded, and logged, to find any part that is not."""
        began = time.monotonic()

        def step(what: str) -> None:
            decky.logger.info(f"Familiar: unload {what} ({time.monotonic() - began:.2f}s)")

        step("started")
        if getattr(self, "key_page", None):
            self.key_page.stop()
            step("key page closed")
        if getattr(self, "log_page", None):
            self.log_page.stop()
        self.supervisor.cancel()
        for task in (self.setup_task, getattr(self, "talk_task", None)):
            if task:
                task.cancel()
        try:
            await asyncio.wait_for(self.watcher.stop(), timeout=3.5)
        except TimeoutError:
            decky.logger.error("Familiar: the watcher did not stop in 3.5 s")
        step("watcher stopped")
        decky.logger.info("Familiar: unloaded")
