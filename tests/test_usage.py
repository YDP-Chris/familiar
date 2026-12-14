import json
from types import SimpleNamespace

import pytest
from conftest import make_message, make_usage

import usage


def test_cost_known_model():
    u = make_usage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert usage.cost("claude-sonnet-5-5", u) == pytest.approx(2.00 + 10.00)


def test_cost_unknown_model_is_none():
    assert usage.cost("claude-made-up-9", make_usage()) is None


def test_cost_counts_cache_reads_and_writes():
    u = make_usage(input_tokens=0, output_tokens=0, cache_read=1_000_000,
                   cache_5m=1_000_000, cache_1h=1_000_000)
    expected = 0.10 + 2.00 * usage.CACHE_WRITE_5M + 2.00 * usage.CACHE_WRITE_1H
    assert usage.cost("claude-sonnet-5-5", u) == pytest.approx(expected)


def test_record_appends_lines(usage_file):
    msg = make_message({}, model="claude-haiku-5-5")
    first = usage.record("live", msg, 1.234, images=1)
    usage.record("review", make_message({}, model="claude-sonnet-5-5"), 12.0, images=4)
    rows = [json.loads(line) for line in usage_file.read_text().splitlines()]
    assert [r["kind"] for r in rows] == ["live", "review"]
    assert rows[0]["seconds"] == 1.23 and rows[1]["images"] == 4
    assert rows[0]["cost_usd"] == pytest.approx(first)


def test_summary(usage_file):
    assert "No usage recorded yet" in usage.summary(usage_file)
    usage.record("live", make_message({}, model="claude-haiku-5-5"), 1.0, images=1)
    usage.record("live", make_message({}, model="claude-made-up-9"), 1.0, images=1)
    out = usage.summary(usage_file)
    assert "All time live: 2 calls" in out
    assert "1 calls used a model not in PRICES" in out


def test_money():
    assert usage.money(None) == "?"
    assert usage.money(0.03049) == "$0.0305"


def test_record_logs_thinking_tokens_when_reported(usage_file):
    u = make_usage(output_tokens=5000)
    u.output_tokens_details = SimpleNamespace(thinking_tokens=4200)
    usage.record("recap", make_message("{}", model="claude-sonnet-5-5", usage_obj=u), 1.0, images=0)
    usage.record("live", make_message("{}"), 1.0, images=1)
    rows = [json.loads(line) for line in usage_file.read_text().splitlines()]
    assert [r["thinking_tokens"] for r in rows] == [4200, 0]
