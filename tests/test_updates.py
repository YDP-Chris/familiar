"""Tests for the update check (decky-plugin/updates.py) and its hook in main.py. No
network: GitHub's answers are made up here."""

import asyncio
import importlib.util
import json
import sys
import urllib.error
from types import SimpleNamespace

import pytest
from conftest import REPO

ZIP_SHA = "ab" * 32


@pytest.fixture
def up():
    spec = importlib.util.spec_from_file_location("familiar_updates",
                                                  REPO / "decky-plugin" / "updates.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def release(tag, prerelease=False, draft=False, assets=("familiar.zip", "SHA256SUMS")):
    base = f"https://github.com/YDP-Chris/familiar/releases/download/{tag}"
    return {"tag_name": tag, "prerelease": prerelease, "draft": draft,
            "html_url": f"https://github.com/YDP-Chris/familiar/releases/tag/{tag}",
            "assets": [{"name": a, "browser_download_url": f"{base}/{a}"} for a in assets]}


def test_versions_sort_like_semver(up):
    order = ["0.1.0", "0.2.0-beta.1", "0.2.0-beta.2", "0.2.0-beta.10", "0.2.0-rc.1",
             "0.2.0", "0.2.1", "0.10.0", "1.0.0"]
    keys = [up.parse_version(v) for v in order]
    assert keys == sorted(keys)
    assert up.parse_version("v0.2.0") == up.parse_version("0.2.0")
    assert up.parse_version("latest") is None
    assert up.is_prerelease("0.2.0-beta.2") and not up.is_prerelease("0.2.0")


def test_a_beta_install_is_offered_the_newest_release_beta_or_not(up):
    releases = [release("v0.2.0-beta.3", True), release("v0.2.0-beta.2", True),
                release("v0.1.0")]
    found = up.newest(releases, "0.2.0-beta.2")
    assert found["version"] == "0.2.0-beta.3"
    assert found["zip"].endswith("/v0.2.0-beta.3/familiar.zip")
    assert up.newest(releases + [release("v0.2.0")], "0.2.0-beta.2")["version"] == "0.2.0"


def test_a_stable_install_is_offered_only_stable_releases(up):
    releases = [release("v0.3.0-beta.1", True), release("v0.2.1"), release("v0.2.0")]
    assert up.newest(releases, "0.2.0")["version"] == "0.2.1"
    assert up.newest(releases[:1], "0.2.0") is None


def test_skips_drafts_older_releases_and_releases_without_the_zip(up):
    releases = [release("v0.9.0", draft=True), release("v0.8.0", assets=("familiar.zip",)),
                release("v0.1.0"), {"tag_name": "nightly"}, "junk"]
    assert up.newest(releases, "0.2.0") is None
    assert up.newest([release("v0.3.0")], "?") is None  # unknown own version: never offer


def test_zip_hash_reads_sha256sums(up):
    sums = f"{'cd' * 32}  other.zip\n{ZIP_SHA}  familiar.zip\n"
    assert up.zip_hash(sums) == ZIP_SHA
    assert up.zip_hash(f"{ZIP_SHA.upper()} *familiar.zip") == ZIP_SHA
    assert up.zip_hash("nothing here") is None
    assert up.zip_hash("abc  familiar.zip") is None


def test_check_returns_the_zip_and_its_hash(up):
    pages = {up.RELEASES: json.dumps([release("v0.2.0-beta.3", True)]).encode(),
             "https://github.com/YDP-Chris/familiar/releases/download/v0.2.0-beta.3/SHA256SUMS":
                 f"{ZIP_SHA}  familiar.zip\n".encode()}
    result = up.check("0.2.0-beta.2", None, get=lambda url, ctx: pages[url])
    assert result == {"current": "0.2.0-beta.2", "available": True, "version": "0.2.0-beta.3",
                      "url": "https://github.com/YDP-Chris/familiar/releases/download/"
                             "v0.2.0-beta.3/familiar.zip",
                      "sha256": ZIP_SHA,
                      "notes": "https://github.com/YDP-Chris/familiar/releases/tag/v0.2.0-beta.3"}


def test_check_never_offers_an_update_it_cannot_verify(up):
    pages = {up.RELEASES: json.dumps([release("v0.3.0")]).encode()}

    def get(url, ctx):
        return pages.get(url, b"no sums")
    result = up.check("0.2.0", None, get=get)
    assert result["available"] is False and "checksum" in result["error"]


def test_check_reports_network_errors(up):
    def offline(url, ctx):
        raise urllib.error.URLError("no network")
    result = up.check("0.2.0", None, get=offline)
    assert result["available"] is False and "GitHub" in result["error"]
    assert up.check("0.2.0", None, get=lambda u, c: b"not json")["available"] is False


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    fake = SimpleNamespace(DECKY_USER_HOME=str(tmp_path), logger=SimpleNamespace(info=print))
    monkeypatch.setitem(sys.modules, "decky", fake)
    plugin_dir = tmp_path / "plugin"
    plugin_dir.mkdir()
    (plugin_dir / "package.json").write_text('{"version": "0.2.0-beta.2"}')
    (plugin_dir / "plugin.json").write_text('{"name": "Familiar"}')
    monkeypatch.setenv("DECKY_PLUGIN_DIR", str(plugin_dir))
    spec = importlib.util.spec_from_file_location("familiar_plugin",
                                                  REPO / "decky-plugin" / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_update_status_asks_github_once_a_day_and_honors_the_switch(plugin, monkeypatch):
    calls = []

    def check(current, ctx):
        calls.append(current)
        return {"current": current, "available": True, "version": "0.2.0-beta.3",
                "url": "u", "sha256": ZIP_SHA, "notes": "n"}
    monkeypatch.setattr(plugin.updates, "check", check)
    p = plugin.Plugin()
    first = asyncio.run(p.update_status())
    assert first["available"] and first["name"] == "Familiar" and calls == ["0.2.0-beta.2"]
    asyncio.run(p.update_status())
    assert len(calls) == 1  # cached for a day
    asyncio.run(p.update_status(True))
    assert len(calls) == 2  # forced
    p.update_checked -= plugin.updates.CHECK_EVERY
    asyncio.run(p.update_status())
    assert len(calls) == 3  # a day later
    asyncio.run(p.set_setting("updates", False))
    off = asyncio.run(p.update_status(True))
    assert off == {"current": "0.2.0-beta.2", "available": False, "off": True}
    assert len(calls) == 3
