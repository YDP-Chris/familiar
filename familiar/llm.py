"""Every model call Familiar makes goes through json_reply here.

A call is: a system prompt, a list of images and text, and a JSON schema the reply
must match. Back comes the parsed JSON, the model that answered and the cost. The
rest of Familiar never builds an API request itself.

Claude (the Anthropic API) is the only provider today, and the details that make
it fast and cheap stay in here: the cached system prompt, thinking turned off for
live answers, streaming for large replies, and the refusal fallback for reviews.
To add another provider, give it a client class with its own make_client branch
and a json_reply branch that returns the same Reply; callers do not change.
"""

import base64
import json
import time
from dataclasses import dataclass
from pathlib import Path

import anthropic

import usage

# Models that accept the server-side refusal fallback ("default" routing).
FALLBACK_MODELS = {
    "claude-sonnet-5-5",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-fable-5-2",
    "claude-fable-5-1",
}
# Above this, a reply must stream: max_tokens also covers hidden thinking, and a
# large non-streaming call runs past the SDK's HTTP timeout.
STREAM_ABOVE = 16000


@dataclass
class Reply:
    data: dict
    model: str
    cost: float | None


def make_client(key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=key)


def check_key(client) -> bool | None:
    """True if the key works, False if it is refused, None if it could not be checked.
    Listing models is free."""
    try:
        client.models.list(limit=1)
        return True
    except anthropic.AuthenticationError:
        return False
    except Exception:
        return None


def image_block(path: Path) -> dict:
    media = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    data = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}


def live_thinking(model: str) -> dict | None:
    """Thinking setting for live calls: off where the model allows it.

    With thinking on, a small max_tokens can be used up before any text comes back.
    Haiku 5.5 turns it off with "disabled", Sonnet 5.5 with "between_tools". Opus 5.5
    cannot turn it off, so it runs at low effort instead (thinking is omitted).
    """
    if model.startswith("claude-haiku"):
        return {"type": "disabled"}
    if model == "claude-sonnet-5-5":
        return {"type": "between_tools"}
    return None


def cached_system(text: str) -> list[dict]:
    """The prompt and build file are the same on every call, so cache them."""
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


def json_reply(client, *, kind: str, model: str, schema: dict, content: list,
               system: str | None = None, cache: bool = True, effort: str = "low",
               max_tokens: int = 1000, fast: bool = False, fallback: bool = False,
               what: str | None = None) -> Reply:
    """One call. content is a list of image paths and text strings, in order.
    kind names the call in the cost log; what names it in errors. fast turns
    thinking off where the model allows it (live answers). fallback lets a refused
    review retry on another model. Raises RuntimeError if the reply did not finish."""
    blocks = [image_block(c) if isinstance(c, Path) else {"type": "text", "text": c}
              for c in content]
    kwargs = {
        "model": model,
        "max_tokens": max_tokens,
        "output_config": {"effort": effort,
                          "format": {"type": "json_schema", "schema": schema}},
        "messages": [{"role": "user", "content": blocks}],
    }
    if system is not None:
        kwargs["system"] = cached_system(system) if cache else system
    if fast and (thinking := live_thinking(model)):
        kwargs["thinking"] = thinking
    messages = client.messages
    if fallback:  # the beta endpoint carries the fallback option
        messages = client.beta.messages
        if model in FALLBACK_MODELS:
            kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")

    images = sum(isinstance(c, Path) for c in content)
    started = time.monotonic()  # time.time() counted a sleep: one recap logged 11 h
    if fallback or max_tokens > STREAM_ABOVE:
        with messages.stream(**kwargs) as stream:
            msg = stream.get_final_message()
    else:
        msg = messages.create(**kwargs)
    dollars = usage.record(kind, msg, time.monotonic() - started, images=images)
    if msg.stop_reason != "end_turn":
        raise RuntimeError(f"{what or kind} did not finish (stop_reason={msg.stop_reason})")
    text = next(b.text for b in msg.content if b.type == "text")
    return Reply(json.loads(text), msg.model, dollars)
