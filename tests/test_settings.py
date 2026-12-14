"""Tests for panel settings over config.toml (familiar/settings.py) and the monthly cap."""

import json
import time

import settings
import usage
import watcher


def test_load_keeps_only_valid_settings(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"quality": "best", "speak": False, "banner": "no",
                                "monthly_cap": 10, "evil": 1, "cleanup": 1}))
    assert settings.load(path) == {"quality": "best", "speak": False, "monthly_cap": 10.0}
    path.write_text("[1, 2]")
    assert settings.load(path) == {}
    assert settings.load(tmp_path / "missing.json") == {}


def test_apply_lays_settings_over_base_in_place(tmp_path):
    path = tmp_path / "settings.json"
    base = {"model": "claude-sonnet-5-5", "speak": True, "banner": True, "monthly_cap": 0.0}
    cfg = dict(base)
    same = cfg
    path.write_text(json.dumps({"quality": "fast", "speak": False, "monthly_cap": 5}))
    settings.apply(cfg, base, path)
    assert same is cfg
    assert cfg["model"] == "claude-haiku-5-5" and cfg["speak"] is False
    assert cfg["monthly_cap"] == 5.0 and cfg["banner"] is True
    path.write_text("{}")  # settings removed: back to config.toml
    settings.apply(cfg, base, path)
    assert cfg == base


def test_write_status(tmp_path):
    path = tmp_path / "status.json"
    settings.write_status({"key_ok": True}, path)
    data = json.loads(path.read_text())
    assert data["key_ok"] is True and data["ts"] > 0 and data["pid"] > 0


def test_month_total_counts_only_this_month(tmp_path):
    path = tmp_path / "usage.jsonl"
    now = time.time()
    rows = [{"ts": now, "cost_usd": 0.5}, {"ts": now - 1, "cost_usd": None},
            {"ts": now - 400 * 86400, "cost_usd": 9.0}]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    assert usage.month_total(path, now) == 0.5
    assert usage.month_total(tmp_path / "missing.jsonl") == 0.0


def test_over_cap(monkeypatch):
    monkeypatch.setattr(usage, "month_total", lambda: 12.0)
    assert not watcher.over_cap({"monthly_cap": 0.0})
    assert not watcher.over_cap({"monthly_cap": 20.0})
    assert watcher.over_cap({"monthly_cap": 10.0})


def test_player_name_from_the_panel(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"player_name": "  Sam "}))
    cfg = {}
    settings.apply(cfg, {"player_name": ""}, path)
    assert cfg["player_name"] == "Sam"
    path.write_text(json.dumps({"player_name": 7}))
    settings.apply(cfg, {"player_name": ""}, path)
    assert cfg["player_name"] == ""


def test_build_choice_from_the_panel(tmp_path):
    path = tmp_path / "settings.json"
    base = {"active_build": "barb", "target_build": "crit", "player_name": ""}
    cfg = {}
    path.write_text(json.dumps({"active_build": "crit"}))
    settings.apply(cfg, base, path)
    assert cfg["active_build"] == "crit" and cfg["target_build"] == ""  # not its own target
    path.write_text(json.dumps({"active_build": "", "target_build": ""}))
    settings.apply(cfg, base, path)
    assert cfg["active_build"] == "barb" and cfg["target_build"] == ""
    path.write_text(json.dumps({"active_build": "../x", "target_build": "Bad Name"}))
    settings.apply(cfg, base, path)
    assert cfg["active_build"] == "barb" and cfg["target_build"] == "crit"
