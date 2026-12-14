"""First-run setup for a plugin install of Familiar (P3 step 2).

Runs inside Decky's bundled Python, so it uses the standard library only. It makes
everything the watcher needs under the plugin's own folders, in order:

1. python: /usr/bin/python3 is there and has venv and ensurepip
2. venv: a venv in <runtime>/venv, rebuilt if it is broken (its Python is gone, or
   a SteamOS update moved /usr/bin/python3 to a new version)
3. core: pip installs the core libraries from requirements-core.lock, every file
   checked against its hash (hold to talk is a later add-on)
4. piper: unpacks Piper (text to speech) from the plugin's bin/ folder, where Decky
   puts it from package.json's remote_binary, or downloads it if it is not there
5. voice: downloads the Piper voice model
6. config: writes config.toml in the plugin's settings folder, pointing at Piper
   and the voice
7. verify: the libraries import and Piper and the voice are in place

Every download is checked against its sha256 before it is used.

Each step writes its progress to <runtime>/setup.json for the panel. Finished steps
are skipped on the next run, so running it again is cheap and safe. Command output
goes to <runtime>/setup.log.

Hold to talk is an add-on, about 460 MB, installed only when the player asks for it
(install_talk): its libraries from requirements-talk.lock, the Whisper model, and
config.toml switched to use them. Without it, hold to talk stays off.

Chris's install (the `familiar` plugin with ~/familiar/venv) does not use this.
"""

import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

SYSTEM_PYTHON = Path("/usr/bin/python3")
HERE = Path(__file__).resolve().parent
# SteamOS's trusted certificates. Decky's bundled Python does not know where they are,
# so HTTPS downloads from it fail certificate checks without naming the file.
CA_FILES = ("/etc/ssl/certs/ca-certificates.crt",
            "/etc/ca-certificates/extracted/tls-ca-bundle.pem")
# Every core library with the hash of its file, made on the Deck (pip --require-hashes).
CORE_LOCK = HERE / "requirements-core.lock"
# Hold to talk's libraries on top of the core ones, also with hashes.
TALK_LOCK = HERE / "requirements-talk.lock"

# The pins from requirements.txt, without faster-whisper (tests check they match).
CORE_PACKAGES = ("anthropic==2.20.0", "numpy==2.5.5", "pillow==13.0.0")
# Hold to talk, installed later as an add-on when the player turns it on.
VOICE_ADDON_PACKAGES = ("faster-whisper==1.2.1",)

# The Piper voice from config.example.toml, from the rhasspy piper-voices project.
VOICE = "en_US-lessac-medium"
# Pinned to one commit of the voices repo, so the files cannot change under the hashes.
VOICE_URL = ("https://huggingface.co/rhasspy/piper-voices/resolve/"
             "8906ee338f2b6ae9049217f711d93875525f4eb6/en/en_US/lessac/medium/")
# sha256 of each voice file. A blank hash means "not checked": setup refuses to
# install that file unless run with allow_unverified (tests only).
VOICE_FILES = (
    (f"{VOICE}.onnx", "5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f"),
    (f"{VOICE}.onnx.json", "efe19c417bed055f2d69908248c6ba650fa135bc868b0e6abb3da181dab690a0"),
)

# Hold to talk's speech to text: Whisper base.en for faster-whisper, pinned to one commit.
WHISPER = "base.en"
WHISPER_URL = ("https://huggingface.co/Systran/faster-whisper-base.en/resolve/"
               "3d3d5dee26484f91867d81cb899cfcf72b96be6c/")
WHISPER_FILES = (
    ("config.json", "f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb"),
    ("model.bin", "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef"),
    ("tokenizer.json", "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df"),
    ("vocabulary.txt", "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf"),
)
TALK_SIZE = "about 460 MB"

# Piper 1.2.0, the release Chris's Deck runs. package.json's remote_binary names the
# same file and hash, so Decky can fetch it at install time.
PIPER_ARCHIVE = "piper_linux_x86_64.tar.gz"
PIPER_URL = f"https://github.com/rhasspy/piper/releases/download/2023.11.14-2/{PIPER_ARCHIVE}"
PIPER_SHA256 = "a50cb45f355b7af1f6d758c1b360717877ba0a398cc8cbe6d2a7a3a26e225992"

# A new player's build file, started from builds/_template.md by the first build review.
STARTING_BUILD = "my-character"

STEPS = ("python", "venv", "core", "piper", "voice", "config", "verify")
LABELS = {
    "python": "Checking Python",
    "venv": "Making the Python folder",
    "core": "Installing libraries",
    "piper": "Unpacking the voice engine",
    "voice": "Downloading the voice",
    "config": "Writing settings",
    "verify": "Checking everything",
}
TALK_STEPS = ("talk_libs", "talk_model", "talk_config")
TALK_LABELS = {
    "talk_libs": "Installing speech to text",
    "talk_model": "Downloading the speech model",
    "talk_config": "Turning on hold to talk",
}

PYTHON_TIMEOUT = 30
VENV_TIMEOUT = 300
PIP_TIMEOUT = 1800
DOWNLOAD_TIMEOUT = 60  # seconds without data before a download gives up
CHUNK = 1 << 16
LOG_TAIL = 4000  # characters of each command's output kept in setup.log

# The Python versions the requirement locks have wheels for (they pin one file each).
LOCK_PYTHONS = ("3.14",)
VERSION_CODE = "import sys; print('%d.%d' % sys.version_info[:2])"
PYTHON_CHECK = "import sys, venv, ensurepip; print('%d.%d' % sys.version_info[:2])"
IMPORT_CHECK = "import anthropic, numpy, PIL"
TALK_IMPORT_CHECK = "import faster_whisper"


class SetupError(Exception):
    """A step failed. The message is shown in the panel as is."""


@dataclass(frozen=True)
class Layout:
    """Where a plugin install keeps things, from Decky's folders for the plugin."""

    runtime: Path  # DECKY_PLUGIN_RUNTIME_DIR, ~/homebrew/data/<plugin>
    settings: Path  # DECKY_PLUGIN_SETTINGS_DIR, ~/homebrew/settings/<plugin>
    plugin: Path  # DECKY_PLUGIN_DIR, ~/homebrew/plugins/<plugin>
    system_python: Path = SYSTEM_PYTHON

    @classmethod
    def from_env(cls, environ) -> "Layout | None":
        """The layout from Decky's env vars, or None when they are not set."""
        runtime = environ.get("DECKY_PLUGIN_RUNTIME_DIR")
        settings = environ.get("DECKY_PLUGIN_SETTINGS_DIR")
        plugin = environ.get("DECKY_PLUGIN_DIR")
        if not (runtime and settings and plugin):
            return None
        return cls(Path(runtime), Path(settings), Path(plugin))

    @property
    def venv(self) -> Path:
        return self.runtime / "venv"

    @property
    def python(self) -> Path:
        return self.venv / "bin" / "python"

    @property
    def cache(self) -> Path:
        return self.runtime / "cache"

    @property
    def voices(self) -> Path:
        return self.runtime / "voices"

    @property
    def voice_model(self) -> Path:
        return self.voices / f"{VOICE}.onnx"

    @property
    def watcher(self) -> Path:
        """Familiar's code ships in the plugin's defaults/ folder (P3 step 3)."""
        return self.defaults / "familiar" / "watcher.py"

    @property
    def piper(self) -> Path:
        """Piper's folder: the archive unpacks to piper/ with the program and its libraries."""
        return self.runtime / "piper"

    @property
    def piper_bin(self) -> Path:
        return self.piper / "piper"

    @property
    def piper_marker(self) -> Path:
        return self.piper / "familiar-piper.txt"

    @property
    def piper_archive(self) -> Path:
        """Where Decky's remote_binary puts the archive."""
        return self.plugin / "bin" / PIPER_ARCHIVE

    @property
    def whisper(self) -> Path:
        return self.runtime / "whisper" / WHISPER

    @property
    def talk_marker(self) -> Path:
        """Inside the venv: rebuilding the venv after a SteamOS update clears it too."""
        return self.venv / "familiar-talk.txt"

    @property
    def talk_status_file(self) -> Path:
        return self.runtime / "talk.json"

    @property
    def defaults(self) -> Path:
        """Familiar's code, prompts and starting files, shipped in the plugin."""
        return self.plugin / "defaults"

    @property
    def config_file(self) -> Path:
        return self.settings / "config.toml"

    @property
    def status_file(self) -> Path:
        return self.runtime / "setup.json"

    @property
    def log_file(self) -> Path:
        return self.runtime / "setup.log"

    @property
    def core_marker(self) -> Path:
        """Inside the venv, so rebuilding the venv also clears it."""
        return self.venv / "familiar-core.txt"

    def familiar_env(self) -> dict:
        """The FAMILIAR_*_DIR env vars that point the watcher at the plugin's folders."""
        return {
            "FAMILIAR_DATA_DIR": str(self.runtime),
            "FAMILIAR_CONFIG_DIR": str(self.settings),
            "FAMILIAR_CACHE_DIR": str(self.cache),
        }


def clean_env(environ) -> dict:
    """Decky's environment without its bundled library and Python paths, which would
    break /usr/bin/python3 and the venv's Python."""
    return {k: v for k, v in environ.items()
            if k not in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONHOME", "PYTHONPATH")
            and not k.startswith("_MEI")}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def read_status(layout: Layout) -> dict:
    """The status the panel shows. 'state' is needed, running, done or failed."""
    return _read(layout.status_file, STEPS, LABELS)


def talk_installed(layout: Layout) -> bool:
    """Hold to talk's libraries are in the venv and its model is in place."""
    try:
        if layout.talk_marker.read_text() != TALK_LOCK.read_text():
            return False
    except OSError:
        return False
    return all((layout.whisper / n).exists() for n, _ in WHISPER_FILES)


def read_talk_status(layout: Layout) -> dict:
    """Hold to talk for the panel: state is needed (not installed), running, done or
    failed, plus the download size."""
    data = _read(layout.talk_status_file, TALK_STEPS, TALK_LABELS)
    if data["state"] != "running":
        if talk_installed(layout):
            data["state"] = "done"
        elif data["state"] == "done":  # installed once, gone since (a rebuilt venv)
            data["state"] = "needed"
    data["size"] = TALK_SIZE
    return data


def _read(path: Path, steps: tuple, labels: dict) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        data = {"state": "needed", "step": "", "message": "", "error": "",
                "steps": dict.fromkeys(steps, "pending")}
    data["labels"] = labels
    return data


class Setup:
    """One run of the setup steps, reporting as it goes."""

    def __init__(self, layout: Layout, allow_unverified: bool = False, environ=None,
                 talk: bool = False):
        self.layout = layout
        self.talk = talk  # the hold to talk add-on instead of first-run setup
        self.steps = TALK_STEPS if talk else STEPS
        self.labels = TALK_LABELS if talk else LABELS
        self.status_file = layout.talk_status_file if talk else layout.status_file
        self.allow_unverified = allow_unverified
        self.env = clean_env(os.environ if environ is None else environ)
        self.env["PIP_CACHE_DIR"] = str(layout.cache / "pip")
        self.env.setdefault("LANG", "C.UTF-8")
        self.status = {"state": "running", "step": "", "message": "", "error": "",
                       "steps": dict.fromkeys(self.steps, "pending"), "ts": time.time()}
        self.system_version = ""

    # Reporting

    def report(self, message: str = "", **changes) -> None:
        self.status.update(changes, message=message, ts=time.time())
        write_json(self.status_file, self.status)

    def log(self, text: str) -> None:
        self.layout.log_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.layout.log_file, "a") as out:
            out.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text.rstrip()}\n")

    # Commands

    def command(self, cmd: list, timeout: int, what: str) -> str:
        """Run cmd and return its output. Raises SetupError on failure or timeout."""
        self.log("$ " + " ".join(str(c) for c in cmd))
        try:
            done = subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                                  timeout=timeout, env=self.env, check=False)
        except subprocess.TimeoutExpired as e:
            raise SetupError(f"{what} took longer than {duration(timeout)}. "
                             "Check the network and try again.") from e
        except OSError as e:
            raise SetupError(f"{what} could not start: {e.strerror or e}.") from e
        output = (done.stdout or "") + (done.stderr or "")
        self.log(output[-LOG_TAIL:] or "(no output)")
        if done.returncode != 0:
            raise SetupError(f"{what} failed. Details are in {self.layout.log_file.name}.")
        return output.strip()

    def python_version(self, python: Path, code: str = VERSION_CODE) -> str:
        out = self.command([python, "-c", code], PYTHON_TIMEOUT, "Checking Python")
        return out.splitlines()[-1].strip() if out else ""

    # Steps

    def step_python(self) -> None:
        if not self.layout.system_python.exists():
            raise SetupError(f"SteamOS has no Python at {self.layout.system_python}. "
                             "Update SteamOS and try again.")
        try:
            self.system_version = self.python_version(self.layout.system_python, PYTHON_CHECK)
        except SetupError as e:
            raise SetupError("SteamOS's Python is missing venv or ensurepip. "
                             "Update SteamOS and try again.") from e
        self.check_supported(self.system_version)

    @staticmethod
    def check_supported(version: str) -> None:
        """Stop with a clear message before pip fails on wheels for another Python."""
        if version in LOCK_PYTHONS:
            return
        def key(v: str) -> tuple[int, ...]:
            return tuple(int(x) for x in v.split(".") if x.isdigit())
        if version and key(version) > key(LOCK_PYTHONS[-1]):
            raise SetupError(f"SteamOS now has Python {version}, which this Familiar does not "
                             "support yet. Install the newest Familiar release.")
        raise SetupError(f"SteamOS has Python {version or 'of an unknown version'}, and Familiar "
                         f"needs {' or '.join(LOCK_PYTHONS)}. Update SteamOS and try again.")

    def venv_problem(self) -> str:
        """Why the venv cannot be used as is, or "" when it is fine."""
        if not self.layout.venv.exists():
            return "missing"
        if not self.layout.python.exists():
            return "its Python is gone"
        try:
            version = self.python_version(self.layout.python)
        except SetupError:
            return "its Python does not run"
        if version != self.system_version:
            return f"it is Python {version}, SteamOS now has {self.system_version}"
        return ""

    def step_venv(self) -> bool:
        problem = self.venv_problem()
        if not problem:
            return False
        if problem != "missing":
            self.log(f"Rebuilding the venv: {problem}")
            self.report("Rebuilding the Python folder after a SteamOS update.")
            shutil.rmtree(self.layout.venv, ignore_errors=True)
        self.command([self.layout.system_python, "-m", "venv", self.layout.venv],
                     VENV_TIMEOUT, "Making the Python folder")
        if not self.layout.python.exists():
            raise SetupError("Making the Python folder did not leave a Python in it.")
        return True

    def step_core(self) -> bool:
        try:
            wanted = CORE_LOCK.read_text()
        except OSError as e:
            raise SetupError("This copy of Familiar is missing its library list. "
                             "Reinstall the plugin.") from e
        try:
            if self.layout.core_marker.read_text() == wanted:
                return False
        except OSError:
            pass
        self.report("Installing libraries. This takes a few minutes.")
        self.command([self.layout.python, "-m", "pip", "install", "--disable-pip-version-check",
                      "--no-input", "--only-binary=:all:", "--require-hashes",
                      "-r", CORE_LOCK], PIP_TIMEOUT, "Installing libraries")
        self.layout.core_marker.write_text(wanted)
        return True

    def step_piper(self) -> bool:
        lay = self.layout
        try:
            if lay.piper_bin.exists() and lay.piper_marker.read_text() == PIPER_SHA256:
                return False
        except OSError:
            pass
        archive = lay.piper_archive
        if not (archive.exists() and sha256_file(archive) == PIPER_SHA256):
            archive = lay.runtime / "downloads" / PIPER_ARCHIVE
            if not (archive.exists() and sha256_file(archive) == PIPER_SHA256):
                self.download(PIPER_URL, archive, PIPER_SHA256, "the voice engine")
        self.report("Unpacking the voice engine.")
        shutil.rmtree(lay.piper, ignore_errors=True)
        try:
            with tarfile.open(archive) as tar:
                tar.extractall(lay.runtime, filter="data")
        except (tarfile.TarError, OSError) as e:
            self.log(f"Unpacking Piper failed: {e}")
            raise SetupError("Could not unpack the voice engine. Run setup again.") from e
        if not lay.piper_bin.exists():
            raise SetupError("The voice engine download did not have Piper in it.")
        lay.piper_marker.write_text(PIPER_SHA256)
        (lay.runtime / "downloads" / PIPER_ARCHIVE).unlink(missing_ok=True)
        return True

    def step_voice(self) -> bool:
        changed = False
        for name, expected in VOICE_FILES:
            path = self.layout.voices / name
            if not expected and not self.allow_unverified:
                raise SetupError(f"This version of Familiar has no checksum for {name}, "
                                 "so it was not installed.")
            if path.exists() and (not expected or sha256_file(path) == expected):
                continue
            self.download(VOICE_URL + name, path, expected, "the voice")
            changed = True
        return changed

    def step_config(self) -> bool:
        """A first config.toml from the shipped example, then keep Piper's paths right."""
        lay = self.layout
        if lay.config_file.exists():
            text = lay.config_file.read_text()
        else:
            try:
                text = (lay.defaults / "config.example.toml").read_text()
            except OSError as e:
                raise SetupError("This copy of Familiar is missing its starting settings. "
                                 "Reinstall the plugin.") from e
            text = set_option(text, "active_build", STARTING_BUILD)
        new = set_option(set_option(text, "piper_bin", str(lay.piper_bin)),
                         "piper_voice", str(lay.voice_model))
        new = talk_options(new, lay)
        if lay.config_file.exists() and new == text:
            return False
        lay.config_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = lay.config_file.with_suffix(".part")
        tmp.write_text(new)
        tmp.replace(lay.config_file)
        return True

    # Hold to talk

    def step_talk_libs(self) -> bool:
        if not self.layout.python.exists():
            raise SetupError("Run Familiar's setup first.")
        try:
            wanted = TALK_LOCK.read_text()
        except OSError as e:
            raise SetupError("This copy of Familiar is missing hold to talk's library list. "
                             "Reinstall the plugin.") from e
        try:
            if self.layout.talk_marker.read_text() == wanted:
                return False
        except OSError:
            pass
        self.report("Installing speech to text. This takes a few minutes.")
        self.command([self.layout.python, "-m", "pip", "install", "--disable-pip-version-check",
                      "--no-input", "--only-binary=:all:", "--require-hashes", "--no-deps",
                      "-r", TALK_LOCK], PIP_TIMEOUT, "Installing speech to text")
        try:
            self.command([self.layout.python, "-c", TALK_IMPORT_CHECK], PYTHON_TIMEOUT,
                         "Loading speech to text")
        except SetupError as e:
            raise SetupError("Speech to text is installed but does not load. "
                             "Try again.") from e
        self.layout.talk_marker.write_text(wanted)
        return True

    def step_talk_model(self) -> bool:
        changed = False
        for name, expected in WHISPER_FILES:
            path = self.layout.whisper / name
            if path.exists() and sha256_file(path) == expected:
                continue
            self.download(WHISPER_URL + name, path, expected, "the speech model")
            changed = True
        return changed

    def step_talk_config(self) -> bool:
        return self.step_config()

    def step_verify(self) -> None:
        try:
            self.command([self.layout.python, "-c", IMPORT_CHECK], PYTHON_TIMEOUT,
                         "Loading the libraries")
        except SetupError as e:
            raise SetupError("The libraries are installed but do not load. "
                             "Run setup again to rebuild them.") from e
        missing = [n for n, _ in VOICE_FILES if not (self.layout.voices / n).exists()]
        if missing:
            raise SetupError(f"The voice file {missing[0]} is missing. Run setup again.")
        if not self.layout.piper_bin.exists():
            raise SetupError("The voice engine is missing. Run setup again.")

    # Downloads

    def download(self, url: str, path: Path, expected: str, what: str) -> None:
        """Fetch url into path, checking the sha256 before the file is put in place."""
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        digest = hashlib.sha256()
        self.log(f"Downloading {url}")
        try:
            with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT,
                                        context=ssl_context()) as resp, \
                    open(part, "wb") as out:
                total = int(resp.headers.get("Content-Length") or 0)
                got, shown = 0, 0.0
                while chunk := resp.read(CHUNK):
                    out.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
                    if time.time() - shown > 0.5:
                        shown = time.time()
                        self.report(progress_message(what, got, total))
        except (urllib.error.URLError, OSError, ValueError) as e:
            part.unlink(missing_ok=True)
            self.log(f"Download failed: {e}")
            raise SetupError(f"Could not download {what}. "
                             "Check the network and try again.") from e
        if expected and digest.hexdigest() != expected:
            part.unlink(missing_ok=True)
            self.log(f"Checksum mismatch for {path.name}: {digest.hexdigest()}")
            raise SetupError(f"The download of {path.name} did not match its checksum, "
                             "so it was not used. Try again.")
        part.replace(path)

    # Running

    def run(self) -> dict:
        """Run every step that is not done yet. Returns the final status."""
        self.log("Setup started")
        self.report("Starting setup.")
        actions = {"python": self.step_python, "venv": self.step_venv,
                   "core": self.step_core, "piper": self.step_piper,
                   "voice": self.step_voice, "config": self.step_config,
                   "verify": self.step_verify, "talk_libs": self.step_talk_libs,
                   "talk_model": self.step_talk_model, "talk_config": self.step_talk_config}
        for step in self.steps:
            self.status["steps"][step] = "running"
            self.report(self.labels[step] + ".", step=step)
            try:
                changed = actions[step]()
            except SetupError as e:
                self.status["steps"][step] = "failed"
                self.log(f"Failed at {step}: {e}")
                self.report("", state="failed", error=str(e))
                return self.status
            except Exception as e:  # a bug, not a setup problem; keep the panel honest
                self.status["steps"][step] = "failed"
                self.log(f"Failed at {step} with {type(e).__name__}: {e}")
                self.report("", state="failed",
                            error=f"Setup stopped at {self.labels[step].lower()}: {e}")
                return self.status
            self.status["steps"][step] = "skipped" if changed is False else "done"
        self.log("Setup finished")
        self.report("Ready.", state="done", step="")
        return self.status


def run(layout: Layout, allow_unverified: bool = False) -> dict:
    return Setup(layout, allow_unverified).run()


def install_talk(layout: Layout) -> dict:
    """The hold to talk add-on. Finished parts are skipped, as in setup."""
    return Setup(layout, talk=True).run()


def talk_options(text: str, layout: Layout) -> str:
    """Hold to talk on, with the local model, when the add-on is installed; else off,
    so the watcher never tries to load a Whisper that is not there."""
    if talk_installed(layout):
        return set_option(set_option(text, "voice_enabled", True),
                          "whisper_model", str(layout.whisper))
    return set_option(text, "voice_enabled", False)


def ssl_context() -> ssl.SSLContext:
    """HTTPS checked against SteamOS's certificates (see CA_FILES), else Python's own."""
    for path in CA_FILES:
        if Path(path).exists():
            return ssl.create_default_context(cafile=path)
    return ssl.create_default_context()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def duration(seconds: int) -> str:
    return f"{seconds} s" if seconds < 60 else f"{seconds // 60} min"


def progress_message(what: str, got: int, total: int) -> str:
    mb = 1024 * 1024
    if total:
        return f"Downloading {what}: {got // mb} of {max(total // mb, 1)} MB."
    return f"Downloading {what}: {got // mb} MB."


def set_option(text: str, key: str, value: str | bool) -> str:
    """config.toml with key set to value (a string or true/false): replaces the line that sets it,
    or one commented out like '# key = ...', or adds it at the end."""
    line = f"{key} = {json.dumps(value)}"
    pattern = re.compile(rf"^(# ?)?{re.escape(key)} = .*$", re.M)
    found = [m for m in pattern.finditer(text) if not m.group(1)] or list(pattern.finditer(text))
    if found:
        m = found[0]
        return text[:m.start()] + line + text[m.end():]
    return text.rstrip("\n") + f"\n{line}\n"
