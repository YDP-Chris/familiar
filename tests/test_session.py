"""Tests for the play session recorder (familiar/session.py) and fight screenshots."""

import session
import watcher


def report(*names: str) -> bytes:
    data = bytearray(64)
    data[0:3] = b"\x01\x00\x09"
    for name in names:
        byte, mask = session.BUTTONS[name]
        data[byte] |= mask
    return bytes(data)


def test_known_grip_bits_match_the_layout():
    # L5 and R5 were confirmed on the Deck; the button words they sit in hold the rest.
    assert session.BUTTONS["View"][0] == 9 and session.BUTTONS["A"] == (8, 0x80)
    assert all(name not in session.BUTTONS for name in ("L4", "R4", "L5", "R5"))


def test_pressed_reports_only_new_presses():
    held = {}
    assert session.pressed(report("A"), held) == ["A"]
    assert session.pressed(report("A", "X"), held) == ["X"]  # A still held
    assert session.pressed(report(), held) == []
    assert session.pressed(report("A"), held) == ["A"]
    assert session.pressed(b"\x02" + bytes(63), held) == []  # not a controller report


def test_find_fights_needs_a_burst_and_ends_on_a_gap():
    events = [(t, "A") for t in range(0, 10, 1)]           # fight 1: 0-9 s
    events += [(30.0, "Up")] * 1                            # not combat
    events += [(40.0 + t, "X") for t in range(3)]           # too short
    events += [(100.0 + t, "Y") for t in range(0, 12, 2)]   # fight 2: 100-110 s
    assert session.find_fights(events) == [(0, 9), (100.0, 110.0)]


def test_summarize_per_fight():
    events = [(0.0, "A"), (1.0, "A"), (2.0, "B"), (3.0, "A"), (4.0, "A"), (9.0, "A"),
              (10.0, "Up")]
    s = session.summarize(events, 0.0, 120.0)
    assert s["minutes_played"] == 2.0
    assert s["presses_per_button"] == {"A": 5, "B": 1, "Up": 1}
    fight = s["fights"][0]
    assert fight["seconds"] == 9.0
    assert fight["buttons"]["A"] == {"presses": 5, "first_at": 0.0, "longest_gap": 5.0}
    assert fight["buttons"]["B"] == {"presses": 1, "first_at": 2.0, "longest_gap": 7.0}
    assert "X" in s["never_pressed_in_fights"] and "A" not in s["never_pressed_in_fights"]


def test_recorder_tracks_fights_idle_and_resets():
    now = [100.0]
    rec = session.Recorder(clock=lambda: now[0])
    assert rec.take() is None and rec.idle_seconds() == 0.0
    for _ in range(6):
        rec.feed(report("A"))
        rec.feed(report())
        now[0] += 0.5
    assert rec.in_fight()
    now[0] += 20
    assert not rec.in_fight() and rec.idle_seconds() == 20.5
    events, start, end = rec.take()
    assert len(events) == 6 and start == 100.0 and end == 102.5
    assert rec.take() is None


def test_fight_shots_limits():
    cfg = {"fight_shot_seconds": 20, "fight_shots_per_fight": 2, "fight_shots_per_session": 3}
    shots = watcher.FightShots(cfg)
    assert not shots.due(False, 0)
    assert shots.due(True, 0) and shots.fight == 1
    assert not shots.due(True, 10)        # too soon
    assert shots.due(True, 25)
    assert not shots.due(True, 50)        # two in this fight already
    assert not shots.due(False, 60)
    assert shots.due(True, 70) and shots.fight == 2
    assert not shots.due(True, 100)       # three in the session


def test_presses_right_after_a_menu_opens_are_not_a_fight():
    events = [(0.0, "View")] + [(1.0 + t, "A") for t in range(10)]
    assert session.find_fights(events) == []
    later = [(40.0 + t, "A") for t in range(10)]
    assert session.find_fights(events + later) == [(40.0, 49.0)]


def test_in_fight_ignores_presses_right_after_a_menu_opens():
    now = [100.0]
    rec = session.Recorder(clock=lambda: now[0])
    rec.feed(report("View"))
    rec.feed(report())
    for _ in range(8):  # moving through the map with face buttons
        rec.feed(report("A"))
        rec.feed(report())
        now[0] += 0.5
    assert not rec.in_fight()
    now[0] += 30
    for _ in range(6):
        rec.feed(report("X"))
        rec.feed(report())
        now[0] += 0.5
    assert rec.in_fight()


def test_last_top_changes_reads_the_newest_recap(tmp_path):
    assert watcher.last_top_changes(tmp_path) is None
    (tmp_path / "20261212-011344.md").write_text("## Top changes\n1. Old advice.\n")
    (tmp_path / "20261212-092138.md").write_text(
        "# Session recap\n\n## Session\nFine.\n\n"
        "## Top changes\n1. Use Wrath.\n2. Open with shouts.\n\n"
        "## Fights\n- Fight 8.\n")
    assert watcher.last_top_changes(tmp_path) == "1. Use Wrath.\n2. Open with shouts."
    ask = watcher.recap_ask({"fights": []}, "1. Use Wrath.")
    assert "last recap" in ask and "1. Use Wrath." in ask
    assert "last recap" not in watcher.recap_ask({"fights": []}, None)


def test_recorder_session_survives_a_restart(tmp_path):
    path = tmp_path / "session.json"
    now = [100.0]
    rec = session.Recorder(clock=lambda: now[0], path=path)
    for _ in range(6):
        rec.feed(report("X"))
        rec.feed(report())
        now[0] += 1.0
    rec.save()
    assert path.exists()
    later = session.Recorder(clock=lambda: now[0], path=path)   # the watcher restarted
    assert later.restore() == 6
    later.feed(report("Y"))
    events, start, end = later.take()
    assert len(events) == 7 and start == 100.0 and end == 106.0
    assert not path.exists() and later.restore() == 0


def test_recorder_drops_a_broken_session_file(tmp_path):
    path = tmp_path / "session.json"
    path.write_text("{not json")
    rec = session.Recorder(path=path)
    assert rec.restore() == 0 and not path.exists()


def test_game_launch_names_the_boot_and_process(monkeypatch):
    monkeypatch.setattr(session, "boot_id", lambda: "boot1")
    assert session.game_launch(4242) == "boot1:4242"
