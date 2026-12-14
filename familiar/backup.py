"""Back up the build files, recaps and build reviews off the Deck after each recap.

~/familiar/data is a git clone of a private repo of the player's, with its own push
key. After a recap, Familiar copies the files in, commits what
changed and pushes. The build files are the active one and the target build, if one
is set. Git keeps every version of them. If the folder is not
set up, this does nothing.

    python familiar/backup.py   # back up now
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import paths

DATA_DIR = paths.DATA / "data"
GIT_ENV = {"GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=15",
           "GIT_TERMINAL_PROMPT": "0"}


def git(data: Path, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(data), *args], capture_output=True, text=True,
                          timeout=timeout, env={**os.environ, **GIT_ENV}, check=False)


def copy_in(build_files: list[Path], folders: dict[str, Path], data: Path) -> None:
    for build_file in build_files:
        if build_file.exists():
            (data / "builds").mkdir(parents=True, exist_ok=True)
            shutil.copy2(build_file, data / "builds" / build_file.name)
    for name, folder in folders.items():
        if not folder.is_dir():
            continue
        (data / name).mkdir(parents=True, exist_ok=True)
        for path in folder.glob("*.md"):
            target = data / name / path.name
            if not target.exists() or target.read_bytes() != path.read_bytes():
                shutil.copy2(path, target)


def run(build_files: Path | list[Path], folders: dict[str, Path], data: Path = DATA_DIR,
        push: bool = True) -> str | None:
    """Copy, commit and push. Returns a short summary, or None if nothing changed or
    the backup folder is not set up. Raises RuntimeError if the commit or push fails."""
    if not (data / ".git").is_dir():
        return None
    if isinstance(build_files, Path):
        build_files = [build_files]
    copy_in(build_files, folders, data)
    git(data, "add", "-A")
    changed = git(data, "diff", "--cached", "--name-only").stdout.split()
    if not changed:
        return None
    summary = f"{len(changed)} file{'s' if len(changed) != 1 else ''}"
    if any(p.startswith("builds/") for p in changed):
        summary += ", build file changed"
    done = git(data, "commit", "-q", "-m",
               f"After the session of {time.strftime('%Y-%m-%d %H:%M')}: {summary}")
    if done.returncode != 0:
        raise RuntimeError(f"commit failed: {done.stderr.strip()[:200]}")
    if push:
        pushed = git(data, "push", "-q", "origin", "HEAD")
        if pushed.returncode != 0:
            raise RuntimeError(f"push failed (kept locally): {pushed.stderr.strip()[:200]}")
    return summary


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build
    import settings
    import watcher

    cfg = watcher.load_config()
    settings.apply(cfg, dict(cfg))  # the build picked in the panel
    summary = run(build.files(cfg), {"recaps": watcher.RECAPS_DIR,
                                    "reviews": paths.DATA / "reviews"})
    print(f"backed up: {summary}" if summary else "nothing new to back up")
    return 0


if __name__ == "__main__":
    sys.exit(main())
