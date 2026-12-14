"""Self-capture: Familiar takes the screenshot itself when it sees a grip go down.

In Game Mode, gamescope is the compositor and `gamescopectl screenshot` saves the
screen as a PNG. Familiar converts it to a JPEG (about 200 KB instead of 2.5 MB)
in ~/familiar/captures/, named like Steam's screenshots (YYYYMMDDHHMMSS_N.jpg),
and the watcher picks it up from there. No Steam Input binding is needed.

In Desktop Mode there is no gamescope, so capture() returns None and Steam's own
screenshots (grips bound to Screenshot in Steam Input) keep working.
"""

import os
import subprocess
import threading
import time
from pathlib import Path

import paths

CAPTURE_DIR = paths.DATA / "captures"
_lock = threading.Lock()


def gamescope_env() -> dict | None:
    """Environment for gamescopectl, or None when gamescope is not running (Desktop Mode)."""
    runtime = Path(f"/run/user/{os.getuid()}")
    sockets = [p for p in runtime.glob("gamescope-*")
               if p.is_socket() and not p.name.endswith(("-ei", ".lock"))]
    if not sockets:
        return None
    return dict(os.environ, XDG_RUNTIME_DIR=str(runtime),
                GAMESCOPE_WAYLAND_DISPLAY=sorted(sockets)[0].name)


def capture_name(when: float, folder: Path) -> Path:
    """A Steam-style name for a capture taken at `when`, not already used in `folder`."""
    stamp = time.strftime("%Y%m%d%H%M%S", time.localtime(when))
    n = 1
    while (folder / f"{stamp}_{n}.jpg").exists():
        n += 1
    return folder / f"{stamp}_{n}.jpg"


def to_jpeg(png: Path, jpg: Path, quality: int = 85) -> None:
    """Convert, writing to a temporary name first so the watcher never reads half a file."""
    from PIL import Image

    part = jpg.with_suffix(".part")
    with Image.open(png) as img:
        img.convert("RGB").save(part, "JPEG", quality=quality)
    part.rename(jpg)


def capture(folder: Path = CAPTURE_DIR, timeout: float = 5) -> Path | None:
    """Save the screen as a JPEG in folder. None in Desktop Mode or if gamescope fails."""
    env = gamescope_env()
    if env is None:
        return None
    with _lock:  # one capture at a time
        when = time.time()
        folder.mkdir(parents=True, exist_ok=True)
        png = folder / f".capture-{os.getpid()}.png"
        png.unlink(missing_ok=True)
        subprocess.run(["gamescopectl", "screenshot", str(png)], env=env,
                       capture_output=True, timeout=timeout, check=False)
        # gamescope writes the file shortly after the command returns.
        deadline = time.time() + timeout
        last = -1
        while time.time() < deadline:
            size = png.stat().st_size if png.exists() else 0
            if size and size == last:
                break
            last = size
            time.sleep(0.1)
        else:
            png.unlink(missing_ok=True)
            return None
        jpg = capture_name(when, folder)
        try:
            to_jpeg(png, jpg)
        finally:
            png.unlink(missing_ok=True)
        return jpg
