"""The Anthropic API key, from the panel: typed, or pasted on a phone (P3 step 4).

Standard library only: this runs in Decky's bundled Python, without the anthropic SDK.

The key lives in one place, <config dir>/key, mode 600, the file the watcher reads.
Nothing here logs, prints or returns it. The panel learns only whether there is a
key, its last 4 characters, and whether Anthropic takes it.

Typed entry: KeyEntry.set_key checks the key with Anthropic, then saves it.

Phone entry: KeyPage serves one small page on the Deck's local network address for
5 minutes. Its URL carries a random one-time token, shown in the panel as a QR code;
any other path gets 404. The phone posts the key to the same check and save as typed
entry, and the page closes as soon as one key is saved. With no network (no local
address), the page does not start and the panel says to connect to Wi-Fi first.

The page is plain HTTP on the local network: a key pasted there crosses the home
network unencrypted, once. Typing it in the panel avoids that.
"""

import hmac
import html
import ipaddress
import os
import secrets
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

KEY_FILE = "key"
KEY_PREFIX = "sk-ant-"
MIN_KEY_LENGTH = 30
MAX_KEY_LENGTH = 300
MODELS_URL = "https://api.anthropic.com/v1/models?limit=1"
API_VERSION = "2023-06-01"
CHECK_TIMEOUT = 10  # seconds
RECHECK_UNCHECKED = 60  # seconds before trying again when Anthropic could not be reached

PAGE_SECONDS = 300
MAX_BODY = 2048  # bytes; a key is about 110
MAX_FAILED_POSTS = 5  # then the page closes
REQUEST_TIMEOUT = 10  # seconds a phone gets to send its request

# Check results.
WORKS = "works"
REFUSED = "refused"
UNCHECKED = "unchecked"  # Anthropic could not be reached, or answered something else
MISSING = "missing"
BAD_SHAPE = "bad_shape"

MESSAGES = {
    WORKS: "Saved. The key works.",
    UNCHECKED: "Saved. Familiar could not reach Anthropic to check it.",
    REFUSED: "Anthropic refused that key. Check it and try again.",
    BAD_SHAPE: "That is not an Anthropic API key. It starts with sk-ant-.",
}


def shape_ok(key) -> bool:
    """A quick check before asking Anthropic: sk-ant-, no spaces, a sane length."""
    return (isinstance(key, str) and key.startswith(KEY_PREFIX)
            and MIN_KEY_LENGTH <= len(key) <= MAX_KEY_LENGTH
            and key.isascii() and key.isprintable() and not any(c.isspace() for c in key))


# SteamOS's trusted certificates; Decky's bundled Python does not find them itself.
CA_FILES = ("/etc/ssl/certs/ca-certificates.crt",
            "/etc/ca-certificates/extracted/tls-ca-bundle.pem")


def ssl_context() -> ssl.SSLContext:
    for path in CA_FILES:
        if os.path.exists(path):
            return ssl.create_default_context(cafile=path)
    return ssl.create_default_context()


def check_key(key: str, urlopen=urllib.request.urlopen) -> str:
    """WORKS, REFUSED or UNCHECKED, from one GET of the models list (free)."""
    req = urllib.request.Request(MODELS_URL, method="GET",
                                 headers={"x-api-key": key, "anthropic-version": API_VERSION})
    try:
        with urlopen(req, timeout=CHECK_TIMEOUT, context=ssl_context()) as resp:
            return WORKS if resp.status == 200 else UNCHECKED
    except urllib.error.HTTPError as e:
        return REFUSED if e.code in (401, 403) else UNCHECKED
    except (OSError, ValueError):  # URLError, timeouts, no network
        return UNCHECKED


def write_key(config_dir: Path, key: str) -> Path:
    """Write <config dir>/key atomically, mode 600 from the moment it exists."""
    config_dir = Path(config_dir)
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / KEY_FILE
    tmp = config_dir / f".{KEY_FILE}.{secrets.token_hex(6)}.part"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        try:
            os.write(fd, (key + "\n").encode("ascii"))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def read_key(config_dir: Path) -> str:
    """The saved key, or "" if there is none. For this module only."""
    try:
        return (Path(config_dir) / KEY_FILE).read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return ""


def lan_address() -> str | None:
    """The Deck's address on the local network, or None with no network.

    Connecting a UDP socket sends nothing; it only picks the interface the default
    route uses. Only private addresses count, so the page is never served to the
    internet if the Deck somehow has a public one."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.254.254.254", 1))
        addr = s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return None
    if ip.is_loopback or ip.is_unspecified or not ip.is_private:
        return None
    return addr


class KeyEntry:
    """Checks and saves the key, and says what the panel may know about it."""

    def __init__(self, config_dir: Path, checker: Callable[[str], str] = check_key,
                 log: Callable[[str], None] = lambda msg: None,
                 clock: Callable[[], float] = time.time):
        self.config_dir = Path(config_dir)
        self.checker = checker
        self.log = log
        self.clock = clock
        self.lock = threading.Lock()
        self._checked: tuple | None = None  # (file stamp, result, when)

    @property
    def path(self) -> Path:
        return self.config_dir / KEY_FILE

    def _stamp(self) -> tuple | None:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def set_key(self, key) -> dict:
        """Check a key, save it unless Anthropic refuses it. {'ok', 'state', 'message'}.
        Saved when it works, and also when Anthropic could not be reached."""
        key = key.strip() if isinstance(key, str) else ""
        if not shape_ok(key):
            self.log("Familiar: key not saved, wrong shape")
            return {"ok": False, "state": BAD_SHAPE, "message": MESSAGES[BAD_SHAPE]}
        state = self.checker(key)
        if state == REFUSED:
            self.log("Familiar: key not saved, Anthropic refused it")
            return {"ok": False, "state": REFUSED, "message": MESSAGES[REFUSED]}
        with self.lock:
            write_key(self.config_dir, key)
            self._checked = (self._stamp(), state, self.clock())
        self.log(f"Familiar: key saved ({state})")
        return {"ok": True, "state": state, "message": MESSAGES[state]}

    def status(self) -> dict:
        """{'present', 'last4', 'state'}: state is works, refused, unchecked or missing.
        Asks Anthropic once per saved key (again after a minute if it could not)."""
        key = read_key(self.config_dir)
        if not key:
            return {"present": False, "last4": "", "state": MISSING}
        stamp = self._stamp()
        with self.lock:
            cached = self._checked
        fresh = (cached and cached[0] == stamp
                 and (cached[1] != UNCHECKED or self.clock() - cached[2] < RECHECK_UNCHECKED))
        if fresh:
            state = cached[1]
        else:
            state = self.checker(key)
            with self.lock:
                self._checked = (stamp, state, self.clock())
        return {"present": True, "last4": key[-4:], "state": state}


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Familiar</title>
<style>
body {{ background: #15171A; color: #E6E1D6; font-family: Inter, system-ui, sans-serif;
  margin: 0; padding: 32px 20px; }}
main {{ max-width: 420px; margin: 0 auto; }}
h1 {{ font-weight: normal; letter-spacing: 1px; margin: 0 0 16px; }}
p {{ line-height: 1.5; }}
.note {{ color: #8A8F98; font-size: 14px; }}
.ok {{ color: #7BE08A; }}
input {{ width: 100%; box-sizing: border-box; padding: 12px; font-size: 16px;
  background: #22252A; color: #E6E1D6; border: 1px solid #4A4E55; border-radius: 6px; }}
button {{ margin-top: 12px; width: 100%; padding: 12px; font-size: 16px; border: 0;
  border-radius: 6px; background: #7BE08A; color: #15171A; }}
</style></head>
<body><main>
<h1>Familiar</h1>
{body}
</main></body></html>
"""

FORM = """<p>Paste your Anthropic API key. It goes to your Deck and nowhere else.</p>
{error}
<form method="post" action="{action}" autocomplete="off">
<input type="password" name="key" aria-label="API key" placeholder="sk-ant-..."
  autocapitalize="off" autocorrect="off" spellcheck="false" required>
<button type="submit">Save key</button>
</form>
<p class="note">This page closes in a few minutes, or when the key is saved.</p>
"""

DONE = """<p class="ok">{message}</p>
<p>Familiar has your key. You can close this page.</p>
"""


def page(body: str) -> bytes:
    return PAGE.format(body=body).encode("utf-8")


def form_page(action: str, error: str = "") -> bytes:
    err = f'<p class="note">{html.escape(error)}</p>' if error else ""
    return page(FORM.format(action=html.escape(action, quote=True), error=err))


class KeyPage:
    """The phone page: one token, one key, a few minutes."""

    def __init__(self, entry: KeyEntry, on_saved: Callable[[], None] = lambda: None,
                 seconds: float = PAGE_SECONDS,
                 find_address: Callable[[], str | None] = lan_address,
                 clock: Callable[[], float] = time.time):
        self.entry = entry
        self.on_saved = on_saved
        self.seconds = seconds
        self.find_address = find_address
        self.clock = clock
        self.lock = threading.Lock()
        self.server: HTTPServer | None = None
        self.token = ""
        self.url = ""
        self.expires = 0.0
        self.saved = False
        self.failed = 0
        self._timer: threading.Timer | None = None

    def start(self) -> dict:
        """Serve the page (a new token each time). {'active', 'url', 'expires', ...}."""
        self.stop()
        host = self.find_address()
        if not host:
            return {**self.status(), "error": "No network. Connect the Deck to Wi-Fi, "
                                              "or type the key here."}
        try:
            server = HTTPServer((host, 0), self._handler())
        except OSError:
            return {**self.status(), "error": "Could not open the page. Type the key here."}
        token = secrets.token_urlsafe(24)
        port = server.server_address[1]
        with self.lock:
            self.server = server
            self.token = token
            self.url = f"http://{host}:{port}/{token}"
            self.expires = self.clock() + self.seconds
            self.saved = False
            self.failed = 0
            self._timer = threading.Timer(self.seconds, self._close, args=(server,))
            self._timer.daemon = True
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2},
                         daemon=True, name="familiar-key-page").start()
        self._timer.start()
        self.entry.log("Familiar: key page open for a few minutes")
        return self.status()

    def stop(self) -> dict:
        with self.lock:
            server = self.server
        if server:
            self._close(server)
        return self.status()

    def status(self) -> dict:
        """What the panel shows: is the page up, its URL and expiry, was a key saved."""
        with self.lock:
            active = self.server is not None
            return {"active": active, "url": self.url if active else "",
                    "expires": self.expires if active else 0.0, "saved": self.saved}

    def _close(self, server: HTTPServer) -> None:
        with self.lock:
            if self.server is not server:
                return
            self.server = None
            self.token = ""
            timer, self._timer = self._timer, None
        if timer and timer is not threading.current_thread():
            timer.cancel()
        # shutdown() waits for serve_forever, so never call it on the serving thread.
        threading.Thread(target=self._shutdown, args=(server,), daemon=True).start()

    @staticmethod
    def _shutdown(server: HTTPServer) -> None:
        server.shutdown()
        server.server_close()

    def _post(self, server: HTTPServer, form: dict) -> tuple[int, bytes]:
        key = (form.get("key") or [""])[0]
        result = self.entry.set_key(key)
        if result["ok"]:
            with self.lock:
                self.saved = True
            self._close(server)
            try:
                self.on_saved()
            except Exception:  # the page must still answer the phone
                self.entry.log("Familiar: restarting after the new key failed")
            return 200, page(DONE.format(message=html.escape(result["message"])))
        with self.lock:
            self.failed += 1
            too_many = self.failed >= MAX_FAILED_POSTS
        if too_many:
            self._close(server)
            return 400, page('<p>Too many tries. Open the page again from the Deck.</p>')
        return 400, form_page(self._path(), result["message"])

    def _path(self) -> str:
        with self.lock:
            return f"/{self.token}" if self.token else "/"

    def _token_ok(self, path: str) -> bool:
        with self.lock:
            token = self.token
        given = urllib.parse.urlsplit(path).path.lstrip("/")
        return bool(token) and hmac.compare_digest(given.encode(), token.encode())

    def _handler(self):
        owner = self

        class Handler(BaseHTTPRequestHandler):
            timeout = REQUEST_TIMEOUT
            server_version = "Familiar"
            sys_version = ""

            def log_message(self, format, *args):
                pass  # the default writes each request line, with the token, to stderr

            def _send(self, code: int, body: bytes = b"") -> None:
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; style-src 'unsafe-inline'; "
                                 "form-action 'self'")
                self.send_header("Connection", "close")
                self.end_headers()
                if body and self.command != "HEAD":
                    self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                if not owner._token_ok(self.path):
                    return self._send(404)
                self._send(200, form_page(owner._path()))

            do_HEAD = do_GET  # noqa: N815

            def do_POST(self):  # noqa: N802
                if not owner._token_ok(self.path):
                    return self._send(404)
                try:
                    length = int(self.headers.get("Content-Length", ""))
                except ValueError:
                    return self._send(411)
                if length < 0 or length > MAX_BODY:
                    return self._send(413)
                body = self.rfile.read(length)
                try:
                    form = urllib.parse.parse_qs(body.decode("ascii"), max_num_fields=5)
                except (UnicodeDecodeError, ValueError):
                    form = {}
                code, page_bytes = owner._post(self.server, form)
                self._send(code, page_bytes)

        return Handler
