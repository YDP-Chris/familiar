"""Tests for the plugin's first-run setup (decky-plugin/setup_env.py) and its hooks in
decky-plugin/main.py. No network and no real venv: subprocess and urllib are faked."""

import asyncio
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import REPO


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def se():
    return load("familiar_setup_env", REPO / "decky-plugin" / "setup_env.py")


@pytest.fixture
def layout(se, tmp_path):
    system = tmp_path / "usr-bin-python3"
    system.write_text("")
    defaults = tmp_path / "plugin" / "defaults"
    defaults.mkdir(parents=True)
    (defaults / "config.example.toml").write_text((REPO / "config.example.toml").read_text())
    return se.Layout(runtime=tmp_path / "data", settings=tmp_path / "settings",
                     plugin=tmp_path / "plugin", system_python=system)


class FakeSystem:
    """Stands in for subprocess.run: /usr/bin/python3, the venv's Python and pip."""

    def __init__(self, layout, version="3.14", venv_version=None):
        self.layout = layout
        self.version = version
        self.venv_version = venv_version  # what an existing venv's Python reports
        self.calls = []
        self.fail = set()  # "venv", "pip", "import", "system"
        self.timeout = set()

    def kind(self, cmd):
        if cmd[0] == str(self.layout.system_python):
            return "venv" if cmd[1:3] == ["-m", "venv"] else "system"
        if cmd[1:3] == ["-m", "pip"]:
            return "pip"
        return "import" if "anthropic" in cmd[-1] else "venv_version"

    def __call__(self, cmd, **kwargs):
        assert kwargs["timeout"] > 0 and kwargs["capture_output"]
        assert "PYTHONPATH" not in kwargs["env"]
        kind = self.kind(cmd)
        self.calls.append(kind)
        if kind in self.timeout:
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        if kind in self.fail:
            return SimpleNamespace(returncode=1, stdout="", stderr="boom")
        out = ""
        if kind == "system":
            out = self.version + "\n"
        elif kind == "venv_version":
            out = (self.venv_version or self.version) + "\n"
        elif kind == "venv":
            self.layout.python.parent.mkdir(parents=True, exist_ok=True)
            self.layout.python.write_text("")
            self.venv_version = None
        return SimpleNamespace(returncode=0, stdout=out, stderr="")


class FakeResponse(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def piper_archive() -> bytes:
    """A small stand-in for Piper's release archive: piper/piper and a library."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in (("piper/piper", b"#!piper"), ("piper/libpiper.so", b"lib")):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def voice_bytes(name: str) -> bytes:
    return b"voice bytes for " + name.encode()


@pytest.fixture
def fake(se, layout, monkeypatch):
    """Fakes subprocess and downloads; the hashes are those of the fake files."""
    system = FakeSystem(layout)
    monkeypatch.setattr(se.subprocess, "run", system)
    system.urls = []
    system.piper = piper_archive()
    monkeypatch.setattr(se, "PIPER_SHA256", sha(system.piper))
    monkeypatch.setattr(se, "VOICE_FILES", tuple((n, sha(voice_bytes(n)))
                                                 for n, _ in se.VOICE_FILES))
    monkeypatch.setattr(se, "WHISPER_FILES", tuple((n, sha(voice_bytes(n)))
                                                   for n, _ in se.WHISPER_FILES))

    def urlopen(url, timeout, context=None):
        assert timeout > 0
        system.urls.append(url)
        if url == se.PIPER_URL:
            return FakeResponse(system.piper)
        return FakeResponse(voice_bytes(url.rsplit("/", 1)[1]))

    monkeypatch.setattr(se.urllib.request, "urlopen", urlopen)
    return system


def run(se, layout, **kw):
    return se.Setup(layout, allow_unverified=kw.pop("allow", True), environ={
        "PYTHONPATH": "/decky", "LD_LIBRARY_PATH": "/tmp/_MEI1", "HOME": "/home/deck"}).run()


# Pins


def pins(path):
    return {line.strip() for line in path.read_text().splitlines()
            if line.strip() and not line.startswith("#")}


def test_core_and_voice_addon_pins_match_requirements(se):
    required = pins(REPO / "requirements.txt")
    assert set(se.CORE_PACKAGES) | set(se.VOICE_ADDON_PACKAGES) == required
    assert not any(p.startswith("faster-whisper") for p in se.CORE_PACKAGES)
    assert all("==" in p for p in se.CORE_PACKAGES + se.VOICE_ADDON_PACKAGES)


def test_voice_is_the_configured_one(se):
    assert f"{se.VOICE}.onnx" in (REPO / "config.example.toml").read_text()
    assert se.VOICE_URL.startswith("https://huggingface.co/rhasspy/piper-voices/resolve/")
    assert "/main/" not in se.VOICE_URL  # pinned to a commit
    assert all(len(h) == 64 for _, h in se.VOICE_FILES) and len(se.PIPER_SHA256) == 64


def test_lock_pins_the_core_packages_with_hashes(se):
    lines = [x.strip() for x in se.CORE_LOCK.read_text().splitlines()
             if x.strip() and not x.startswith("#")]
    pinned = {x.split()[0] for x in lines if "==" in x}
    assert set(se.CORE_PACKAGES) <= pinned
    assert not any(p.startswith("faster-whisper") for p in pinned)
    assert sum(x.startswith("--hash=sha256:") for x in lines) == len(pinned)


def test_package_json_fetches_the_same_piper(se):
    remote = json.loads((REPO / "decky-plugin" / "package.json").read_text())["remote_binary"]
    assert remote == [{"name": se.PIPER_ARCHIVE, "url": se.PIPER_URL,
                       "sha256hash": se.PIPER_SHA256}]


# Layout and paths


def test_layout_from_decky_env(se, tmp_path):
    env = {"DECKY_PLUGIN_RUNTIME_DIR": "/home/deck/homebrew/data/familiar-fresh",
           "DECKY_PLUGIN_SETTINGS_DIR": "/home/deck/homebrew/settings/familiar-fresh",
           "DECKY_PLUGIN_DIR": "/home/deck/homebrew/plugins/familiar-fresh"}
    lay = se.Layout.from_env(env)
    assert lay.python == Path("/home/deck/homebrew/data/familiar-fresh/venv/bin/python")
    assert lay.familiar_env() == {
        "FAMILIAR_DATA_DIR": str(Path("/home/deck/homebrew/data/familiar-fresh")),
        "FAMILIAR_CONFIG_DIR": str(Path("/home/deck/homebrew/settings/familiar-fresh")),
        "FAMILIAR_CACHE_DIR": str(Path("/home/deck/homebrew/data/familiar-fresh/cache")),
    }
    assert se.Layout.from_env({}) is None
    assert se.Layout.from_env({k: v for k, v in env.items() if "SETTINGS" not in k}) is None


# A full first run


def test_first_run_does_every_step_and_reports(se, layout, fake):
    status = run(se, layout)
    assert status["state"] == "done", status
    assert status["steps"] == dict.fromkeys(se.STEPS, "done")
    assert fake.calls == ["system", "venv", "pip", "import"]
    assert json.loads(layout.status_file.read_text())["state"] == "done"
    assert (layout.voices / f"{se.VOICE}.onnx").read_bytes().startswith(b"voice bytes")
    assert not list(layout.voices.glob("*.part"))
    assert layout.piper_bin.read_bytes() == b"#!piper"
    assert fake.urls[0] == se.PIPER_URL  # nothing in bin/, so it was downloaded
    assert not (layout.runtime / "downloads" / se.PIPER_ARCHIVE).exists()
    config = layout.config_file.read_text()
    assert f"piper_bin = {json.dumps(str(layout.piper_bin))}" in config
    assert f'active_build = "{se.STARTING_BUILD}"' in config
    assert "Setup finished" in layout.log_file.read_text()


def test_second_run_skips_finished_steps(se, layout, fake):
    run(se, layout)
    fake.calls.clear()
    fake.urls.clear()
    status = run(se, layout)
    assert status["state"] == "done"
    assert status["steps"]["venv"] == status["steps"]["core"] == "skipped"
    assert status["steps"]["voice"] == status["steps"]["piper"] == "skipped"
    assert status["steps"]["config"] == "skipped"
    assert fake.calls == ["system", "venv_version", "import"]  # no venv, no pip
    assert fake.urls == []


def test_pip_installs_only_the_core_pins(se, layout, fake, monkeypatch):
    seen = []
    real = fake.__call__

    def spy(cmd, **kwargs):
        seen.append(cmd)
        return real(cmd, **kwargs)

    monkeypatch.setattr(se.subprocess, "run", spy)
    run(se, layout)
    pip = next(c for c in seen if c[1:3] == ["-m", "pip"])
    assert pip[0] == str(layout.python)
    assert pip[-3:] == ["--require-hashes", "-r", str(se.CORE_LOCK)]
    assert layout.core_marker.read_text() == se.CORE_LOCK.read_text()


def test_new_pins_reinstall_core(se, layout, fake):
    run(se, layout)
    layout.core_marker.write_text("anthropic==1.0.0\n")
    fake.calls.clear()
    assert run(se, layout)["steps"]["core"] == "done"
    assert "pip" in fake.calls


# Repair


def test_repair_rebuilds_venv_after_python_update(se, layout, fake, monkeypatch):
    run(se, layout)
    monkeypatch.setattr(se, "LOCK_PYTHONS", ("3.14", "3.15"))  # a release with 3.15 locks
    stale = layout.venv / "lib" / "python3.14" / "old.py"
    stale.parent.mkdir(parents=True)
    stale.write_text("")
    fake.version = "3.15"  # SteamOS moved /usr/bin/python3; the venv still says 3.14
    fake.venv_version = "3.14"
    fake.calls.clear()
    status = run(se, layout)
    assert status["state"] == "done"
    assert status["steps"]["venv"] == status["steps"]["core"] == "done"
    assert fake.calls == ["system", "venv_version", "venv", "pip", "import"]
    assert not stale.exists()
    assert "Rebuilding the venv" in layout.log_file.read_text()


def test_repair_when_venv_python_is_gone(se, layout, fake):
    run(se, layout)
    layout.python.unlink()
    fake.calls.clear()
    status = run(se, layout)
    assert status["state"] == "done"
    assert fake.calls == ["system", "venv", "pip", "import"]


def test_repair_when_venv_python_does_not_run(se, layout, fake, monkeypatch):
    run(se, layout)
    s = se.Setup(layout, allow_unverified=True, environ={})
    s.system_version = "3.14"
    fake.fail.add("venv_version")
    assert s.venv_problem() == "its Python does not run"
    fake.fail.clear()
    assert s.venv_problem() == ""


# Failures, in Chris's words


def test_no_system_python(se, layout, fake):
    layout.system_python.unlink()
    status = run(se, layout)
    assert status["state"] == "failed" and status["steps"]["python"] == "failed"
    assert "Update SteamOS" in status["error"]
    assert fake.calls == []


def test_system_python_without_venv(se, layout, fake):
    fake.fail.add("system")
    status = run(se, layout)
    assert status["state"] == "failed"
    assert "venv or ensurepip" in status["error"]


def test_pip_failure_stops_and_points_at_the_log(se, layout, fake):
    fake.fail.add("pip")
    status = run(se, layout)
    assert status["state"] == "failed" and status["step"] == "core"
    assert status["steps"]["voice"] == "pending"
    assert "setup.log" in status["error"]
    assert not layout.core_marker.exists()
    assert "boom" in layout.log_file.read_text()


def test_pip_timeout(se, layout, fake):
    fake.timeout.add("pip")
    status = run(se, layout)
    assert status["state"] == "failed"
    assert status["error"] == ("Installing libraries took longer than 30 min. "
                               "Check the network and try again.")


def test_libraries_that_do_not_load(se, layout, fake):
    fake.fail.add("import")
    status = run(se, layout)
    assert status["state"] == "failed" and status["step"] == "verify"
    assert "do not load" in status["error"]


def test_errors_have_no_dashes_or_emojis(se, layout, fake):
    fake.fail.add("pip")
    error = run(se, layout)["error"]
    assert "—" not in error and "–" not in error
    assert all(ord(ch) < 0x2000 for ch in error)


# The voice download


def test_blank_hash_refuses_to_install(se, layout, fake, monkeypatch):
    monkeypatch.setattr(se, "VOICE_FILES", tuple((n, "") for n, _ in se.VOICE_FILES))
    status = run(se, layout, allow=False)
    assert status["state"] == "failed" and status["step"] == "voice"
    assert "no checksum" in status["error"]
    assert fake.urls == [se.PIPER_URL]  # refuses before downloading any voice file
    assert not layout.voices.exists() or not any(layout.voices.iterdir())


def test_download_checks_the_hash(se, layout, fake):
    name = f"{se.VOICE}.onnx"
    assert run(se, layout, allow=False)["state"] == "done"
    fake.urls.clear()
    assert run(se, layout, allow=False)["steps"]["voice"] == "skipped"
    assert fake.urls == []
    (layout.voices / name).write_bytes(b"corrupted")  # a bad file is fetched again
    assert run(se, layout, allow=False)["steps"]["voice"] == "done"
    assert fake.urls == [se.VOICE_URL + name]


def test_download_with_wrong_hash_is_not_kept(se, layout, fake, monkeypatch):
    name = f"{se.VOICE}.onnx"
    monkeypatch.setattr(se, "VOICE_FILES", ((name, "0" * 64),))
    status = run(se, layout, allow=False)
    assert status["state"] == "failed"
    assert "did not match its checksum" in status["error"]
    assert not (layout.voices / name).exists()
    assert not (layout.voices / (name + ".part")).exists()


def test_download_network_error(se, layout, fake, monkeypatch):
    def offline(url, timeout, context=None):
        raise urllib.error.URLError("no route")

    monkeypatch.setattr(se.urllib.request, "urlopen", offline)
    status = run(se, layout)
    assert status["state"] == "failed"
    assert status["step"] == "piper"
    assert status["error"] == ("Could not download the voice engine. "
                               "Check the network and try again.")


def test_progress_message(se):
    mb = 1024 * 1024
    assert se.progress_message("the voice", 12 * mb, 63 * mb) == (
        "Downloading the voice: 12 of 63 MB.")
    assert se.progress_message("the voice", 3 * mb, 0) == "Downloading the voice: 3 MB."


# Piper and config.toml


def test_piper_from_decky_bin_needs_no_download(se, layout, fake):
    layout.piper_archive.parent.mkdir(parents=True)
    layout.piper_archive.write_bytes(fake.piper)
    assert run(se, layout)["state"] == "done"
    assert se.PIPER_URL not in fake.urls
    assert layout.piper_bin.exists() and layout.piper_archive.exists()  # Decky's copy kept


def test_bad_piper_in_bin_is_downloaded_again(se, layout, fake):
    layout.piper_archive.parent.mkdir(parents=True)
    layout.piper_archive.write_bytes(b"tampered")
    assert run(se, layout)["state"] == "done"
    assert fake.urls[0] == se.PIPER_URL


def test_existing_config_keeps_the_players_choices(se, layout, fake):
    layout.config_file.parent.mkdir(parents=True)
    layout.config_file.write_text('active_build = "necro"\npiper_bin = "/old/piper"\n')
    status = run(se, layout)
    assert status["steps"]["config"] == "done"
    text = layout.config_file.read_text()
    assert 'active_build = "necro"' in text and "/old/piper" not in text
    assert "piper_voice = " in text


def test_set_option(se):
    text = 'a = 1\n# piper_bin = "/x"\nb = 2\n'
    assert se.set_option(text, "piper_bin", "/p") == 'a = 1\npiper_bin = "/p"\nb = 2\n'
    assert se.set_option('k = "1"\n# k = "2"\n', "k", "3") == 'k = "3"\n# k = "2"\n'
    assert se.set_option("a = 1", "k", "v") == 'a = 1\nk = "v"\n'


# Status for the panel


def test_read_status_before_setup(se, layout):
    status = se.read_status(layout)
    assert status["state"] == "needed"
    assert status["labels"]["core"] == "Installing libraries"
    layout.status_file.parent.mkdir(parents=True)
    layout.status_file.write_text("{broken")
    assert se.read_status(layout)["state"] == "needed"


def test_subprocess_env_drops_decky_paths(se, layout):
    s = se.Setup(layout, environ={"PYTHONPATH": "x", "LD_LIBRARY_PATH": "y", "_MEIPASS2": "z",
                                  "HOME": "/home/deck"})
    assert set(s.env) == {"HOME", "PIP_CACHE_DIR", "LANG"}
    assert s.env["PIP_CACHE_DIR"] == str(layout.cache / "pip")


# Hooks in main.py


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    fake = SimpleNamespace(DECKY_USER_HOME=str(tmp_path / "home"),
                           logger=SimpleNamespace(info=print, error=print))
    monkeypatch.setitem(sys.modules, "decky", fake)
    return load("familiar_plugin_setup", REPO / "decky-plugin" / "main.py")


def decky_env(tmp_path):
    return {"DECKY_PLUGIN_RUNTIME_DIR": str(tmp_path / "data"),
            "DECKY_PLUGIN_SETTINGS_DIR": str(tmp_path / "settings"),
            "DECKY_PLUGIN_DIR": str(tmp_path / "plugin")}


def test_legacy_install_is_unchanged(plugin, tmp_path):
    home = tmp_path / "home"
    (home / "familiar" / "venv" / "bin").mkdir(parents=True)
    (home / "familiar" / "venv" / "bin" / "python").write_text("")
    legacy = {**decky_env(tmp_path), "DECKY_PLUGIN_DIR": str(tmp_path / "familiar")}
    assert plugin.plugin_layout(home, legacy) is None  # Chris's plugin folder name
    assert plugin.watcher_command(home, None) == plugin.watcher_command(home)
    assert plugin.watcher_command(home)[0] == str(home / "familiar" / "venv" / "bin" / "python")
    env = plugin.child_env({}, home, 1000, None)
    assert not any(k.startswith("FAMILIAR_") for k in env)


def test_fresh_install_uses_the_setup_venv(plugin, tmp_path):
    home = tmp_path / "home"
    layout = plugin.plugin_layout(home, decky_env(tmp_path))
    assert layout is not None
    assert plugin.watcher_command(home, layout) == [
        str(tmp_path / "data" / "venv" / "bin" / "python"),
        str(tmp_path / "plugin" / "defaults" / "familiar" / "watcher.py")]
    env = plugin.child_env({"PYTHONPATH": "x"}, home, 1000, layout)
    assert env["FAMILIAR_DATA_DIR"] == str(tmp_path / "data")
    assert env["FAMILIAR_CONFIG_DIR"] == str(tmp_path / "settings")
    assert env["FAMILIAR_CACHE_DIR"] == str(tmp_path / "data" / "cache")
    assert plugin.Watcher(home, layout).log == tmp_path / "data" / "cache" / "watcher.log"
    assert plugin.plugin_layout(home, {}) is None  # outside Decky


def test_setup_status_and_start(plugin, tmp_path, monkeypatch):
    p = plugin.Plugin()
    p.layout = None
    p.setup_task = None
    assert asyncio.run(p.setup_status()) == {"state": "not_needed"}
    assert asyncio.run(p.start_setup()) == {"state": "not_needed"}

    home = tmp_path / "home"
    p.layout = plugin.plugin_layout(home, decky_env(tmp_path))
    p.watcher = plugin.Watcher(home, p.layout)
    started = []

    def fake_run(layout):
        plugin.setup_env.write_json(layout.status_file, {"state": "done", "steps": {}})
        return {"state": "done"}

    async def fake_start():
        started.append(True)

    monkeypatch.setattr(plugin.setup_env, "run", fake_run)
    monkeypatch.setattr(p.watcher, "start", fake_start)

    async def go():
        first = await p.start_setup()
        await p.setup_task
        return first, await p.setup_status()

    first, after = asyncio.run(go())
    assert first["state"] in ("needed", "running", "done")
    assert after["state"] == "done" and started == [True]


def test_setup_left_running_by_an_old_plugin_reads_as_failed(plugin, tmp_path):
    p = plugin.Plugin()
    p.layout = plugin.plugin_layout(tmp_path / "home", decky_env(tmp_path))
    p.setup_task = None
    plugin.setup_env.write_json(p.layout.status_file, {"state": "running", "steps": {}})
    status = asyncio.run(p.setup_status())
    assert status["state"] == "failed" and "Run it again" in status["error"]


# Hold to talk, the add-on


def talk(se, layout):
    return se.Setup(layout, environ={"HOME": "/home/deck"}, talk=True).run()


def test_talk_lock_is_on_top_of_the_core_lock(se):
    def names(path):
        return {x.split("==")[0].lower() for x in path.read_text().splitlines()
                if "==" in x and not x.startswith("#")}
    core, extra = names(se.CORE_LOCK), names(se.TALK_LOCK)
    assert "faster-whisper" in extra and not core & extra
    lines = [x.strip() for x in se.TALK_LOCK.read_text().splitlines() if x.strip()
             and not x.startswith("#")]
    assert sum(x.startswith("--hash=sha256:") for x in lines) == len(extra)
    assert "/main/" not in se.WHISPER_URL and all(len(h) == 64 for _, h in se.WHISPER_FILES)


def test_hold_to_talk_starts_off(se, layout, fake):
    run(se, layout)
    assert "voice_enabled = false" in layout.config_file.read_text()
    assert se.read_talk_status(layout)["state"] == "needed"
    assert se.read_talk_status(layout)["size"] == se.TALK_SIZE


def test_talk_needs_setup_first(se, layout, fake):
    status = talk(se, layout)
    assert status["state"] == "failed" and "setup first" in status["error"]


def test_talk_install(se, layout, fake, monkeypatch):
    run(se, layout)
    seen = []
    real = fake.__call__

    def spy(cmd, **kw):
        seen.append(cmd)
        return real(cmd, **kw)

    monkeypatch.setattr(se.subprocess, "run", spy)
    fake.urls.clear()
    status = talk(se, layout)
    assert status["state"] == "done", status
    pip = next(c for c in seen if c[1:3] == ["-m", "pip"])
    assert "--no-deps" in pip
    assert pip[-2:] == ["-r", str(se.TALK_LOCK)] and "--require-hashes" in pip
    assert fake.urls == [se.WHISPER_URL + n for n, _ in se.WHISPER_FILES]
    config = layout.config_file.read_text()
    assert "voice_enabled = true" in config
    assert f"whisper_model = {json.dumps(str(layout.whisper))}" in config
    assert se.read_talk_status(layout)["state"] == "done"
    fake.urls.clear()
    assert talk(se, layout)["steps"] == dict.fromkeys(se.TALK_STEPS, "skipped")
    assert fake.urls == []


def test_talk_is_needed_again_after_a_venv_rebuild(se, layout, fake):
    run(se, layout)
    talk(se, layout)
    layout.talk_marker.unlink()  # what rebuilding the venv after a SteamOS update does
    assert se.read_talk_status(layout)["state"] == "needed"
    run(se, layout)
    assert "voice_enabled = false" in layout.config_file.read_text()


def test_legacy_install_has_no_talk_download(plugin):
    p = plugin.Plugin()
    p.layout = None
    p.talk_task = None
    assert asyncio.run(p.talk_status()) == {"state": "not_needed"}
    assert asyncio.run(p.start_talk_install()) == {"state": "not_needed"}


def test_unsupported_python_stops_with_a_clear_message(se, layout, fake):
    fake.version = "3.13"
    status = run(se, layout)
    assert status["state"] == "failed" and "Update SteamOS" in status["error"]
    assert "pip" not in fake.calls
    fake.version = "3.16"
    status = run(se, layout)
    assert status["state"] == "failed" and "newest Familiar release" in status["error"]
