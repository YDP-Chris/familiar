"""Tests for the one place model calls are made (familiar/llm.py)."""

import importlib

import pytest
from conftest import FakeClient, make_message

import llm

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"],
          "additionalProperties": False}


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "shot.jpg"
    path.write_bytes(b"\xff\xd8fake")
    return path


def test_live_call_caches_the_prompt_and_turns_thinking_off(image):
    client = FakeClient(make_message({"a": "ok"}, model="claude-sonnet-5-5"))
    reply = llm.json_reply(client, kind="live", model="claude-sonnet-5-5", schema=SCHEMA,
                           system="prompt", content=[image, "What is this?"], fast=True)
    assert reply.data == {"a": "ok"} and reply.model == "claude-sonnet-5-5"
    call = client.messages.calls[0]
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert call["thinking"] == {"type": "between_tools"}
    blocks = call["messages"][0]["content"]
    assert blocks[0]["type"] == "image" and blocks[1] == {"type": "text", "text": "What is this?"}
    assert "betas" not in call


def test_reviews_stream_on_the_beta_endpoint_with_the_fallback():
    client = FakeClient(make_message({"a": "ok"}, model="claude-sonnet-5-5"))
    llm.json_reply(client, kind="review", model="claude-sonnet-5-5", schema=SCHEMA,
                   content=["x"], max_tokens=32000, fallback=True)
    call = client.beta.messages.calls[0]
    assert call["fallbacks"] == "default" and not client.messages.calls
    client = FakeClient(make_message({"a": "ok"}))
    llm.json_reply(client, kind="review", model="claude-haiku-5-5", schema=SCHEMA,
                   content=["x"], fallback=True)
    assert "betas" not in client.beta.messages.calls[0]   # Haiku has no fallback


def test_an_unfinished_reply_raises_with_its_name():
    client = FakeClient(make_message({"a": "x"}, stop_reason="max_tokens"))
    with pytest.raises(RuntimeError, match="gear update did not finish"):
        llm.json_reply(client, kind="gear_update", model="claude-haiku-5-5", schema=SCHEMA,
                       content=["x"], what="gear update")


def test_paths_follow_the_environment(monkeypatch, tmp_path):
    import paths

    monkeypatch.setenv("FAMILIAR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("FAMILIAR_CONFIG_DIR", raising=False)
    reloaded = importlib.reload(paths)
    try:
        assert reloaded.DATA == tmp_path / "data"
        assert reloaded.CONFIG.parts[-2:] == (".config", "familiar")
    finally:
        monkeypatch.delenv("FAMILIAR_DATA_DIR")
        importlib.reload(paths)
