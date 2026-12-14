"""Where Familiar keeps its files.

Three folders, each overridable with an environment variable so a plugin install
can keep everything in Decky's own folders:

- DATA (FAMILIAR_DATA_DIR, default ~/familiar): captures, recaps, reviews, the
  session's fight screenshots, the cost log, Piper, the backup clone.
- CONFIG (FAMILIAR_CONFIG_DIR, default ~/.config/familiar): config.toml, the API
  key, panel settings, build files, the glyph catalog.
- CACHE (FAMILIAR_CACHE_DIR, default ~/.cache/familiar): the last answer, status,
  the session log, the watcher's lock and log.

Steam's own folders (screenshots) stay where Steam keeps them.
"""

import os
from pathlib import Path


def _dir(env: str, default: Path) -> Path:
    value = os.environ.get(env, "").strip()
    return Path(value).expanduser() if value else default


DATA = _dir("FAMILIAR_DATA_DIR", Path.home() / "familiar")
CONFIG = _dir("FAMILIAR_CONFIG_DIR", Path.home() / ".config" / "familiar")
CACHE = _dir("FAMILIAR_CACHE_DIR", Path.home() / ".cache" / "familiar")
