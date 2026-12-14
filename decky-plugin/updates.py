"""Is there a newer Familiar? Checks the public repo's GitHub releases.

Familiar is not in Decky's store (the store does not list LLM plugins), so the store
cannot tell players about updates. The plugin asks GitHub itself, at most once a day:
one request for the release list and one for the new release's SHA256SUMS. Nothing
about the player is sent. The panel then offers Update, which hands the zip's URL and
SHA-256 to Decky's own installer: Decky asks the player to confirm, downloads the zip,
checks the hash and replaces the plugin. Settings and data live outside the plugin
folder, so they stay.

A beta install is offered the newest release, beta or not. A stable install is offered
only stable releases.
"""

import json
import re
import urllib.error
import urllib.request

REPO = "YDP-Chris/familiar"
RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=20"
ZIP = "familiar.zip"
SUMS = "SHA256SUMS"
TIMEOUT = 10
CHECK_EVERY = 24 * 3600
RETRY_AFTER_ERROR = 3600
VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def parse_version(text: str) -> tuple | None:
    """A sortable key for a semantic version, or None. A release sorts after its own
    prereleases, and prerelease parts compare as numbers where they are numbers, so
    0.2.0-beta.10 is newer than 0.2.0-beta.9 and 0.2.0 is newer than both."""
    m = VERSION.match(text.strip())
    if not m:
        return None
    core = tuple(int(n) for n in m.group(1, 2, 3))
    pre = m.group(4)
    if pre is None:
        return core + (1, ())
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return core + (0, parts)


def is_prerelease(text: str) -> bool:
    key = parse_version(text)
    return bool(key) and key[3] == 0


def newest(releases: list, current: str) -> dict | None:
    """The newest release newer than current that has a familiar.zip and SHA256SUMS,
    as {'version', 'zip', 'sums', 'notes'}, or None."""
    mine = parse_version(current)
    if mine is None:
        return None
    allow_beta = is_prerelease(current)
    best = None
    for r in releases:
        if not isinstance(r, dict) or r.get("draft"):
            continue
        tag = str(r.get("tag_name", ""))
        key = parse_version(tag)
        if key is None or key <= mine or (is_prerelease(tag) and not allow_beta):
            continue
        assets = {a.get("name"): a.get("browser_download_url") for a in r.get("assets", [])
                  if isinstance(a, dict)}
        if not (assets.get(ZIP) and assets.get(SUMS)):
            continue
        if best is None or key > best[0]:
            best = (key, {"version": tag.removeprefix("v"), "zip": assets[ZIP],
                          "sums": assets[SUMS], "notes": r.get("html_url", "")})
    return best[1] if best else None


def zip_hash(sums: str) -> str | None:
    """familiar.zip's SHA-256 from a SHA256SUMS file (sha256sum's format)."""
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == ZIP and SHA256.match(parts[0].lower()):
            return parts[0].lower()
    return None


def fetch(url: str, context) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Familiar",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=context) as resp:
        return resp.read(2_000_000)


def check(current: str, context, get=fetch) -> dict:
    """{'current', 'available', 'version', 'url', 'sha256', 'notes'} or with 'error'."""
    result = {"current": current, "available": False}
    try:
        found = newest(json.loads(get(RELEASES, context)), current)
        if not found:
            return result
        digest = zip_hash(get(found["sums"], context).decode("utf-8", "replace"))
        if not digest:
            return {**result, "error": f"{found['version']} has no checksum for {ZIP}."}
        return {**result, "available": True, "version": found["version"],
                "url": found["zip"], "sha256": digest, "notes": found["notes"]}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {**result, "error": f"Could not reach GitHub: {e}"}
