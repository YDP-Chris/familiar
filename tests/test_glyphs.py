import json

import pytest
from conftest import FakeClient, make_message

import glyphs
import watcher


def glyph(name, level, seen=0.0, **extra):
    g = {"name": name, "rarity": "Rare", "level": level, "radius": 3,
         "bonus": "Grants +25.0% bonus to all Magic nodes within range.",
         "additional": "", "requirement": "0 / +40 Strength",
         "legendary": "Increase damage by 5.5%[x]. Needs the Legendary Upgrade (level 50).",
         "seen": seen}
    g.update(extra)
    return g


@pytest.fixture
def catalog_file(tmp_path, monkeypatch):
    path = tmp_path / "glyphs.json"
    monkeypatch.setattr(glyphs, "CATALOG_FILE", path)
    return path


def test_merge_keeps_one_entry_per_glyph_and_the_newest_read():
    catalog = [glyph("Seething", 54, seen=1.0), glyph("Cleaver", 1, seen=1.0)]
    read = [glyph("Cleaver", 1, seen=5.0), glyph("seething", 55, seen=6.0),
            glyph("Exploit", 86, seen=4.0, rarity="Legendary"), glyph("Cleaver", 1, seen=7.0)]
    merged = glyphs.merge(catalog, read)
    assert [(g["name"], g["level"]) for g in merged] == [
        ("Exploit", 86), ("seething", 55), ("Cleaver", 1)]
    assert merged[2]["seen"] == 7.0


def test_section_lists_each_glyph_on_one_line():
    text = glyphs.section([glyph("Exploit", 86, rarity="Legendary", radius=5,
                                 requirement="34 / +25 Dexterity",
                                 legendary="Increase damage to Vulnerable targets by 9.0%[x]. "
                                           "Active.")], "Dec 13, 2026")
    lines = text.split("\n")
    assert lines[0] == "## Glyphs owned (1, from glyph tooltips, updated Dec 13, 2026)"
    assert lines[2].startswith("- Exploit (Legendary, level 86, radius 5): Grants +25.0%")
    assert "Needs 34 / +25 Dexterity in range" in lines[2]
    assert lines[2].endswith(
        "Legendary bonus: Increase damage to Vulnerable targets by 9.0%[x]. Active.")


def test_with_section_replaces_or_appends():
    base = "# Build\n\n## Paragon\n- a\n\n## Current gear\n- Helm: x\n"
    added = glyphs.with_section(base, "## Glyphs owned (1)\n- One")
    assert added == base + "\n## Glyphs owned (1)\n- One\n"
    middle = "# Build\n\n## Glyphs owned (1)\n- One\n\n## Current gear\n- Helm: x\n"
    replaced = glyphs.with_section(middle, "## Glyphs owned (2)\n- One\n- Two")
    assert replaced == ("# Build\n\n## Glyphs owned (2)\n- One\n- Two\n\n"
                        "## Current gear\n- Helm: x\n")
    assert glyphs.with_section(replaced, "## Glyphs owned (2)\n- One\n- Two") == replaced


def test_read_glyph_returns_none_without_a_tooltip(image, usage_file):
    reply = {f: "" for f in glyphs.FIELDS} | {"glyph": False, "level": 0, "radius": 0}
    client = FakeClient(make_message(reply, model="claude-sonnet-5-5"))
    cfg = {"glyph_model": "claude-sonnet-5-5"}
    assert glyphs.read_glyph(client, cfg, image) is None
    call = client.messages.calls[0]
    assert call["output_config"]["format"]["schema"] is glyphs.GLYPH_SCHEMA
    assert '"kind": "glyph"' in usage_file.read_text()


def test_update_writes_catalog_and_build_file(tmp_path, image, catalog_file, builds_dir):
    builds_dir.mkdir(parents=True)
    live = builds_dir / "barb.md"
    live.write_text("# Barb\n\n## Current gear\n- Helm: x\n")
    catalog_file.write_text(json.dumps([glyph("Marshal", 1)]))
    reply = glyph("Ire", 3, rarity="Rare") | {"glyph": True}
    del reply["seen"]
    client = FakeClient(make_message(reply, model="claude-sonnet-5-5"))
    watch = glyphs.GlyphWatch(client, {"active_build": "barb",
                                       "glyph_model": "claude-sonnet-5-5"})
    watch.update([image, image])  # the same glyph snapped twice
    saved = json.loads(catalog_file.read_text())
    assert [g["name"] for g in saved] == ["Ire", "Marshal"]
    text = live.read_text()
    assert text.count("- Ire (Rare, level 3, radius 3)") == 1
    assert "## Glyphs owned (2," in text and "## Current gear" in text
    assert len(list((builds_dir / "history").glob("barb-*.md"))) == 1


def test_glyph_screens_are_their_own_kind():
    assert "glyph_tooltip" in watcher.SCREEN_TYPES
    assert "glyph_tooltip" not in watcher.BUILD_SCREENS  # the catalog takes them, not reviews
    assert watcher.glyph_line(1) == "Adding 1 glyph to your glyph list."
    assert watcher.glyph_line(23) == "Adding 23 glyphs to your glyph list."
