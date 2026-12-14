"""Shared test helpers. Puts familiar/ on sys.path, the way the service runs it."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "familiar"))

import usage  # noqa: E402


def make_usage(input_tokens=1000, output_tokens=100, cache_read=0, cache_5m=0, cache_1h=0):
    return SimpleNamespace(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_input_tokens=cache_read,
        cache_creation_input_tokens=cache_5m + cache_1h,
        cache_creation=SimpleNamespace(
            ephemeral_5m_input_tokens=cache_5m,
            ephemeral_1h_input_tokens=cache_1h,
        ),
    )


def make_message(payload, model="claude-haiku-5-5", stop_reason="end_turn", usage_obj=None):
    """A fake API response: one text block holding the JSON payload."""
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(
        model=model,
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        usage=usage_obj or make_usage(),
    )


class FakeMessages:
    """Records the kwargs of each create() call and returns a canned message."""

    def __init__(self, message):
        self.message = message
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.message

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        return FakeStream(self.message)


class FakeStream:
    """Stands in for the SDK's MessageStreamManager: a context manager whose
    get_final_message() returns the canned message."""

    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


class FakeClient:
    def __init__(self, message):
        self.messages = FakeMessages(message)
        self.beta = SimpleNamespace(messages=FakeMessages(message))


@pytest.fixture(autouse=True)
def builds_dir(tmp_path, monkeypatch):
    """Never read or write the real ~/.config/familiar/builds/."""
    import build

    path = tmp_path / "config-builds"
    monkeypatch.setattr(build, "BUILDS_DIR", path)
    return path


@pytest.fixture(autouse=True)
def usage_file(tmp_path, monkeypatch):
    """Never write to the real ~/familiar/usage.jsonl."""
    path = tmp_path / "usage.jsonl"
    monkeypatch.setattr(usage, "USAGE_FILE", path)
    return path


@pytest.fixture
def image(tmp_path):
    p = tmp_path / "shot.jpg"
    p.write_bytes(b"\xff\xd8\xff fake jpeg")
    return p


@pytest.fixture(autouse=True)
def gear_seen_file(tmp_path, monkeypatch):
    """Never write the real ~/.config/familiar/gear_seen.json."""
    import build

    monkeypatch.setattr(build, "SEEN_FILE", tmp_path / "gear_seen.json")
    return tmp_path / "gear_seen.json"
