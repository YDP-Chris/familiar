"""Tests for the Decky plugin backend's helpers (decky-plugin/main.py)."""

import importlib.util
import json
import sys
import time
from types import SimpleNamespace

import pytest
from conftest import REPO


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    fake = SimpleNamespace(DECKY_USER_HOME=str(tmp_path), logger=SimpleNamespace(info=print))
    monkeypatch.setitem(sys.modules, "decky", fake)
    spec = importlib.util.spec_from_file_location("familiar_plugin",
                                                  REPO / "decky-plugin" / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_latest_file_is_the_watchers(plugin, tmp_path):
    assert plugin.latest_file() == tmp_path / ".cache" / "familiar" / "latest.json"


def test_split_verdict(plugin):
    assert plugin.split_verdict("Keep it. More Fury regen than your ring.") == (
        "Keep it.", "More Fury regen than your ring.")
    assert plugin.split_verdict("Salvage.") == ("Salvage.", "")
    long = "Equip Fer of Bul-Kathos' Pride only if you swap sets. Keep Crucible."
    assert plugin.split_verdict(long) == ("", long)
    assert plugin.split_verdict("Nothing here for you") == ("", "Nothing here for you")


def test_read_new_only_returns_newer_answers_with_text(plugin, tmp_path):
    path = tmp_path / "latest.json"
    assert plugin.read_new(path, 0) is None  # missing file
    path.write_text("{not json")
    assert plugin.read_new(path, 0) is None
    path.write_text(json.dumps({"ts": 100.0, "text": "  "}))
    assert plugin.read_new(path, 0) is None  # empty text
    path.write_text(json.dumps({"ts": 100.0, "text": "Keep it."}))
    assert plugin.read_new(path, 100.0) is None  # not newer
    assert plugin.read_new(path, 99.0)["text"] == "Keep it."


def test_answer_payload_for_a_spoken_question(plugin):
    payload = plugin.answer_payload({"ts": 5, "text": "Salvage it. No Fury.", "kind": "voice",
                                    "question": "what about this one"})
    assert payload == {"text": "Salvage it. No Fury.", "verdict": "Salvage it.",
                       "rest": "No Fury.", "kind": "voice",
                       "question": "what about this one", "items": [], "ts": 5.0}


def test_answer_payload_keeps_gear_check_lines(plugin):
    payload = plugin.answer_payload({"ts": 5, "text": "Swap in the hammer.", "kind": "burst",
                                     "items": ["Hammer: swap it in.", " ", "Ring: keep yours."]})
    assert payload["items"] == ["Hammer: swap it in.", "Ring: keep yours."]


def test_watcher_status_running_only_when_fresh(plugin, tmp_path):
    path = tmp_path / "status.json"
    assert plugin.watcher_status(path, 1000)["running"] is False
    path.write_text(json.dumps({"ts": 990, "key_ok": True, "model": "claude-sonnet-5-5"}))
    status = plugin.watcher_status(path, 1000)
    assert status["running"] and status["key_ok"] is True
    assert plugin.watcher_status(path, 1100)["running"] is False


def test_spending_totals_and_per_press(plugin, tmp_path):
    import time
    path = tmp_path / "usage.jsonl"
    now = time.time()
    rows = [
        {"ts": now, "kind": "live", "model": "claude-sonnet-5-5", "cost_usd": 0.004},
        {"ts": now, "kind": "live", "model": "claude-sonnet-5-5", "cost_usd": 0.006},
        {"ts": now, "kind": "review", "model": "claude-sonnet-5-5", "cost_usd": 0.1},
        {"ts": now - 400 * 86400, "kind": "live", "model": "claude-opus-5-5", "cost_usd": 1.0},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    spent = plugin.spending(path, now)
    assert round(spent["today"], 3) == 0.11 and round(spent["month"], 3) == 0.11
    assert spent["per_press"]["balanced"] == {"dollars": 0.005, "measured": True}
    assert spent["per_press"]["best"]["measured"] is True  # old rows still show real cost
    assert spent["per_press"]["fast"]["measured"] is False


def test_save_setting_validates_and_merges(plugin, tmp_path):
    path = tmp_path / "cfg" / "settings.json"
    assert plugin.save_setting(path, "quality", "best")["quality"] == "best"
    settings = plugin.save_setting(path, "monthly_cap", 10)
    assert settings["monthly_cap"] == 10.0 and settings["quality"] == "best"
    assert settings["speak"] is True  # default
    for key, value in [("quality", "turbo"), ("speak", "yes"), ("monthly_cap", -1),
                       ("api_key", "x")]:
        with pytest.raises(ValueError):
            plugin.save_setting(path, key, value)
    assert json.loads(path.read_text()) == {"quality": "best", "monthly_cap": 10.0}


def test_watcher_command_uses_the_installed_venv(plugin, tmp_path):
    assert plugin.watcher_command(tmp_path) == [
        str(tmp_path / "familiar" / "venv" / "bin" / "python"),
        str(tmp_path / "familiar" / "repo" / "familiar" / "watcher.py")]


def test_child_env_drops_decky_bundle_paths(plugin, tmp_path):
    home = tmp_path / "deck"
    env = plugin.child_env({"LD_LIBRARY_PATH": "/tmp/_MEI1", "PYTHONPATH": "x",
                            "_MEIPASS2": "y", "DISPLAY": ":0", "LANG": "en_US.UTF-8"},
                           home, 1000)
    assert "LD_LIBRARY_PATH" not in env and "PYTHONPATH" not in env and "_MEIPASS2" not in env
    assert env["HOME"] == str(home) and env["USER"] == "deck"
    assert env["XDG_RUNTIME_DIR"] == "/run/user/1000" and env["DISPLAY"] == ":0"
    assert env["LANG"] == "en_US.UTF-8" and env["PYTHONUNBUFFERED"] == "1"


def test_restart_delay_backs_off(plugin):
    assert [plugin.restart_delay(n) for n in range(5)] == [5, 15, 60, 60, 60]


def test_enabled_is_a_setting(plugin, tmp_path):
    path = tmp_path / "settings.json"
    assert plugin.current_settings(path)["enabled"] is True
    assert plugin.save_setting(path, "enabled", False)["enabled"] is False


def test_orphans_are_only_our_watcher_with_parent_1(plugin, tmp_path):
    cmd = plugin.watcher_command(tmp_path)
    procs = [(10, 1, cmd), (11, 900, cmd), (12, 1, ["bash"]), (13, 1, cmd + ["x"])]
    assert plugin.orphans(procs, cmd) == [10]


def test_list_procs_reads_proc(plugin, tmp_path):
    entry = tmp_path / "42"
    entry.mkdir()
    (entry / "cmdline").write_bytes(b"/py\0watcher.py\0")
    (entry / "stat").write_text("42 (python (x)) S 1 42 42 0")
    (tmp_path / "self").mkdir()
    assert plugin.list_procs(tmp_path) == [(42, 1, ["/py", "watcher.py"])]


def test_character_settings_validate(plugin, tmp_path):
    path = tmp_path / "settings.json"
    s = plugin.save_setting(path, "active_build", "necro-minions")
    s = plugin.save_setting(path, "player_name", "  Sam ")
    plugin.save_setting(path, "target_build", "")
    for key, value in [("active_build", "../etc"), ("active_build", "Has Space"),
                       ("player_name", "x" * 41), ("target_build", 3)]:
        with pytest.raises(ValueError):
            plugin.save_setting(path, key, value)
    assert json.loads(path.read_text()) == {"active_build": "necro-minions",
                                            "player_name": "Sam", "target_build": ""}
    assert "active_build" not in s  # not a panel switch; read through builds()


def test_build_slug(plugin):
    assert plugin.build_slug("Necro Minions 2!") == "necro-minions-2"
    assert plugin.build_slug("  --  ") == ""


def test_builds_lists_files_and_what_is_in_effect(plugin, tmp_path):
    cfg_dir = tmp_path / ".config" / "familiar"
    (cfg_dir / "builds").mkdir(parents=True)
    repo = tmp_path / "familiar" / "repo" / "builds"
    repo.mkdir(parents=True)
    (repo / "_template.md").write_text("# <Character name>\n")
    (repo / "barb.md").write_text("# Old title\n")
    (cfg_dir / "builds" / "barb.md").write_text("# Vortigan: Barbarian\n")
    (cfg_dir / "builds" / "crit.md").write_text("# <Character name>: <Class>\n")
    (cfg_dir / "config.toml").write_text('active_build = "barb"\ntarget_build = "crit"\n'
                                         'player_name = "Chris"\n')
    settings = cfg_dir / "settings.json"
    b = plugin.builds(plugin.folders(tmp_path), settings)
    assert b["list"] == [{"name": "barb", "title": "Vortigan: Barbarian"},
                         {"name": "crit", "title": ""}]
    assert (b["active"], b["target"], b["player_name"]) == ("barb", "crit", "Chris")
    settings.write_text(json.dumps({"active_build": "crit", "player_name": ""}))
    b = plugin.builds(plugin.folders(tmp_path), settings)
    assert (b["active"], b["target"], b["player_name"]) == ("crit", "", "")
    settings.write_text(json.dumps({"active_build": "new-necro"}))
    new = plugin.builds(plugin.folders(tmp_path), settings)["list"]
    assert {"name": "new-necro", "title": ""} in new


# Which folders the panel reads: Chris's legacy install keeps ~/familiar and friends,
# a plugin install (familiar-fresh) uses only the plugin's own folders.

def decky_env(home, name="familiar-fresh"):
    return {"DECKY_PLUGIN_RUNTIME_DIR": str(home / "homebrew" / "data" / name),
            "DECKY_PLUGIN_SETTINGS_DIR": str(home / "homebrew" / "settings" / name),
            "DECKY_PLUGIN_DIR": str(home / "homebrew" / "plugins" / name)}


def legacy_home(home):
    """Chris's install: the venv, a recap, an answer, settings, usage and a build."""
    (home / "familiar" / "venv" / "bin").mkdir(parents=True)
    (home / "familiar" / "venv" / "bin" / "python").write_text("")
    cache = home / ".cache" / "familiar"
    cache.mkdir(parents=True)
    (cache / "latest.json").write_text(json.dumps({"ts": 5, "text": "Keep it."}))
    (cache / "recap.json").write_text(json.dumps({"ts": 5, "toast": "Good run."}))
    cfg = home / ".config" / "familiar"
    (cfg / "builds").mkdir(parents=True)
    (cfg / "builds" / "barb.md").write_text("# Vortigan: Barbarian\n")
    (cfg / "config.toml").write_text('active_build = "barb"\nplayer_name = "Chris"\n')
    (cfg / "settings.json").write_text(json.dumps({"quality": "best"}))
    (home / "familiar" / "usage.jsonl").write_text(
        json.dumps({"ts": time.time(), "kind": "live", "model": "claude-opus-5-5",
                    "cost_usd": 1.0}))


def test_legacy_folders_are_unchanged(plugin, tmp_path):
    f = plugin.folders(tmp_path)
    assert f.data == tmp_path / "familiar"
    assert f.config == tmp_path / ".config" / "familiar"
    assert f.cache == tmp_path / ".cache" / "familiar"
    assert f.repo_builds == tmp_path / "familiar" / "repo" / "builds"
    assert plugin.latest_file() == plugin.latest_file(f) == f.cache / "latest.json"
    assert plugin.recap_file() == f.cache / "recap.json"
    assert plugin.status_file() == f.cache / "status.json"
    assert plugin.usage_file() == tmp_path / "familiar" / "usage.jsonl"
    assert plugin.settings_file() == tmp_path / ".config" / "familiar" / "settings.json"


def test_legacy_install_has_no_layout_even_with_decky_env(plugin, tmp_path):
    legacy_home(tmp_path)
    assert plugin.plugin_layout(tmp_path, decky_env(tmp_path, "familiar")) is None
    watcher = plugin.Watcher(tmp_path, None)
    assert watcher.log == tmp_path / ".cache" / "familiar" / "watcher.log"


def test_familiar_fresh_uses_its_own_folders_next_to_chris_venv(plugin, tmp_path):
    legacy_home(tmp_path)  # ~/familiar/venv is there, as on Chris's Deck
    layout = plugin.plugin_layout(tmp_path, decky_env(tmp_path, "familiar-fresh"))
    assert layout is not None
    assert layout.plugin == tmp_path / "homebrew" / "plugins" / "familiar-fresh"
    f = plugin.folders(tmp_path, layout)
    assert tmp_path / "homebrew" in f.data.parents and tmp_path / "homebrew" in f.cache.parents
    assert tmp_path / "homebrew" in f.config.parents
    assert plugin.watcher_command(tmp_path, layout)[0] == str(layout.python)


def test_plugin_named_familiar_without_venv_uses_its_own_folders(plugin, tmp_path):
    layout = plugin.plugin_layout(tmp_path, decky_env(tmp_path, "familiar"))
    assert layout is not None and layout.plugin.name == "familiar"


def test_fresh_install_folders_match_the_watchers_env(plugin, tmp_path):
    layout = plugin.plugin_layout(tmp_path, decky_env(tmp_path))
    assert layout is not None
    f = plugin.folders(tmp_path, layout)
    env = layout.familiar_env()
    assert f.data == plugin.Path(env["FAMILIAR_DATA_DIR"])
    assert f.config == plugin.Path(env["FAMILIAR_CONFIG_DIR"])
    assert f.cache == plugin.Path(env["FAMILIAR_CACHE_DIR"])
    assert f.repo_builds == layout.watcher.parent.parent / "builds"
    # The watcher's lock is CACHE/watcher.lock, so the two installs hold different locks.
    assert f.cache != plugin.folders(tmp_path).cache
    assert plugin.Watcher(tmp_path, layout).log == f.cache / "watcher.log"
    child = plugin.child_env({}, tmp_path, 1000, layout)
    assert {k: child[k] for k in env} == env


def test_fresh_install_never_reads_or_writes_chris_files(plugin, tmp_path):
    import asyncio
    legacy_home(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    layout = plugin.plugin_layout(tmp_path, decky_env(tmp_path))
    f = plugin.folders(tmp_path, layout)
    seed = f.repo_builds
    seed.mkdir(parents=True)
    (seed / "_template.md").write_text("# <Character name>\n")

    p = plugin.Plugin()
    p.layout, p.setup_task, p.last = layout, None, None
    assert p.folders == f
    p.watcher = plugin.Watcher(tmp_path, layout)
    state = asyncio.run(p.get_state())
    assert state["recap"] is None and state["spending"]["month"] == 0
    assert state["settings"]["quality"] == "balanced"
    assert state["builds"] == {"list": [], "active": "", "target": "", "player_name": ""}
    assert state["setup"]["state"] == "needed"
    assert asyncio.run(p.last_answer()) is None

    asyncio.run(p.set_setting("quality", "fast"))
    assert json.loads((f.config / "settings.json").read_text()) == {"quality": "fast"}
    after = {q: q.read_bytes() for q in before}
    assert after == before  # Chris's files untouched
    home_files = {q for q in tmp_path.rglob("*") if q.is_file()
                  and "homebrew" not in q.parts}
    assert home_files == set(before)  # nothing new outside the plugin's folders


def test_legacy_plugin_reads_chris_files(plugin, tmp_path):
    import asyncio
    legacy_home(tmp_path)
    p = plugin.Plugin()
    p.layout = plugin.plugin_layout(tmp_path, decky_env(tmp_path, "familiar"))
    p.setup_task, p.last = None, None
    p.watcher = plugin.Watcher(tmp_path, p.layout)
    state = asyncio.run(p.get_state())
    assert state["recap"]["toast"] == "Good run."
    assert state["settings"]["quality"] == "best"
    assert state["builds"]["active"] == "barb" and state["builds"]["player_name"] == "Chris"
    assert state["spending"]["month"] == 1.0
    assert state["setup"] == {"state": "not_needed"}
    assert asyncio.run(p.last_answer())["text"] == "Keep it."


def test_alive_reads_proc_state(plugin, tmp_path, monkeypatch):
    stats = {1: "1 (python3 (x)) S 0 1", 2: "2 (watcher) Z 1 2"}

    def read_text(self):
        pid = int(self.parts[-2])
        if pid not in stats:
            raise FileNotFoundError
        return stats[pid]

    monkeypatch.setattr(plugin.Path, "read_text", read_text)
    assert plugin.alive(1)  # running, even with ")" in its name
    assert not plugin.alive(2)  # a zombie has exited
    assert not plugin.alive(3)  # gone


def test_dev_code_runs_the_watcher_from_a_repo_clone(plugin, tmp_path):
    env = {"DECKY_PLUGIN_RUNTIME_DIR": str(tmp_path / "data"),
           "DECKY_PLUGIN_SETTINGS_DIR": str(tmp_path / "settings"),
           "DECKY_PLUGIN_DIR": str(tmp_path / "plugins" / "familiar")}
    home = tmp_path / "home"
    layout = plugin.plugin_layout(home, env)
    shipped = str(layout.watcher)
    assert plugin.watcher_command(home, layout)[1] == shipped  # players: no dev_code file
    (tmp_path / "settings").mkdir()
    (tmp_path / "settings" / "dev_code").write_text("")
    assert plugin.watcher_command(home, layout)[1] == shipped  # no clone there: shipped code
    repo_watcher = home / "familiar" / "repo" / "familiar" / "watcher.py"
    repo_watcher.parent.mkdir(parents=True)
    repo_watcher.write_text("")
    assert plugin.watcher_command(home, layout) == [str(layout.python), str(repo_watcher)]
    other = tmp_path / "clone" / "familiar" / "watcher.py"
    other.parent.mkdir(parents=True)
    other.write_text("")
    (tmp_path / "settings" / "dev_code").write_text(str(tmp_path / "clone") + "\n")
    assert plugin.watcher_command(home, layout)[1] == str(other)
