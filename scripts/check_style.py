"""Fail if docs, prompts, build files or Familiar's code contain em dashes,
en dashes or emojis. Chris writes neither, and prompts set the style of
what Familiar says.

Usage: python scripts/check_style.py   (from the repo root)
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

BANNED = {
    "—": "em dash",
    "–": "en dash",
}

# Emoji and pictograph blocks, plus the variation selector that turns
# plain symbols into emoji.
EMOJI_RANGES = [
    (0x1F000, 0x1FAFF),  # mahjong through symbols and pictographs extended-A
    (0x2600, 0x27BF),  # miscellaneous symbols and dingbats
    (0x2B00, 0x2BFF),  # arrows and stars often shown as emoji
    (0xFE0F, 0xFE0F),  # emoji variation selector
]


def files() -> list[Path]:
    found = set(REPO.glob("*.md"))
    for folder, pattern in [("prompts", "**/*"), ("builds", "**/*"), ("familiar", "*.py"),
                            ("docs", "**/*.md"), ("decky-plugin", "*.py"),
                            ("decky-plugin", "*.md"), ("decky-plugin", "src/**/*")]:
        found.update(p for p in (REPO / folder).glob(pattern) if p.is_file())
    return sorted(found)


def problem(ch: str) -> str | None:
    if ch in BANNED:
        return BANNED[ch]
    cp = ord(ch)
    if any(lo <= cp <= hi for lo, hi in EMOJI_RANGES):
        return f"emoji U+{cp:04X}"
    return None


def main() -> int:
    bad = 0
    for path in files():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for col, ch in enumerate(line, 1):
                what = problem(ch)
                if what:
                    bad += 1
                    print(f"{path.relative_to(REPO)}:{n}:{col}: {what}")
    if bad:
        print(f"{bad} style problem(s). No em dashes, en dashes or emojis.")
        return 1
    print(f"Style OK ({len(files())} files).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
