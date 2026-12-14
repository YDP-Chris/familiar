"""Share logs: a text file of Familiar's logs for a bug report, downloaded from the
Deck by a phone or laptop on the same Wi-Fi.

The panel's Share logs button builds the file once (a snapshot, never the API key,
screenshots, recaps or build files; the player's name and anything shaped like a key
are removed) and serves it for a few minutes at a URL with a random one-time token,
shown as a QR code, the same way the key page works (key_entry.py). That link opens a
small page with two buttons: Report a bug opens GitHub's bug form with the version and
the latest errors filled in (the player types what went wrong and submits it), and
Download the logs gets the whole file. Other paths get 404, and the page closes when
the time is up or the panel closes it.
"""

from __future__ import annotations

import hmac
import html
import json
import re
import secrets
import threading
import time
import urllib.parse
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from key_entry import REQUEST_TIMEOUT, lan_address

PAGE_SECONDS = 300
MAX_LINES = 400  # from the end of each log
KEY_SHAPE = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")
NAME_LINE = re.compile(r'^(\s*player_name\s*=\s*).*$', re.M)
ISSUE_URL = "https://github.com/YDP-Chris/familiar/issues/new"
ERROR_LINE = re.compile(r"error|fail|traceback|exception|refused|not ok|cap .*reached", re.I)
NO_ERROR = re.compile(r'"(last_)?error": (null|"")')  # the status file with no error
MAX_ERRORS = 15  # lines in the bug form; the URL must stay short
MAX_ERROR_CHARS = 200


@dataclass(frozen=True)
class Source:
    label: str
    path: Path | None
    lines: int = MAX_LINES  # 0: the whole file


def tail(path: Path, lines: int) -> str:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return "(missing)"
    if lines:
        text = "\n".join(text.splitlines()[-lines:])
    return text.rstrip() or "(empty)"


def scrub(text: str, player_name: str = "") -> str:
    """No key and no player name leaves the Deck."""
    text = KEY_SHAPE.sub("sk-ant-[removed]", text)
    text = NAME_LINE.sub(r'\1"[removed]"', text)
    if len(player_name.strip()) >= 2:
        text = re.sub(re.escape(player_name.strip()), "[player]", text, flags=re.I)
    return text


def usage_summary(path: Path | None, now: float, days: int = 7) -> str:
    """Calls and cost per kind over the last days, from the usage log."""
    if not path:
        return "(missing)"
    calls: dict[str, list[float]] = defaultdict(list)
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return "(missing)"
    for line in lines:
        try:
            row = json.loads(line)
            if now - float(row["ts"]) <= days * 86400:
                calls[str(row.get("kind", "?"))].append(float(row.get("cost_usd", 0)))
        except (ValueError, KeyError, TypeError):
            continue
    if not calls:
        return f"(no calls in the last {days} days)"
    return "\n".join(
        f"{kind}: {len(c)} calls, ${sum(c):.2f}, median ${sorted(c)[len(c) // 2]:.4f}"
        for kind, c in sorted(calls.items()))


def collect(header: dict[str, str], sources: list[Source], usage: Path | None,
            player_name: str = "", now: float | None = None) -> str:
    """The whole file, scrubbed."""
    now = time.time() if now is None else now
    parts = ["Familiar logs, " + time.strftime("%Y-%m-%d %H:%M %Z", time.localtime(now))]
    parts += [f"{k}: {v}" for k, v in header.items()]
    parts.append(f"\n===== Calls in the last 7 days =====\n{usage_summary(usage, now)}")
    for s in sources:
        body = tail(s.path, s.lines) if s.path else "(missing)"
        parts.append(f"\n===== {s.label} =====\n{body}")
    return scrub("\n".join(parts) + "\n", player_name)


def header_value(text: str, name: str) -> str:
    m = re.search(rf"^{re.escape(name)}: (.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def report_url(text: str, base: str = ISSUE_URL) -> str:
    """GitHub's bug form, filled in from the (already scrubbed) logs file: the version,
    the install and the newest error lines. The player adds what went wrong."""
    errors: list[str] = []
    for line in text.splitlines():
        line = line.strip()[:MAX_ERROR_CHARS]
        if (line and ERROR_LINE.search(line) and not NO_ERROR.search(line)
                and line not in errors):
            errors.append(line)
    errors = errors[-MAX_ERRORS:]
    lines = [f"Version {header_value(text, 'Version') or '?'}, "
             f"SteamOS {header_value(text, 'SteamOS') or '?'}, "
             f"{header_value(text, 'Install') or '?'} install, "
             f"watcher {header_value(text, 'Watcher') or '?'}."]
    lines += ["", "Latest errors:" if errors else "No errors in the logs.", ""]
    if errors:
        lines += ["```", *errors, "```"]
    lines += ["", "(The full logs file can be downloaded from the same page on the Deck.)"]
    query = {"template": "bug.yml", "version": header_value(text, "Version"),
             "logs": "\n".join(lines)}
    return f"{base}?{urllib.parse.urlencode(query)}"


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Familiar logs</title>
<style>
body {{ background: #15171A; color: #E6E1D6; font: 16px/1.5 Inter, system-ui, sans-serif;
       max-width: 30em; margin: 2em auto; padding: 0 1em; }}
h1 {{ font-size: 1.3em; }}
a.button {{ display: block; text-align: center; padding: .8em; margin: 1em 0;
           border-radius: .4em; text-decoration: none; font-weight: 600; }}
a.primary {{ background: #7BE08A; color: #15171A; }}
a.secondary {{ border: 1px solid #8A8F98; color: #E6E1D6; }}
p.small {{ color: #8A8F98; font-size: .9em; }}
</style></head><body>
<h1>Familiar: report a problem</h1>
<p>Report a bug opens a form on GitHub with your Familiar version and the latest
errors already filled in. Say what went wrong, then submit it. You need a GitHub
account.</p>
<a class="button primary" href="{report}" rel="noreferrer">Report a bug</a>
<a class="button secondary" href="{file}" download>Download the logs</a>
<p class="small">The logs have no API key, no screenshots and no player name. This
page closes in a few minutes.</p>
</body></html>
"""


class LogPage:
    """One file, one token, a few minutes."""

    def __init__(self, make_text: Callable[[], str], log: Callable[[str], None] = print,
                 seconds: float = PAGE_SECONDS,
                 find_address: Callable[[], str | None] = lan_address,
                 clock: Callable[[], float] = time.time):
        self.make_text = make_text
        self.log = log
        self.seconds = seconds
        self.find_address = find_address
        self.clock = clock
        self.lock = threading.Lock()
        self.server: HTTPServer | None = None
        self.token = ""
        self.url = ""
        self.expires = 0.0
        self.body = b""
        self.downloads = 0
        self._timer: threading.Timer | None = None

    def start(self) -> dict:
        """Build the file and serve it (a new token each time)."""
        self.stop()
        host = self.find_address()
        if not host:
            return {**self.status(), "error": "No network. Connect the Deck to Wi-Fi first."}
        body = self.make_text().encode()
        try:
            server = HTTPServer((host, 0), self._handler())
        except OSError:
            return {**self.status(), "error": "Could not open the page."}
        token = secrets.token_urlsafe(24)
        with self.lock:
            self.server = server
            self.token = token
            self.url = f"http://{host}:{server.server_address[1]}/{token}"
            self.expires = self.clock() + self.seconds
            self.body = body
            self.downloads = 0
            self._timer = threading.Timer(self.seconds, self._close, args=(server,))
            self._timer.daemon = True
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2},
                         daemon=True, name="familiar-log-page").start()
        self._timer.start()
        self.log(f"Familiar: logs page open for a few minutes ({len(body)} bytes)")
        return self.status()

    def stop(self) -> dict:
        with self.lock:
            server = self.server
        if server:
            self._close(server)
        return self.status()

    def status(self) -> dict:
        with self.lock:
            active = self.server is not None
            return {"active": active, "url": self.url if active else "",
                    "expires": self.expires if active else 0.0,
                    "downloads": self.downloads, "bytes": len(self.body) if active else 0}

    def _close(self, server: HTTPServer) -> None:
        with self.lock:
            if self.server is not server:
                return
            self.server = None
            self.token = ""
            self.body = b""
            timer, self._timer = self._timer, None
        if timer and timer is not threading.current_thread():
            timer.cancel()
        # shutdown() waits for serve_forever, so never call it on the serving thread.
        threading.Thread(target=self._shutdown, args=(server,), daemon=True).start()

    @staticmethod
    def _shutdown(server: HTTPServer) -> None:
        server.shutdown()
        server.server_close()

    def _route(self, path: str) -> str:
        """"page" for /<token>, "file" for /<token>/logs.txt, else ""."""
        with self.lock:
            token = self.token
        given = urllib.parse.urlsplit(path).path.lstrip("/")
        kind = "page"
        if given.endswith("/logs.txt"):
            given, kind = given[:-len("/logs.txt")], "file"
        ok = bool(token) and hmac.compare_digest(given.encode(), token.encode())
        return kind if ok else ""

    def _page(self) -> bytes:
        with self.lock:
            body, token = self.body, self.token
        return PAGE.format(report=html.escape(report_url(body.decode(errors="replace"))),
                           file=html.escape(f"/{token}/logs.txt")).encode()

    def _download(self) -> bytes:
        with self.lock:
            self.downloads += 1
            return self.body

    def _handler(self):
        owner = self

        class Handler(BaseHTTPRequestHandler):
            timeout = REQUEST_TIMEOUT
            server_version = "Familiar"
            sys_version = ""

            def log_message(self, format, *args):
                pass  # the default writes each request line, with the token, to stderr

            def do_GET(self):  # noqa: N802
                route = owner._route(self.path)
                if not route:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return
                self.send_response(200)
                if route == "page":
                    body = owner._page()
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Security-Policy",
                                     "default-src 'none'; style-src 'unsafe-inline'")
                else:
                    body = owner._download() if self.command == "GET" else owner.body
                    name = time.strftime("familiar-logs-%Y%m%d-%H%M.txt")
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                if self.command == "GET":
                    self.wfile.write(body)

            do_HEAD = do_GET  # noqa: N815

        return Handler
