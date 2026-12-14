"""Share logs: a text file of Familiar's logs for a bug report, downloaded from the
Deck by a phone or laptop on the same Wi-Fi.

The panel's Share logs button builds the file once (a snapshot, never the API key,
screenshots, recaps or build files; the player's name and anything shaped like a key
are removed) and serves it for a few minutes at a URL with a random one-time token,
shown as a QR code, the same way the key page works (key_entry.py). Other paths get
404, and the page closes when the time is up or the panel closes it.
"""

from __future__ import annotations

import hmac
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

    def _token_ok(self, path: str) -> bool:
        with self.lock:
            token = self.token
        given = urllib.parse.urlsplit(path).path.lstrip("/")
        return bool(token) and hmac.compare_digest(given.encode(), token.encode())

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
                if not owner._token_ok(self.path):
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return
                body = owner._download() if self.command == "GET" else owner.body
                name = time.strftime("familiar-logs-%Y%m%d-%H%M.txt")
                self.send_response(200)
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
