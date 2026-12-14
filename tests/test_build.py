"""Tests for the build file on the Deck and gear swap updates (familiar/build.py)."""

import os

from conftest import FakeClient, make_message

import build

CFG = {"active_build": "whirlwind-barbarian", "review_model": "claude-sonnet-5-5",
       "review_max_tokens": 2000, "build_updates": True}

GEAR = """# Build

## Current gear (Dec 11)
- Helm: Tuskhelm. +115 Strength.
- Main hand: Thousand-Eye Reaver (Unique axe). x8% All Damage.

## Charms
- Seal.
"""


def seed(tmp_path, text=GEAR):
    repo = tmp_path / "repo-builds"
    repo.mkdir()
    (repo / "whirlwind-barbarian.md").write_text(text)
    return repo


def test_path_copies_the_repo_file_once(tmp_path, builds_dir):
    repo = seed(tmp_path)
    live = build.path(CFG, repo_builds=repo)
    assert live == builds_dir / "whirlwind-barbarian.md" and live.read_text() == GEAR
    live.write_text("changed on the Deck")
    assert build.path(CFG, repo_builds=repo).read_text() == "changed on the Deck"


def test_names_item_ignores_case_and_punctuation():
    assert build.names_item(GEAR, "THOUSAND-EYE REAVER")
    assert not build.names_item(GEAR, "Impact Hammer of Limitless Rage")
    assert not build.names_item(GEAR, "  ")
    swapped = GEAR.replace("Thousand-Eye Reaver (Unique axe). x8% All Damage.",
                           "Impact Hammer. Replaced the Thousand-Eye Reaver.")
    assert build.names_item(swapped, "Impact Hammer")
    assert not build.names_item(swapped, "Thousand-Eye Reaver")  # swapping back is a swap
    assert not build.names_item(GEAR + "\n## Loot\n- Keep a Shako.\n", "Shako")


def test_apply_replaces_exactly_one_line():
    change = {"action": "replace", "slot": "Main hand",
              "old_line": "- Main hand: Thousand-Eye Reaver (Unique axe). x8% All Damage.",
              "new_line": "- Main hand: Impact Hammer. x25% Damage Over Time."}
    out = build.apply(GEAR, change)
    assert "Impact Hammer" in out and "Thousand-Eye" not in out and "Tuskhelm" in out
    assert build.apply(GEAR, {**change, "old_line": "- Main hand: something else"}) is None
    assert build.apply(GEAR, {**change, "new_line": "no dash"}) is None
    assert build.apply(GEAR, {**change, "new_line": "- two\n- lines"}) is None
    assert build.apply(GEAR, {**change, "action": "no_change"}) is None


def test_apply_adds_a_new_slot_at_the_end_of_the_gear_section():
    out = build.apply(GEAR, {"action": "add", "slot": "Boots", "old_line": "",
                             "new_line": "- Boots: Sickfoot's."})
    lines = out.split("\n")
    assert lines.index("- Boots: Sickfoot's.") == lines.index("- Main hand: Thousand-Eye "
                                                              "Reaver (Unique axe). x8% All "
                                                              "Damage.") + 1
    assert out.index("Boots") < out.index("## Charms")


def test_write_keeps_the_old_file(tmp_path):
    live = tmp_path / "b.md"
    live.write_text("old")
    backup = build.write(live, "new")
    assert live.read_text() == "new" and backup.read_text() == "old"
    assert backup.parent == tmp_path / "history"


def test_swap_watch_updates_the_build_file_once(tmp_path, image, monkeypatch):
    monkeypatch.setattr(build, "REPO_BUILDS", seed(tmp_path))
    reply = {"action": "replace", "slot": "Main hand",
             "old_line": "- Main hand: Thousand-Eye Reaver (Unique axe). x8% All Damage.",
             "new_line": "- Main hand: Impact Hammer of Limitless Rage. x25% Damage Over "
                         "Time. Replaced Thousand-Eye Reaver."}
    client = FakeClient(make_message(reply, model="claude-sonnet-5-5"))
    watch = build.SwapWatch(client, CFG)
    monkeypatch.setattr(build.threading, "Thread",
                        lambda target, args, daemon: type("T", (), {"start": lambda s:
                                                                     target(*args)})())
    assert watch.seen(image, "Tuskhelm") is False                 # already in the file
    assert watch.seen(image, "Impact Hammer of Limitless Rage") is True
    assert "Impact Hammer" in build.read(CFG)
    assert watch.seen(image, "Impact Hammer of Limitless Rage") is False  # checked already
    assert len(client.messages.calls) == 1
    assert len(os.listdir(build.path(CFG).parent / "history")) == 1


def test_swap_watch_can_be_turned_off(image):
    watch = build.SwapWatch(FakeClient(make_message({})), {**CFG, "build_updates": False})
    assert watch.seen(image, "Anything") is False


def test_files_lists_the_target_build_only_when_set(builds_dir):
    builds_dir.mkdir(parents=True, exist_ok=True)
    for name in ("barb", "barb-crit"):
        (builds_dir / f"{name}.md").write_text("# x\n")
    assert [p.name for p in build.files({"active_build": "barb"})] == ["barb.md"]
    cfg = {"active_build": "barb", "target_build": "barb-crit"}
    assert [p.name for p in build.files(cfg)] == ["barb.md", "barb-crit.md"]


BUILD = """# Crit build

## Paragon
Boards in order (d4guides): Starter, Warbringer.
- Twister, level 1, radius 3, on Carnage: 40/40 Strength in range.
- Wrath, level 1, radius 3: 25/25 Dexterity in range.

## Current stats (Dec 11, 2026)
- Crit: Chance 23.4%, Damage 128.7%.

## Current gear
- Helm: Tuskhelm.

## Glyphs owned (23)
- Twister (Rare, level 1, radius 3).
"""


def edit(section, action, old, new):
    return {"section": section, "action": action, "old_line": old, "new_line": new}


def test_review_changes_replace_lines_and_rewrite_stats():
    update = {
        "same_loadout": True,
        "stats_section": "## Current stats (Dec 13, 2026)\n- Crit: Chance 18.5%, Damage 66.1%.",
        "edits": [
            edit("## Paragon", "replace",
                 "- Twister, level 1, radius 3, on Carnage: 40/40 Strength in range.",
                 "- Twister, level 15, radius 4, on Carnage: 55/40 Strength in range."),
            edit("## Paragon", "add", "", "- Marshal, level 1, radius 3 (Dec 13, 2026)."),
        ],
    }
    text, done, skipped = build.review_changes(BUILD, update)
    assert skipped == 0 and done == ["current stats", "paragon", "paragon"]
    assert "level 15, radius 4" in text and "level 1, radius 3, on Carnage" not in text
    assert "Chance 18.5%" in text and "23.4%" not in text
    lines = text.split("\n")
    assert lines.index("- Marshal, level 1, radius 3 (Dec 13, 2026).") < lines.index(
        "## Current stats (Dec 13, 2026)")
    assert "## Current gear\n- Helm: Tuskhelm." in text


def test_review_changes_skip_unsafe_edits():
    update = {
        "same_loadout": True,
        "stats_section": "Crit 18.5%",  # no heading: skipped
        "edits": [
            edit("## Current gear", "replace", "- Helm: Tuskhelm.", "- Helm: Other."),
            edit("## Glyphs owned (23)", "add", "", "- New glyph."),
            edit("## Paragon", "replace", "- Not in the file.", "- Something."),
            edit("## Paragon", "replace", "- Wrath, level 1, radius 3: 25/25 Dexterity in range.",
                 "two\nlines"),
            edit("## Skills", "add", "", "- No such section."),
            edit("## Paragon", "add", "", "Not a list line."),
        ],
    }
    text, done, skipped = build.review_changes(BUILD, update)
    assert text == BUILD and done == [] and skipped == 7


def test_review_changes_leave_another_loadout_alone():
    update = {"same_loadout": False, "stats_section": "", "edits": [
        edit("## Paragon", "add", "", "- Hemorrhage board.")]}
    text, done, skipped = build.review_changes(BUILD, update)
    assert text == BUILD and done == [] and skipped == 1


def test_update_from_review_writes_and_keeps_history(builds_dir):
    builds_dir.mkdir(parents=True, exist_ok=True)
    (builds_dir / "barb.md").write_text(BUILD)
    cfg = {"active_build": "barb"}
    update = {"same_loadout": True, "stats_section": "", "edits": [
        edit("## Paragon", "add", "", "- Marshal, level 1, radius 3.")]}
    line = build.update_from_review(cfg, update)
    assert line.startswith("build file updated from the review: paragon; old file in barb-")
    assert "- Marshal, level 1, radius 3." in (builds_dir / "barb.md").read_text()
    assert len(list((builds_dir / "history").glob("barb-*.md"))) == 1
    assert build.update_from_review(cfg, {"same_loadout": True, "stats_section": "",
                                          "edits": []}) is None
    assert build.update_from_review({**cfg, "build_updates": False}, update) is None
    other = {"same_loadout": False, "stats_section": "", "edits": []}
    assert "another loadout" in build.update_from_review(cfg, other)


def test_a_new_active_build_starts_from_the_template(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "_template.md").write_text("# <Character name>: <Class> <Build name>\n\n## Paragon\n")
    live = build.path({"active_build": "new-necro"}, tmp_path / "live", repo)
    assert live.read_text().startswith("# <Character name>")
    assert not build.path({"active_build": "x"}, tmp_path / "live", repo,
                          name="typo").exists()


def test_review_fills_a_new_build_file():
    text = "# <Character name>: <Class> <Build name>\n\n## Goals\n- Now: Pit 50.\n"
    update = {
        "same_loadout": True,
        "title": "# Vortigan: Barbarian, Whirlwind Dust Devil",
        "stats_section": "",
        "new_sections": [
            {"heading": "## Paragon", "lines": ["- Starter: Challenger, level 51."]},
            {"heading": "## Goals", "lines": ["- Duplicate."]},          # exists
            {"heading": "## Current gear", "lines": ["- Helm: X."]},      # locked
            {"heading": "Skills", "lines": ["- No ## heading."]},
        ],
        "edits": [],
    }
    new, done, skipped = build.review_changes(text, update)
    assert new.startswith("# Vortigan: Barbarian, Whirlwind Dust Devil\n")
    assert "## Paragon\n- Starter: Challenger, level 51." in new
    assert done == ["title", "paragon"] and skipped == 3
    again, _, skipped = build.review_changes(new, {**update, "new_sections": []})
    assert again == new and skipped == 1   # the title is no longer a placeholder


def test_gear_swap_starts_a_gear_section_if_missing():
    change = {"action": "add", "old_line": "", "new_line": "- Helm: Tuskhelm.", "slot": "Helm"}
    out = build.apply("# Build\n\n## Skills\n- Whirlwind.\n", change)
    assert out.endswith("## Current gear\n- Helm: Tuskhelm.\n")


def test_new_sections_fill_an_empty_heading():
    text = "# X: Barbarian\n\n## Paragon\n\n## Current stats\n- Crit 18.5%.\n"
    update = {"same_loadout": True, "title": "", "stats_section": "", "edits": [],
              "new_sections": [{"heading": "## Paragon", "lines": ["- Starter board."]},
                               {"heading": "## Current stats", "lines": ["- Crit 20%."]}]}
    new, done, skipped = build.review_changes(text, update)
    assert "## Paragon\n- Starter board.\n\n## Current stats\n- Crit 18.5%." in new
    assert done == ["paragon"] and skipped == 1


def test_recently_seen_keeps_a_week_newest_first(tmp_path):
    path = tmp_path / "seen.json"
    build.note_seen("Worldknot Ring", path, now=1000.0)
    build.note_seen("Sapping Signet", path, now=2000.0)
    build.note_seen("Old Ring", path, now=2000.0 - 8 * 86400)
    assert build.recently_seen(path, now=2000.0) == ["Sapping Signet", "Worldknot Ring"]
    assert build.recently_seen(tmp_path / "missing.json") == []


def test_swap_watch_names_rings_still_worn_and_retries_when_unsure(tmp_path, image,
                                                                    monkeypatch):
    monkeypatch.setattr(build, "REPO_BUILDS", seed(tmp_path))
    client = FakeClient(make_message({"action": "no_change", "slot": "Ring",
                                      "old_line": "", "new_line": ""}))
    watch = build.SwapWatch(client, CFG)
    monkeypatch.setattr(build.threading, "Thread",
                        lambda target, args, daemon: type("T", (), {"start": lambda s:
                                                                     target(*args)})())
    watch.seen(image, "Tuskhelm")                       # worn and named: noted as seen
    assert watch.seen(image, "Worldknot Ring") is True
    ask = client.messages.calls[0]["messages"][0]["content"][1]["text"]
    assert "still worn: Tuskhelm." in ask and "Worldknot" in ask.split("still worn")[0]
    assert watch.seen(image, "Worldknot Ring") is True  # no change last time: asks again
