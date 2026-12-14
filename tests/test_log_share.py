"""Tests for Share logs (decky-plugin/log_share.py) and its hooks in main.py. The page is
served on 127.0.0.1 only."""

import asyncio
import importlib.util
import json
import sys
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest
from conftest import REPO

KEY = "sk-ant-api03-" + "Ab1_" * 22 + "xYz9"  # made up, the shape of a real one


@pytest.fixture
def ls():
    sys.path.insert(0, str(REPO / "decky-plugin"))
    spec = importlib.util.spec_from_file_location("familiar_log_share",
                                                  REPO / "decky-plugin" / "log_share.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while it loads
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(spec.name, None)
    sys.path.remove(str(REPO / "decky-plugin"))


def test_collect_tails_logs_and_removes_key_and_name(ls, tmp_path):
    log = tmp_path / "watcher.log"
    log.write_text("\n".join(f"line {i}" for i in range(1000))
                   + f"\nerror with {KEY}\nanswer for Vortigan\n")
    cfg = tmp_path / "config.toml"
    cfg.write_text('active_build = "barb"\nplayer_name = "Vortigan"\n')
    now = time.time()
    usage = tmp_path / "usage.jsonl"
    usage.write_text("\n".join(json.dumps(r) for r in (
        {"ts": now - 60, "kind": "live", "cost_usd": 0.005},
        {"ts": now - 30, "kind": "live", "cost_usd": 0.007},
        {"ts": now - 20 * 86400, "kind": "recap", "cost_usd": 0.2},  # too old
    )) + "\nnot json\n")
    text = ls.collect({"Version": "0.2.0"}, [ls.Source("Watcher log", log, 10),
                                             ls.Source("config.toml", cfg, 0),
                                             ls.Source("Setup", None),
                                             ls.Source("Gone", tmp_path / "nope.log")],
                      usage, player_name="Vortigan", now=now)
    assert "Version: 0.2.0" in text
    assert "line 992" in text and "line 991" not in text  # the last 10 lines only
    assert KEY not in text and "sk-ant-[removed]" in text
    assert "Vortigan" not in text and "answer for [player]" in text
    assert 'player_name = "[removed]"' in text
    assert "live: 2 calls, $0.01" in text and "recap" not in text
    assert "===== Setup =====\n(missing)" in text and "===== Gone =====\n(missing)" in text


def test_short_names_are_not_scrubbed_everywhere(ls):
    assert ls.scrub("a b c", player_name="a") == "a b c"


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, r.headers, r.read()


def test_page_serves_the_file_at_its_token_only(ls):
    page = ls.LogPage(lambda: "the logs\n", log=lambda m: None,
                      find_address=lambda: "127.0.0.1")
    s = page.start()
    try:
        assert s["active"] and s["url"].startswith("http://127.0.0.1:")
        status, headers, body = get(s["url"])  # the page with the two buttons
        assert status == 200 and headers["Content-Type"].startswith("text/html")
        assert b"Report a bug" in body and b"github.com/YDP-Chris/familiar/issues/new" in body
        assert page.status()["downloads"] == 0
        status, headers, body = get(s["url"] + "/logs.txt")
        assert status == 200 and body == b"the logs\n"
        assert headers["Content-Type"].startswith("text/plain")
        assert "attachment" in headers["Content-Disposition"]
        assert page.status()["downloads"] == 1
        base = s["url"].rsplit("/", 1)[0]
        token = s["url"].rsplit("/", 1)[1]
        for wrong in ("/", "/nope", "/" + token + "x", "/" + token + "x/logs.txt",
                      "/nope/logs.txt", "/" + token + "/other.txt"):
            with pytest.raises(urllib.error.HTTPError) as e:
                get(base + wrong)
            assert e.value.code == 404
        first = s["url"]
        again = page.start()  # a new token: the old link stops working
        assert again["url"] != first
        with pytest.raises((urllib.error.URLError, ConnectionError)):
            get(first)
    finally:
        page.stop()
    assert page.status() == {"active": False, "url": "", "expires": 0.0, "downloads": 0,
                             "bytes": 0}


def test_page_closes_when_time_is_up(ls):
    page = ls.LogPage(lambda: "x", log=lambda m: None, seconds=0.2,
                      find_address=lambda: "127.0.0.1")
    page.start()
    time.sleep(0.6)
    assert not page.status()["active"]


def test_no_network_says_so(ls):
    page = ls.LogPage(lambda: "x", log=lambda m: None, find_address=lambda: None)
    s = page.start()
    assert not s["active"] and "Wi-Fi" in s["error"]


def test_plugin_log_text_has_the_install_and_no_key(tmp_path, monkeypatch):
    fake = SimpleNamespace(DECKY_USER_HOME=str(tmp_path / "home"),
                           logger=SimpleNamespace(info=print))
    monkeypatch.setitem(sys.modules, "decky", fake)
    env = {"DECKY_PLUGIN_RUNTIME_DIR": str(tmp_path / "data"),
           "DECKY_PLUGIN_SETTINGS_DIR": str(tmp_path / "settings"),
           "DECKY_PLUGIN_DIR": str(tmp_path / "plugins" / "familiar"),
           "DECKY_PLUGIN_LOG_DIR": str(tmp_path / "logs")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    spec = importlib.util.spec_from_file_location("familiar_plugin",
                                                  REPO / "decky-plugin" / "main.py")
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    (tmp_path / "plugins" / "familiar").mkdir(parents=True)
    (tmp_path / "plugins" / "familiar" / "package.json").write_text('{"version": "0.2.0"}')
    (tmp_path / "settings").mkdir()
    (tmp_path / "settings" / "key").write_text(KEY)
    (tmp_path / "settings" / "config.toml").write_text('player_name = "Vortigan"\n')
    (tmp_path / "data" / "cache").mkdir(parents=True)
    (tmp_path / "data" / "cache" / "watcher.log").write_text("familiar: Vortigan pressed L4\n")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "2026-12-13.log").write_text("Familiar: watcher started\n")
    p = plugin.Plugin()
    p.layout = plugin.plugin_layout(tmp_path / "home", env)
    text = p._log_text()
    assert "Version: 0.2.0" in text and "Install: plugin" in text
    assert "familiar: [player] pressed L4" in text
    assert "Familiar: watcher started" in text
    assert KEY not in text and "Vortigan" not in text
    s = asyncio.run(p.log_page_status())
    assert s["active"] is False


def test_report_url_fills_the_bug_form(ls):
    import urllib.parse as up
    text = ("Familiar logs, today\nVersion: 0.2.0-beta.1\nSteamOS: 3.9.8\nInstall: plugin\n"
            "Watcher: running\n\n===== Watcher log =====\nfamiliar: captured x.jpg\n"
            "familiar: API error: overloaded\nfamiliar: API error: overloaded\n"
            + "".join(f"familiar: capture failed {i}\n" for i in range(30)))
    url = ls.report_url(text)
    assert url.startswith("https://github.com/YDP-Chris/familiar/issues/new?")
    q = up.parse_qs(up.urlsplit(url).query)
    assert q["template"] == ["bug.yml"] and q["version"] == ["0.2.0-beta.1"]
    logs = q["logs"][0]
    assert "Version 0.2.0-beta.1, SteamOS 3.9.8, plugin install, watcher running." in logs
    assert "capture failed 29" in logs and "capture failed 14" not in logs  # newest 15
    assert "API error" not in logs  # older than the newest 15
    assert "captured x.jpg" not in logs  # not an error
    assert len(url) < 6000
    assert "No errors in the logs." in up.parse_qs(up.urlsplit(
        ls.report_url('Version: 1\n{"key_ok": true, "last_error": null}\n')).query)["logs"][0]
