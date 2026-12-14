"""Tests for the focus line and cooldown cues (familiar/cues.py)."""

import json
import threading
import time

import cues
import session
import watcher

BUILD = """# Build

## Current skills
- Challenging Shout, rank 6/15. 25 second cooldown. Burns enemies.
- Ultimate: Wrath of the Berserker (rank cut off). 90 second cooldown. Knockback.
- Rallying Cry (rank cut off). Costs 20 Fury per cast.

## Controller layout (Dec 12, 2026, from Chris)
- X: Whirlwind
- Y: Rallying Cry
- LT: Challenging Shout
- RT: Wrath of the Berserker
- B: Evade
"""


def test_cooldowns_come_from_the_layout_and_skill_lines():
    assert cues.cooldowns(BUILD) == {"L2": ("Challenging Shout", 25.0),
                                     "R2": ("Wrath of the Berserker", 90.0)}
    assert cues.cooldowns("# no layout\n- Wrath: 90 second cooldown\n") == {}


def test_a_cue_starts_on_the_first_press_and_ignores_mashing():
    c = cues.Cues(["RT"])
    c.load(BUILD)
    assert list(c.cues) == ["R2"]
    assert c.due(0, fighting=True) == ["Wrath is up."]   # ready at the first fight
    assert c.due(1, fighting=True) == []                 # said once
    c.press("R2", 10, after_menu=False)                  # cast: ready again at 100
    c.press("R2", 50, after_menu=False)                  # mashed on cooldown: ignored
    assert c.due(99, fighting=True) == []
    assert c.due(100, fighting=False) == []              # not in a fight: wait
    assert c.due(130, fighting=True) == ["Wrath is up."]
    assert c.due(131, fighting=True) == []


def test_presses_in_a_menu_and_other_buttons_do_not_start_a_timer():
    c = cues.Cues(["RT"])
    c.load(BUILD)
    c.due(0, True)
    c.press("R2", 10, after_menu=True)
    c.press("X", 10, after_menu=False)
    c.reset()
    assert c.due(11, True) == ["Wrath is up."]


def test_reload_keeps_running_timers():
    c = cues.Cues(["RT", "LT"])
    c.load(BUILD)
    c.press("R2", 10, after_menu=False)
    c.load(BUILD + "\n")                                  # build file changed
    assert c.due(50, True) == ["Challenging Shout is up."]  # LT ready, Wrath cooling


def test_short_names_read_well_out_loud():
    assert cues.short_name("Wrath of the Berserker") == "Wrath"
    assert cues.short_name("War Cry") == "War Cry"
    assert cues.short_name("Challenging Shout") == "Challenging Shout"


def test_recorder_tells_cues_about_presses_and_menus():
    now = [100.0]
    seen = []
    rec = session.Recorder(clock=lambda: now[0], on_press=lambda n, t, m: seen.append((n, m)))
    data = bytearray(64)
    data[0:3] = b"\x01\x00\x09"
    for name in ("View", "R2"):
        byte, mask = session.BUTTONS[name]
        report = bytearray(data)
        report[byte] |= mask
        rec.feed(bytes(report))
        rec.feed(bytes(data))
    now[0] += 30
    byte, mask = session.BUTTONS["R2"]
    report = bytearray(data)
    report[byte] |= mask
    rec.feed(bytes(report))
    assert seen == [("View", True), ("R2", True), ("R2", False)]


def test_focus_line_reads_the_last_recap(tmp_path):
    path = tmp_path / "recap.json"
    assert cues.focus_line(path) is None
    path.write_text(json.dumps({"toast": "Fire Wrath at the start of elite fights."}))
    assert cues.focus_line(path) == ("From your last recap: Fire Wrath at the start "
                                     "of elite fights.")


def test_cue_lines_made_at_once_each_get_their_own_audio(tmp_path, monkeypatch):
    def fake_make(bin_path, voice, text, path):
        time.sleep(0.05)  # all three are being made at the same time
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
        return True

    piper = tmp_path / "piper"
    piper.write_text("")
    monkeypatch.setattr(watcher, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(watcher.tts.piper, "make", fake_make)
    monkeypatch.setattr(watcher.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(watcher, "_cue_wavs", {})
    cfg = {"speak": True, "piper_bin": str(piper), "piper_voice": "v.onnx"}
    lines = ["Wrath is up.", "War Cry is up.", "Challenging Shout is up."]
    threads = [threading.Thread(target=watcher.say_cue, args=(cfg, t, False)) for t in lines]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {t: watcher._cue_wavs[t].read_bytes().decode() for t in lines} == \
        {t: t for t in lines}
