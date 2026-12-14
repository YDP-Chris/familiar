import json
import re
import sys
import threading
import time
import tomllib

import pytest
from conftest import REPO, FakeClient, make_message

import watcher

CFG = {
    "model": "claude-haiku-5-5",
    "max_tokens": 200,
    "live_effort": "low",
    "active_build": "whirlwind-barbarian",
}


def test_ask_parses_structured_reply(image, usage_file):
    client = FakeClient(make_message({"screen": "item_tooltip", "text": " Keep the ring. "}))
    screen, text, dollars, equipped = watcher.ask(client, CFG, image)
    assert (screen, text, equipped) == ("item_tooltip", "Keep the ring.", "")
    assert dollars == pytest.approx((1000 * 0.10 + 100 * 0.50) / 1_000_000)
    rows = [json.loads(line) for line in usage_file.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["kind"] == "live" and rows[0]["images"] == 1


def test_ask_request_shape(image):
    client = FakeClient(make_message({"screen": "gameplay", "text": "Back off."}))
    watcher.ask(client, CFG, image)
    call = client.messages.calls[0]
    assert call["thinking"] == {"type": "disabled"}
    assert call["output_config"]["effort"] == "low"
    fmt = call["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"] == watcher.LIVE_SCHEMA
    assert call["model"] == "claude-haiku-5-5" and call["max_tokens"] == 200
    content = call["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[1]["type"] == "text"
    # The prompt and build file go in one cached system block.
    (block,) = call["system"]
    assert "Active character and build" in block["text"]
    assert block["cache_control"] == {"type": "ephemeral"}


@pytest.mark.parametrize("model, thinking", [
    ("claude-haiku-5-5", {"type": "disabled"}),
    ("claude-sonnet-5-5", {"type": "between_tools"}),
    ("claude-opus-5-5", None),
])
def test_ask_turns_thinking_off_per_model(image, model, thinking):
    client = FakeClient(make_message({"screen": "gameplay", "text": "Back off."}, model=model))
    watcher.ask(client, {**CFG, "model": model}, image)
    assert client.messages.calls[0].get("thinking") == thinking


def test_pending_review_survives_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(watcher, "PENDING_FILE", tmp_path / "pending_review.json")
    monkeypatch.setattr(watcher, "CACHE_DIR", tmp_path)
    kept = tmp_path / "a.jpg"
    kept.write_bytes(b"x")
    gone = tmp_path / "deleted.jpg"
    watcher.save_pending([(kept, "paragon_board"), (gone, "skill_tree")], 123.0)
    shots, last = watcher.load_pending()
    assert shots == [(kept, "paragon_board")] and last == 123.0
    watcher.save_pending([], 0.0)
    assert not (tmp_path / "pending_review.json").exists()
    assert watcher.load_pending() == ([], 0.0)


def test_ask_raises_on_empty_text(image):
    client = FakeClient(make_message({"screen": "gameplay", "text": "   "}))
    with pytest.raises(RuntimeError, match="empty reply"):
        watcher.ask(client, CFG, image)


def test_ask_raises_when_cut_off_but_still_records_cost(image, usage_file):
    client = FakeClient(make_message('{"screen": "gameplay", "te', stop_reason="max_tokens"))
    with pytest.raises(RuntimeError, match="max_tokens"):
        watcher.ask(client, CFG, image)
    assert len(usage_file.read_text().splitlines()) == 1


def test_find_screenshots_skips_thumbnails_and_sees_new_folders(tmp_path):
    shots = tmp_path / "111" / "760" / "remote" / "2344520" / "screenshots"
    (shots / "thumbnails").mkdir(parents=True)
    (shots / "a.jpg").write_bytes(b"x")
    (shots / "thumbnails" / "a.jpg").write_bytes(b"x")
    (shots / "notes.txt").write_text("x")
    assert set(watcher.find_screenshots(tmp_path)) == {shots / "a.jpg"}

    later = tmp_path / "222" / "760" / "remote" / "999" / "screenshots"
    later.mkdir(parents=True)
    (later / "b.PNG").write_bytes(b"x")
    assert set(watcher.find_screenshots(tmp_path)) == {shots / "a.jpg", later / "b.PNG"}


def test_wait_until_written_returns_after_size_settles(tmp_path):
    path = tmp_path / "growing.jpg"
    path.write_bytes(b"a")

    def grow():
        for _ in range(3):
            time.sleep(0.02)
            with open(path, "ab") as f:
                f.write(b"more")

    t = threading.Thread(target=grow)
    t.start()
    watcher.wait_until_written(path, settle=0.05)
    t.join()
    assert path.stat().st_size == 1 + 3 * 4


def test_example_config_names_a_build_that_can_start():
    """A build name with no file in builds/ starts from the template."""
    with open(REPO / "config.example.toml", "rb") as f:
        cfg = tomllib.load(f)
    assert re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,59}", cfg["active_build"])
    assert (REPO / "builds" / f"{cfg['active_build']}.md").is_file() or (
        REPO / "builds" / "_template.md").is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="flock is Linux only")
def test_only_one_watcher_holds_the_lock(tmp_path):
    first = watcher.take_lock(tmp_path / "watcher.lock")
    assert first is not None
    assert watcher.take_lock(tmp_path / "watcher.lock") is None
    first.close()
    assert watcher.take_lock(tmp_path / "watcher.lock") is not None


def test_a_single_press_is_answered_on_its_own(tmp_path):
    burst = watcher.Burst(gap=4.0, max_images=12)
    assert burst.add(tmp_path / "a.jpg", 100.0) is False
    assert burst.add(tmp_path / "b.jpg", 110.0) is False  # too far apart
    assert burst.due(200.0) is None


def test_quick_captures_become_one_gear_check(tmp_path):
    burst = watcher.Burst(gap=4.0, max_images=3)
    a, b, c, d = (tmp_path / f"{n}.jpg" for n in "abcd")
    assert burst.add(a, 100.0) is False      # answered on its own
    assert burst.add(b, 101.0) is True       # joins, with a
    assert burst.add(c, 103.5) is True
    assert burst.add(d, 106.0) is True       # over the limit, still not answered alone
    assert burst.due(109.0) is None          # still within the gap
    assert burst.due(110.5) == [a, b, c]
    assert burst.dropped_last == 1           # d was left out, and the watcher says so
    assert burst.due(111.0) is None
    assert burst.add(tmp_path / "e.jpg", 112.0) is False  # starts fresh


def test_ask_burst_asks_each_image_and_combines(image, usage_file):
    reply = {"screen": "item_tooltip", "name": "Impact Hammer", "verdict": "swap",
             "reason": "x25% Damage Over Time beats x8% All Damage.",
             "equipped": " Thousand-Eye Reaver "}
    client = FakeClient(make_message(reply))
    screens, items, text, cost, equipped = watcher.ask_burst(
        client, {**CFG, "burst_workers": 2}, [image, image])
    assert equipped == ["Thousand-Eye Reaver", "Thousand-Eye Reaver"]
    assert screens == ["item_tooltip", "item_tooltip"]
    assert items[0] == "Impact Hammer: Swap it in. x25% Damage Over Time beats x8% All Damage."
    assert text == "Swap in Impact Hammer."  # the same item twice is named once
    assert len(client.messages.calls) == 2 and cost > 0
    call = client.messages.calls[0]
    assert call["output_config"]["format"]["schema"] == watcher.ITEM_SCHEMA
    assert "Active character and build" in call["system"][0]["text"]  # same cache as live
    rows = [json.loads(line) for line in usage_file.read_text().splitlines()]
    assert [r["kind"] for r in rows] == ["burst", "burst"]


def test_item_line_drops_a_repeated_verdict():
    item = {"name": "Ring", "verdict": "keep_yours", "reason": "Keep it. Loses Fury On Kill."}
    assert watcher.item_line(item) == "Ring: Keep yours. Loses Fury On Kill."
    item = {"name": "Ring", "verdict": "keep_yours", "reason": "Loses Fury On Kill and 5% Crit."}
    assert watcher.item_line(item) == "Ring: Keep yours. Loses Fury On Kill and 5% Crit."


def test_combine_names_only_what_to_act_on():
    def item(name, verdict):
        return {"name": name, "verdict": verdict, "reason": ""}
    assert watcher.combine([item("A", "keep_yours"), item("B", "salvage")]) == \
        "Keep everything you have on."
    assert watcher.combine([item("Hammer", "swap"), item("Ring", "keep_yours")]) == \
        "Swap in Hammer. Keep everything else."
    assert watcher.combine([item("A", "swap"), item("B", "swap"), item("C", "swap")]) == \
        "Swap in A, B and C."
    assert watcher.combine([]) == "Nothing to act on here."


def test_combine_keeps_items_for_the_target_build():
    def item(name, verdict):
        return {"name": name, "verdict": verdict, "reason": ""}
    assert watcher.combine([item("Ring", "keep_for_target"), item("Helm", "salvage")]) == \
        "Nothing to swap. Keep Ring for later. Keep everything you have on."
    assert watcher.combine([item("Mace", "swap"), item("Ring", "keep_for_target"),
                            item("Amulet", "keep_for_target")]) == \
        "Swap in Mace. Keep Ring and Amulet for later."
    line = watcher.item_line({"name": "Ring", "verdict": "keep_for_target",
                              "reason": "Crit Damage ring for the crit build."})
    assert line == "Ring: Keep for later. Crit Damage ring for the crit build."


def test_the_target_build_joins_the_prompt_only_when_set(builds_dir):
    builds_dir.mkdir(parents=True, exist_ok=True)
    (builds_dir / "crit.md").write_text("# Crit target\n- Ring: Edgemaster's Aspect\n")
    assert "# Target build" not in watcher.build_context(CFG, "system.md")
    assert "keep_for_target" not in watcher.item_question(CFG)
    cfg = {**CFG, "target_build": "crit"}
    context = watcher.build_context(cfg, "system.md")
    assert context.index("Active character and build") < context.index("# Target build")
    assert "Edgemaster's Aspect" in context
    assert "keep_for_target" in watcher.item_question(cfg)
    assert watcher.build_context({**CFG, "target_build": "missing"}, "system.md") == \
        watcher.build_context(CFG, "system.md")


def test_full_review_and_burst_say_what_was_left_out():
    cfg = {"review_max_screens": 40, "burst_max_images": 12}
    assert watcher.review_full(cfg) == (
        "Build review is full at 40 screens. This screen was not added.")
    assert watcher.review_full(cfg, 3) == (
        "Build review is full at 40 screens. 3 screens were not added.")
    assert watcher.burst_full(cfg, 1) == "Only the first 12 were checked; 1 more was not."
    assert watcher.burst_full(cfg, 4) == "Only the first 12 were checked; 4 more were not."


def test_build_context_names_the_player_only_if_set(monkeypatch):
    monkeypatch.setattr(watcher.build, "read", lambda cfg: "# Build")
    monkeypatch.setattr(watcher.build, "read_target", lambda cfg: None)
    assert "The player's name" not in watcher.build_context({}, "system.md")
    assert "The player's name is Sam." in watcher.build_context({"player_name": "Sam"},
                                                                 "system.md")


def test_waits_for_a_key_instead_of_exiting(tmp_path, monkeypatch):
    monkeypatch.setattr(watcher, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(watcher, "KEY_WAIT_SECONDS", 0)
    written = []
    monkeypatch.setattr(watcher.settings, "write_status", written.append)
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:  # the player saves a key in the panel
            (tmp_path / "key").write_text("sk-ant-test\n")

    monkeypatch.setattr(watcher.time, "sleep", sleep)
    assert watcher.wait_for_key({"model": "claude-sonnet-5-5"}) == "sk-ant-test"
    assert len(sleeps) == 2 and len(written) == 1  # said once, not on every check
    assert "No API key" in written[0]["last_error"]
