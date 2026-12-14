import time
from pathlib import Path

import pytest

import capture
import cleanup
import voice
import watcher

PIL = pytest.importorskip("PIL.Image")


def test_capture_name_is_steam_style_and_unique(tmp_path):
    when = time.mktime((2026, 12, 12, 0, 30, 5, 0, 0, -1))
    first = capture.capture_name(when, tmp_path)
    assert first.name == "20261212003005_1.jpg"
    first.write_bytes(b"x")
    assert capture.capture_name(when, tmp_path).name == "20261212003005_2.jpg"
    # cleanup reads the time back from the name
    assert cleanup.taken_at(first) == pytest.approx(when)


def test_to_jpeg_converts_and_leaves_no_partial_file(tmp_path):
    png = tmp_path / "shot.png"
    PIL.new("RGBA", (64, 40), (20, 30, 40, 255)).save(png)
    jpg = tmp_path / "shot.jpg"
    capture.to_jpeg(png, jpg)
    with PIL.open(jpg) as img:
        assert img.format == "JPEG" and img.size == (64, 40)
    assert not jpg.with_suffix(".part").exists()


def test_capture_returns_none_without_gamescope(monkeypatch, tmp_path):
    monkeypatch.setattr(capture, "gamescope_env", lambda: None)
    assert capture.capture(tmp_path) is None


def test_find_screenshots_includes_captures(tmp_path):
    caps = tmp_path / "captures"
    caps.mkdir()
    shot = caps / "20261212003005_1.jpg"
    shot.write_bytes(b"x")
    (caps / "20261212003005_1.part").write_bytes(b"x")  # half-written, ignored
    found = watcher.find_screenshots(tmp_path / "userdata", captures=caps)
    assert list(found) == [shot]


def test_steam_duplicates_skipped_only_in_game_mode(monkeypatch, tmp_path, capsys):
    steam_shot = tmp_path / "steam.jpg"
    cfg = {"self_capture": True}
    monkeypatch.setattr(capture, "gamescope_env", lambda: None)
    assert watcher.skip_steam_duplicate(cfg, steam_shot, set()) is False
    monkeypatch.setattr(capture, "gamescope_env", lambda: {"X": "1"})
    warned = set()
    assert watcher.skip_steam_duplicate(cfg, steam_shot, warned) is True
    assert watcher.skip_steam_duplicate(cfg, steam_shot, warned) is True
    assert capsys.readouterr().out.count("Steam Input") == 1  # warns once
    own = capture.CAPTURE_DIR / "20261212003005_1.jpg"
    assert watcher.skip_steam_duplicate(cfg, own, set()) is False
    assert watcher.skip_steam_duplicate({"self_capture": False}, steam_shot, set()) is False


def report(*bits):
    data = bytearray(64)
    data[0:3] = voice.DECK_REPORT_HEADER
    for byte, mask in bits:
        data[byte] |= mask
    return bytes(data)


def test_listener_fires_capture_on_l4_and_r4_presses(monkeypatch):
    monkeypatch.setattr(voice, "_in_thread", lambda fn: fn)  # run handlers inline
    fired = []
    cfg = {"voice_button_byte": 13, "voice_button_mask": 0x04,
           "capture_buttons": [[13, 0x02], [13, 0x04]]}
    listener = voice.GripListener(cfg, None, on_capture=lambda: fired.append(1))
    held = [False] * len(listener.buttons)
    for r in [report(), report((13, 0x02)), report((13, 0x02)), report(),
              report((13, 0x04)), report()]:
        listener.dispatch(r, held)
    assert len(fired) == 2  # one L4 press, one R4 press; holding does not repeat


def test_cleanup_also_clears_old_captures(tmp_path):
    caps = tmp_path / "captures"
    caps.mkdir()
    old = caps / "20261211220000_1.jpg"
    old.write_bytes(b"x")
    new = caps / "20261212010000_1.jpg"
    new.write_bytes(b"x")
    updated = cleanup.taken_at(Path("20261211230000_1.jpg"))
    found = cleanup.stale(tmp_path / "userdata", ["2344520"], updated, set(),
                          now=updated + 7200, captures=caps)
    assert found == [old]
