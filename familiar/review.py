"""Build review: several build screens sent together to a heavier model.

The watcher collects build screens (stats, equipment, paragon board, skill tree)
and hands them here once the player stops adding more. The reply has a short
toast line, a spoken line, and a full report saved under ~/familiar/reviews/.
"""

import time
from pathlib import Path

import llm
import paths
import usage

REVIEWS_DIR = paths.DATA / "reviews"

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "toast": {"type": "string"},
        "spoken": {"type": "string"},
        "report": {"type": "string"},
    },
    "required": ["toast", "spoken", "report"],
    "additionalProperties": False,
}


def label(screen: str) -> str:
    return screen.replace("_", " ")


def review(client, cfg: dict, context: str, shots: list[tuple[Path, str]],
           ask: str = "Review my build from these screens.", kind: str = "review",
           schema: dict = REVIEW_SCHEMA) -> dict:
    """A build review or recap: labeled screenshots and the ask, in one call. context
    is the system prompt with the build file (cached)."""
    content: list = []
    for i, (path, screen) in enumerate(shots, 1):
        taken = time.strftime("%H:%M:%S", time.localtime(path.stat().st_mtime))
        content += [f"Image {i}: {label(screen)}, taken {taken}", path]
    content.append(ask)
    reply = llm.json_reply(client, kind=kind, model=cfg["review_model"], schema=schema,
                           system=context, content=content, effort=cfg["review_effort"],
                           max_tokens=cfg["review_max_tokens"], fallback=True)
    return {**reply.data, "model": reply.model, "cost": reply.cost}


def save_report(result: dict, shots: list[tuple[Path, str]], cfg: dict) -> Path:
    REVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = REVIEWS_DIR / f"{stamp}.md"
    lines = [
        f"# Build review, {time.strftime('%Y-%m-%d %H:%M')}",
        "",
        f"Build file: {cfg['active_build']}",
        f"Model: {result.get('model', cfg['review_model'])}",
        f"Cost: {usage.money(result.get('cost'))}",
        "",
        "Screens:",
        *[f"{i}. {label(screen)}: {p}" for i, (p, screen) in enumerate(shots, 1)],
        "",
        result["report"].strip(),
        "",
    ]
    path.write_text("\n".join(lines))
    return path
