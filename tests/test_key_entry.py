"""Tests for key entry in the panel (decky-plugin/key_entry.py) and its hooks in
decky-plugin/main.py. No network: urlopen is faked, and the phone page is served on
127.0.0.1 only."""

import asyncio
import importlib.util
import io
import json
import os
import socket
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from types import SimpleNamespace

import pytest
from conftest import REPO

KEY = "sk-ant-api03-" + "Ab1_" * 22 + "xYz9"  # made up, the shape of a real one
OTHER = "sk-ant-api03-" + "Cd2-" * 22 + "q7W3"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def ke():
    return load("familiar_key_entry", REPO / "decky-plugin" / "key_entry.py")


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, msg):
        self.lines.append(str(msg))


def never_leaks(*things):
    """The key appears nowhere in these values, logs or pages."""
    for thing in things:
        text = thing if isinstance(thing, str) else json.dumps(thing, default=str)
        assert KEY not in text and OTHER not in text
        assert KEY[:-4] not in text  # not even most of it


# Shape check


def test_shape_ok(ke):
    assert ke.shape_ok(KEY)
    assert not ke.shape_ok("")
    assert not ke.shape_ok(None)
    assert not ke.shape_ok("sk-proj-" + "a" * 60)  # another provider's key
    assert not ke.shape_ok("sk-ant-short")
    assert not ke.shape_ok(KEY[:20] + " " + KEY[20:])
    assert not ke.shape_ok(KEY + "\n")
    assert not ke.shape_ok("sk-ant-" + "a" * 400)
    assert not ke.shape_ok("sk-ant-" + "é" * 40)


# The check with Anthropic


class FakeResponse:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(result, seen=None):
    def urlopen(req, timeout=None, context=None):
        if seen is not None:
            seen.append((req, timeout))
        if isinstance(result, Exception):
            raise result
        return FakeResponse(result)
    return urlopen


def http_error(code):
    return urllib.error.HTTPError("https://api.anthropic.com/v1/models", code, "x", {},
                                  io.BytesIO(b"{}"))


def test_check_key_sends_a_plain_get_with_the_key_header(ke):
    seen = []
    assert ke.check_key(KEY, urlopen=fake_urlopen(200, seen)) == ke.WORKS
    req, timeout = seen[0]
    assert req.get_method() == "GET"
    assert req.full_url == "https://api.anthropic.com/v1/models?limit=1"
    assert req.get_header("X-api-key") == KEY
    assert req.get_header("Anthropic-version") == "2023-06-01"
    assert req.data is None and timeout == ke.CHECK_TIMEOUT


@pytest.mark.parametrize("result,state", [
    (200, "works"),
    (204, "unchecked"),
    (http_error(401), "refused"),
    (http_error(403), "refused"),
    (http_error(429), "unchecked"),
    (http_error(500), "unchecked"),
    (urllib.error.URLError("no route"), "unchecked"),
    (TimeoutError(), "unchecked"),
    (OSError("network down"), "unchecked"),
])
def test_check_key_result_mapping(ke, result, state):
    assert ke.check_key(KEY, urlopen=fake_urlopen(result)) == state


# Writing the key file


def test_write_key_mode_600_and_content(ke, tmp_path):
    path = ke.write_key(tmp_path / "cfg", KEY)
    assert path == tmp_path / "cfg" / "key"
    assert path.read_text() == KEY + "\n"
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_write_key_creates_the_file_with_0600_never_wider(ke, tmp_path, monkeypatch):
    modes = []
    real_open = os.open

    def spy(path, flags, mode=0o777, *a, **kw):
        modes.append((str(path), flags, mode))
        return real_open(path, flags, mode, *a, **kw)

    monkeypatch.setattr(ke.os, "open", spy)
    ke.write_key(tmp_path, KEY)
    assert len(modes) == 1
    path, flags, mode = modes[0]
    assert mode == 0o600 and flags & os.O_CREAT and flags & os.O_EXCL
    assert path.endswith(".part")  # a temp file, then renamed


def test_write_key_is_atomic(ke, tmp_path, monkeypatch):
    ke.write_key(tmp_path, KEY)

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(ke.os, "replace", broken_replace)
    with pytest.raises(OSError):
        ke.write_key(tmp_path, OTHER)
    assert (tmp_path / "key").read_text() == KEY + "\n"  # the old key, whole
    assert [p.name for p in tmp_path.iterdir()] == ["key"]  # no temp file left


def test_write_key_replaces_the_old_key(ke, tmp_path):
    ke.write_key(tmp_path, KEY)
    ke.write_key(tmp_path, OTHER)
    assert ke.read_key(tmp_path) == OTHER
    assert [p.name for p in tmp_path.iterdir()] == ["key"]


# Typed entry and status


def entry(ke, tmp_path, state="works", log=None, clock=None):
    calls = []

    def checker(key):
        calls.append(key)
        return state if isinstance(state, str) else state.pop(0)

    e = ke.KeyEntry(tmp_path / "cfg", checker=checker, log=log or Log(),
                    clock=clock or time.time)
    return e, calls


def test_set_key_checks_then_saves(ke, tmp_path):
    log = Log()
    e, calls = entry(ke, tmp_path, "works", log)
    result = e.set_key("  " + KEY + "\n")  # pasted with spaces around it
    assert result == {"ok": True, "state": "works", "message": "Saved. The key works."}
    assert calls == [KEY]
    assert ke.read_key(tmp_path / "cfg") == KEY
    never_leaks(result, log.lines)


def test_set_key_refused_is_not_saved(ke, tmp_path):
    e, _ = entry(ke, tmp_path, "refused")
    result = e.set_key(KEY)
    assert result["ok"] is False and result["state"] == "refused"
    assert not (tmp_path / "cfg" / "key").exists()


def test_set_key_refused_keeps_the_old_key(ke, tmp_path):
    e, _ = entry(ke, tmp_path, ["works", "refused"])
    e.set_key(KEY)
    e.set_key(OTHER)
    assert ke.read_key(tmp_path / "cfg") == KEY


def test_set_key_saves_when_anthropic_cannot_be_reached(ke, tmp_path):
    e, _ = entry(ke, tmp_path, "unchecked")
    result = e.set_key(KEY)
    assert result["ok"] is True and result["state"] == "unchecked"
    assert ke.read_key(tmp_path / "cfg") == KEY


def test_set_key_bad_shape_never_reaches_anthropic(ke, tmp_path):
    e, calls = entry(ke, tmp_path)
    for bad in ("", "hello", None, 42, "sk-ant-" + "x" * 500):
        result = e.set_key(bad)
        assert result["ok"] is False and result["state"] == "bad_shape"
    assert calls == []
    assert not (tmp_path / "cfg").exists()


def test_status_missing(ke, tmp_path):
    e, calls = entry(ke, tmp_path)
    assert e.status() == {"present": False, "last4": "", "state": "missing"}
    assert calls == []


def test_status_checks_once_per_key(ke, tmp_path):
    e, calls = entry(ke, tmp_path, "works")
    e.set_key(KEY)
    assert e.status() == {"present": True, "last4": KEY[-4:], "state": "works"}
    e.status()
    assert calls == [KEY]  # the check from set_key is reused


def test_status_checks_a_key_written_elsewhere(ke, tmp_path):
    e, calls = entry(ke, tmp_path, "refused")
    ke.write_key(tmp_path / "cfg", KEY)  # install.sh, or Chris by hand
    assert e.status()["state"] == "refused"
    e.status()
    assert calls == [KEY]


def test_status_tries_again_a_minute_after_it_could_not_check(ke, tmp_path):
    now = [1000.0]
    e, calls = entry(ke, tmp_path, ["unchecked", "unchecked", "works"], clock=lambda: now[0])
    e.set_key(KEY)
    assert e.status()["state"] == "unchecked" and len(calls) == 1
    now[0] += ke.RECHECK_UNCHECKED + 1
    assert e.status()["state"] == "unchecked" and len(calls) == 2
    now[0] += ke.RECHECK_UNCHECKED + 1
    assert e.status()["state"] == "works" and len(calls) == 3


# The phone page


def page_for(ke, tmp_path, state="works", seconds=30, on_saved=None):
    log = Log()
    e, calls = entry(ke, tmp_path, state, log)
    p = ke.KeyPage(e, on_saved=on_saved or (lambda: None), seconds=seconds,
                   find_address=lambda: "127.0.0.1")
    return p, e, calls, log


def request(url, data=None, headers=None):
    """(status, body) for a GET, or a POST when data is given. Never raises for HTTP codes."""
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def post_key(url, key):
    body = urllib.parse.urlencode({"key": key}).encode()
    return request(url, body, {"Content-Type": "application/x-www-form-urlencoded"})


def wait_closed(page, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end and page.status()["active"]:
        time.sleep(0.05)
    return not page.status()["active"]


def refused_connection(url):
    try:
        urllib.request.urlopen(url, timeout=2)
    except urllib.error.HTTPError:
        return False
    except OSError:
        return True
    return False


def test_page_start_returns_url_and_expiry(ke, tmp_path):
    p, *_ = page_for(ke, tmp_path, seconds=30)
    before = time.time()
    s = p.start()
    try:
        assert s["active"] and s["url"].startswith("http://127.0.0.1:")
        token = s["url"].rsplit("/", 1)[1]
        assert len(token) >= 30
        assert before + 29 <= s["expires"] <= time.time() + 30
        assert s["saved"] is False
    finally:
        p.stop()


def test_page_needs_the_token(ke, tmp_path):
    p, *_ = page_for(ke, tmp_path)
    url = p.start()["url"]
    base, token = url.rsplit("/", 1)
    try:
        status, body = request(url)
        assert status == 200 and 'name="key"' in body and "<script" not in body
        assert "http" not in body.split("<body>")[1]  # no external assets or links
        for path in ("", "/", "/x", "/" + token[:-1], "/" + token + "x", "/favicon.ico"):
            assert request(base.rstrip("/") + path)[0] == 404
        assert post_key(base + "/wrong", KEY)[0] == 404
    finally:
        p.stop()


def test_post_saves_the_key_and_closes_the_page(ke, tmp_path):
    saved = []
    p, e, calls, log = page_for(ke, tmp_path, on_saved=lambda: saved.append(True))
    url = p.start()["url"]
    status, body = post_key(url, KEY)
    assert status == 200 and "Familiar has your key" in body
    assert ke.read_key(tmp_path / "cfg") == KEY and calls == [KEY]
    assert saved == [True]
    assert wait_closed(p)
    assert p.status() == {"active": False, "url": "", "expires": 0.0, "saved": True}
    assert refused_connection(url)  # one key, then the page is gone
    never_leaks(body, log.lines, p.status())


def test_refused_key_on_the_phone_shows_the_form_again(ke, tmp_path):
    p, *_ = page_for(ke, tmp_path, "refused")
    url = p.start()["url"]
    try:
        status, body = post_key(url, KEY)
        assert status == 400 and "refused" in body and 'name="key"' in body
        never_leaks(body)
        assert p.status()["active"]
        assert not (tmp_path / "cfg" / "key").exists()
    finally:
        p.stop()


def test_too_many_failed_posts_close_the_page(ke, tmp_path):
    p, *_ = page_for(ke, tmp_path)
    url = p.start()["url"]
    for _ in range(ke.MAX_FAILED_POSTS):
        assert post_key(url, "not a key")[0] == 400
    assert wait_closed(p)


def raw_post(url, headers: str) -> str:
    """Send only a POST's request line and headers; return the status line."""
    parts = urllib.parse.urlsplit(url)
    with socket.create_connection((parts.hostname, parts.port), timeout=5) as sock:
        sock.sendall(f"POST {parts.path} HTTP/1.1\r\nHost: x\r\n{headers}\r\n".encode())
        return sock.makefile("rb").readline().decode()


def test_oversized_body_is_refused_before_it_is_read(ke, tmp_path):
    p, e, calls, _ = page_for(ke, tmp_path)
    url = p.start()["url"]
    try:
        line = raw_post(url, f"Content-Length: {ke.MAX_BODY + 1}\r\n")
        assert " 413 " in line
        assert " 411 " in raw_post(url, "")  # no length at all
        assert calls == [] and not (tmp_path / "cfg" / "key").exists()
        assert p.status()["active"]
    finally:
        p.stop()


def test_body_at_the_limit_is_read(ke, tmp_path):
    p, e, calls, _ = page_for(ke, tmp_path, "refused")
    url = p.start()["url"]
    try:
        body = urllib.parse.urlencode({"key": KEY}).encode()
        body += b"&pad=" + b"a" * (ke.MAX_BODY - len(body) - 5)
        assert len(body) == ke.MAX_BODY
        status, _ = request(url, body, {"Content-Type": "application/x-www-form-urlencoded"})
        assert status == 400 and calls == [KEY]
    finally:
        p.stop()


def test_page_expires(ke, tmp_path):
    p, *_ = page_for(ke, tmp_path, seconds=0.3)
    url = p.start()["url"]
    assert request(url)[0] == 200
    assert wait_closed(p)
    assert refused_connection(url)
    assert p.status()["saved"] is False


def test_stop_closes_the_page(ke, tmp_path):
    p, *_ = page_for(ke, tmp_path)
    url = p.start()["url"]
    assert p.stop()["active"] is False
    time.sleep(0.5)
    assert refused_connection(url)


def test_start_again_gives_a_new_token(ke, tmp_path):
    p, *_ = page_for(ke, tmp_path)
    first = p.start()["url"]
    second = p.start()["url"]
    try:
        assert first != second
        assert refused_connection(first) or request(first)[0] == 404
        assert request(second)[0] == 200
    finally:
        p.stop()


def test_no_network_does_not_start_the_page(ke, tmp_path):
    e, _ = entry(ke, tmp_path)
    p = ke.KeyPage(e, find_address=lambda: None)
    s = p.start()
    assert s["active"] is False and "Wi-Fi" in s["error"]


def test_lan_address_is_private_or_none(ke):
    import ipaddress

    addr = ke.lan_address()
    if addr is not None:
        ip = ipaddress.ip_address(addr)
        assert ip.is_private and not ip.is_loopback


# main.py: the panel's methods


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    log = Log()
    fake = SimpleNamespace(DECKY_USER_HOME=str(tmp_path),
                           logger=SimpleNamespace(info=log, error=log))
    monkeypatch.setitem(sys.modules, "decky", fake)
    module = load("familiar_plugin_keys", REPO / "decky-plugin" / "main.py")
    module.test_log = log
    return module


class FakeWatcher:
    def __init__(self, wanted):
        self.wanted = wanted
        self.calls = []

    async def stop(self):
        self.calls.append("stop")

    async def start(self):
        self.calls.append("start")


def make_plugin(plugin, monkeypatch, wanted=True):
    p = plugin.Plugin()
    p.layout = None
    p.watcher = FakeWatcher(wanted)
    return p, plugin.key_entry


def test_plugin_set_key_saves_in_chris_config_and_restarts_the_watcher(plugin, monkeypatch,
                                                                       tmp_path):
    p, key_entry = make_plugin(plugin, monkeypatch)

    async def run():
        p._keys().checker = lambda key: "works"
        result = await p.set_key(KEY)
        status = await p.key_status()
        return result, status

    result, status = asyncio.run(run())
    assert result["ok"] and p.watcher.calls == ["stop", "start"]
    assert key_entry.read_key(tmp_path / ".config" / "familiar") == KEY
    assert status["present"] and status["last4"] == KEY[-4:] and status["state"] == "works"
    assert status["page"]["active"] is False
    never_leaks(result, status, plugin.test_log.lines)


def test_plugin_install_saves_in_its_settings_folder(plugin, monkeypatch, tmp_path):
    p, key_entry = make_plugin(plugin, monkeypatch, wanted=False)
    p.layout = SimpleNamespace(settings=tmp_path / "homebrew" / "settings" / "familiar-fresh")

    async def run():
        p._keys().checker = lambda key: "works"
        return await p.set_key(KEY)

    assert asyncio.run(run())["ok"]
    assert key_entry.read_key(tmp_path / "homebrew" / "settings" / "familiar-fresh") == KEY
    assert not (tmp_path / ".config").exists()
    assert p.watcher.calls == []  # off in the panel, or still setting up: left alone


def test_plugin_refused_key_does_not_restart(plugin, monkeypatch):
    p, _ = make_plugin(plugin, monkeypatch)

    async def run():
        p._keys().checker = lambda key: "refused"
        return await p.set_key(KEY)

    result = asyncio.run(run())
    assert not result["ok"] and p.watcher.calls == []
    never_leaks(result, plugin.test_log.lines)


def test_plugin_phone_key_restarts_the_watcher(plugin, monkeypatch, tmp_path):
    p, key_entry = make_plugin(plugin, monkeypatch)

    async def run():
        keys = p._keys()
        keys.checker = lambda key: "works"
        p.key_page.find_address = lambda: "127.0.0.1"
        page = await p.start_key_page()
        status, body = await asyncio.to_thread(post_key, page["url"], KEY)
        for _ in range(50):
            if p.watcher.calls:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.05)
        return page, status, body, await p.key_status()

    page, code, body, status = asyncio.run(run())
    assert code == 200 and p.watcher.calls == ["stop", "start"]
    assert status["page"]["saved"] is True and status["state"] == "works"
    never_leaks(page, body, status, plugin.test_log.lines)


def test_plugin_stop_key_page(plugin, monkeypatch):
    p, _ = make_plugin(plugin, monkeypatch)

    async def run():
        p._keys()
        p.key_page.find_address = lambda: "127.0.0.1"
        started = await p.start_key_page()
        stopped = await p.stop_key_page()
        return started, stopped

    started, stopped = asyncio.run(run())
    assert started["active"] and not stopped["active"]
