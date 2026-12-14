"""Cost tracking: one JSON line per API call in ~/familiar/usage.jsonl.

Each line has the time, kind of call (live or review), model, token counts
from the API response, and the cost in US dollars worked out from PRICES.
Run `python familiar/usage.py` for a summary by day.

The cost is an estimate from list prices. The Anthropic Console billing page
is the real bill; compare against it now and then, and update PRICES when
prices change.
"""

import json
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

import paths

USAGE_FILE = paths.DATA / "usage.jsonl"

# US dollars per million tokens: (input, output, cache read).
# Anthropic list prices as of Nov 2026. Haiku 5.5 is for prompts up to 100K
# tokens; Familiar's prompts are far below that.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 0.50),
    "claude-opus-4-8": (5.00, 25.00, 0.50),
}
CACHE_WRITE_5M = 1.25  # times the input price
CACHE_WRITE_1H = 2.0

_lock = threading.Lock()


def cost(model: str, u) -> float | None:
    """Dollar cost of one response's usage, or None for a model not in PRICES."""
    if model not in PRICES:
        return None
    inp, out, read = PRICES[model]
    write_5m = write_1h = 0
    cc = getattr(u, "cache_creation", None)
    if cc is not None:
        write_5m = cc.ephemeral_5m_input_tokens or 0
        write_1h = cc.ephemeral_1h_input_tokens or 0
    else:
        write_5m = u.cache_creation_input_tokens or 0
    total = (
        u.input_tokens * inp
        + u.output_tokens * out
        + (u.cache_read_input_tokens or 0) * read
        + write_5m * inp * CACHE_WRITE_5M
        + write_1h * inp * CACHE_WRITE_1H
    )
    return total / 1_000_000


def thinking_tokens(u) -> int:
    """Hidden thinking inside output_tokens, when the API reports it (else 0)."""
    details = getattr(u, "output_tokens_details", None)
    return getattr(details, "thinking_tokens", None) or 0


def record(kind: str, msg, seconds: float, images: int) -> float | None:
    """Append one line for this response and return its cost."""
    u = msg.usage
    dollars = cost(msg.model, u)
    row = {
        "ts": time.time(),
        "kind": kind,
        "model": msg.model,
        "images": images,
        "seconds": round(seconds, 2),
        "input_tokens": u.input_tokens,
        "output_tokens": u.output_tokens,
        "thinking_tokens": thinking_tokens(u),
        "cache_read_tokens": u.cache_read_input_tokens or 0,
        "cache_write_tokens": u.cache_creation_input_tokens or 0,
        "stop_reason": msg.stop_reason,
        "cost_usd": round(dollars, 6) if dollars is not None else None,
    }
    with _lock:
        USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(USAGE_FILE, "a") as f:
            f.write(json.dumps(row) + "\n")
    return dollars


def month_total(path: Path = USAGE_FILE, now: float | None = None) -> float:
    """Dollars spent so far this calendar month (local time), all kinds of call."""
    month = time.strftime("%Y-%m", time.localtime(now))
    total = 0.0
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return 0.0
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if time.strftime("%Y-%m", time.localtime(row.get("ts", 0))) == month:
            total += row.get("cost_usd") or 0.0
    return total


def money(d: float | None) -> str:
    return "?" if d is None else f"${d:.4f}"


def summary(path: Path = USAGE_FILE) -> str:
    if not path.exists():
        return f"No usage recorded yet ({path})."
    by_day = defaultdict(lambda: defaultdict(lambda: [0, 0.0, 0, 0]))
    totals = defaultdict(lambda: [0, 0.0])
    unpriced = 0
    for line in path.read_text().splitlines():
        r = json.loads(line)
        day = time.strftime("%Y-%m-%d", time.localtime(r["ts"]))
        c = r["cost_usd"]
        if c is None:
            unpriced += 1
            c = 0.0
        d = by_day[day][r["kind"]]
        d[0] += 1
        d[1] += c
        d[2] += r["input_tokens"]
        d[3] += r["output_tokens"]
        totals[r["kind"]][0] += 1
        totals[r["kind"]][1] += c

    out = [
        f"{'day':<12}{'kind':<8}{'calls':>6}{'in tok':>10}{'out tok':>9}"
        f"{'cost':>11}{'per call':>11}"
    ]
    for day in sorted(by_day):
        for kind, (n, c, i, o) in sorted(by_day[day].items()):
            out.append(f"{day:<12}{kind:<8}{n:>6}{i:>10,}{o:>9,}{money(c):>11}{money(c / n):>11}")
    grand = sum(c for _, c in totals.values())
    out.append("")
    for kind, (n, c) in sorted(totals.items()):
        out.append(f"All time {kind}: {n} calls, {money(c)}, {money(c / n)} per call")
    out.append(f"All time total: {money(grand)}")
    if unpriced:
        out.append(f"{unpriced} calls used a model not in PRICES and are counted as $0.")
    return "\n".join(out)


if __name__ == "__main__":
    print(summary(Path(sys.argv[1]) if len(sys.argv) > 1 else USAGE_FILE))
