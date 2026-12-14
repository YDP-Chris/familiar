import pytest
from conftest import FakeClient, make_message

import review

REPLY = {"toast": "Raise Max Fury.", "spoken": "Raise Max Fury first.", "report": "## Summary\nOk."}


def cfg(model="claude-sonnet-5-5"):
    return {
        "review_model": model,
        "review_max_tokens": 8000,
        "review_effort": "medium",
        "active_build": "whirlwind-barbarian",
    }


def shots(tmp_path, n=2):
    out = []
    for i in range(n):
        p = tmp_path / f"s{i}.jpg"
        p.write_bytes(b"\xff\xd8 fake")
        out.append((p, "paragon_board" if i else "skill_tree"))
    return out


def test_fallback_only_for_supported_models(tmp_path):
    client = FakeClient(make_message(REPLY, model="claude-sonnet-5-5"))
    review.review(client, cfg("claude-sonnet-5-5"), "ctx", shots(tmp_path))
    call = client.beta.messages.calls[0]
    assert call["fallbacks"] == "default"
    assert call["betas"] == ["server-side-fallback-2026-07-01"]

    client = FakeClient(make_message(REPLY, model="claude-haiku-5-5"))
    review.review(client, cfg("claude-haiku-5-5"), "ctx", shots(tmp_path))
    call = client.beta.messages.calls[0]
    assert "fallbacks" not in call and "betas" not in call


def test_labels_each_image_and_returns_result(tmp_path, usage_file):
    client = FakeClient(make_message(REPLY, model="claude-sonnet-5-5"))
    result = review.review(client, cfg(), "ctx", shots(tmp_path, 3))
    content = client.beta.messages.calls[0]["messages"][0]["content"]
    labels = [b["text"] for b in content if b["type"] == "text"]
    assert labels[0].startswith("Image 1: skill tree, taken ")
    assert labels[1].startswith("Image 2: paragon board, taken ")
    assert labels[2].startswith("Image 3: paragon board, taken ")
    assert sum(b["type"] == "image" for b in content) == 3
    assert result["toast"] == REPLY["toast"] and result["model"] == "claude-sonnet-5-5"
    assert result["cost"] == pytest.approx((1000 * 2.00 + 100 * 10.00) / 1_000_000)
    assert '"images": 3' in usage_file.read_text()


def test_raises_when_not_finished(tmp_path):
    client = FakeClient(make_message("{", stop_reason="max_tokens"))
    with pytest.raises(RuntimeError, match="max_tokens"):
        review.review(client, cfg(), "ctx", shots(tmp_path))


def test_save_report_writes_file(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "REVIEWS_DIR", tmp_path / "reviews")
    result = dict(REPLY, model="claude-sonnet-5-5", cost=0.0305)
    path = review.save_report(result, shots(tmp_path), cfg())
    text = path.read_text()
    assert path.parent == tmp_path / "reviews" and path.suffix == ".md"
    assert "Build file: whirlwind-barbarian" in text
    assert "Cost: $0.0305" in text
    assert "1. skill tree: " in text and "## Summary" in text


def test_build_review_schema_adds_the_build_file_only_when_asked():
    assert "build_file" not in review.REVIEW_SCHEMA["properties"]
    import build
    assert "build_file" in build.BUILD_REVIEW_SCHEMA["required"]
    assert build.BUILD_REVIEW_SCHEMA["additionalProperties"] is False
