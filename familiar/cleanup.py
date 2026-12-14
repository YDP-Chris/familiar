"""Delete game screenshots once the build file has been updated from them.

Rule: when the active build file changes (on the Deck, see build.py), every
screenshot of the game taken before that change has done its job, so it is deleted along
with Steam's thumbnail. Only the game's own Steam screenshot folder
(cleanup_app_ids) and Familiar's own captures folder are touched, only top-level
.jpg files in them, and never a screenshot still
waiting for a build review. To keep a screenshot, copy it anywhere else, such as
~/familiar/keep/.

    python familiar/cleanup.py            # delete
    python familiar/cleanup.py --dry-run  # only list what would go
"""

import json
import sys
import time
from datetime import datetime
from pathlib import Path

MIN_AGE_SECONDS = 600  # never delete a screenshot taken in the last 10 minutes


def taken_at(image: Path) -> float:
    """When Steam took the screenshot: from its name (YYYYMMDDHHMMSS_n.jpg), else mtime."""
    try:
        return datetime.strptime(image.name.split("_")[0], "%Y%m%d%H%M%S").timestamp()
    except ValueError:
        return image.stat().st_mtime


def game_screenshots(root: Path, app_ids: list[str], captures: Path | None = None) -> list[Path]:
    shots = list(captures.glob("*.jpg")) if captures else []
    for app_id in app_ids:
        shots += root.glob(f"*/760/remote/{app_id}/screenshots/*.jpg")
    return sorted(shots)


def pending_images(pending_file: Path) -> set[str]:
    try:
        return {row["image"] for row in json.loads(pending_file.read_text())["shots"]}
    except (OSError, ValueError, KeyError):
        return set()


def stale(root: Path, app_ids: list[str], updated_at: float, pending: set[str],
          now: float | None = None, captures: Path | None = None) -> list[Path]:
    """Screenshots taken before the build update, old enough and not waiting for a review."""
    now = time.time() if now is None else now
    return [
        p for p in game_screenshots(root, app_ids, captures)
        if taken_at(p) < updated_at
        and now - taken_at(p) >= MIN_AGE_SECONDS
        and str(p) not in pending
    ]


def delete(images: list[Path]) -> int:
    freed = 0
    for image in images:
        for path in (image, image.parent / "thumbnails" / image.name):
            try:
                freed += path.stat().st_size
                path.unlink()
            except FileNotFoundError:
                pass
    return freed


def run(cfg: dict, pending_file: Path, dry_run: bool = False) -> tuple[int, int]:
    """Apply the rule once. Returns (screenshots deleted, bytes freed)."""
    import build
    import capture

    updated_at = build.updated_at(cfg)
    if updated_at is None:
        return 0, 0

    images = stale(Path(cfg["screenshot_root"]), cfg["cleanup_app_ids"], updated_at,
                   pending_images(pending_file), captures=capture.CAPTURE_DIR)
    if dry_run:
        for p in images:
            print(p)
        return len(images), 0
    return len(images), delete(images)


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import watcher

    cfg = watcher.load_config()
    dry = "--dry-run" in sys.argv
    count, freed = run(cfg, watcher.PENDING_FILE, dry_run=dry)
    verb = "would delete" if dry else "deleted"
    print(f"{verb} {count} screenshots" + ("" if dry else f", freed {freed / 1e6:.1f} MB"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
