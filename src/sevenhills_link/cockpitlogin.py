"""Cockpit is signed in with this PC's own key (0.48.0, decided 2026-12-23).

The member links the PC once, and Cockpit (edgewin.py) is signed in as the same member: there is no
second sign-in in the window. 7Net's side of it is docs/wiki/cockpit-sign-in.md there.

A key alone opens no window. Anybody can send a member a link code of their own, and a member who
presses "Connect this PC" has then linked a stranger's PC. That key may send game data. To open the
member's account it must first be shown to sit on the same PC as their signed-in browser:

1. Link makes a secret, listens on 127.0.0.1 and tells 7Net the port and the secret's SHA-256.
2. The member's browser, signed in to 7Net, is given a proof and posts it to that port. 127.0.0.1 is
   the member's own PC, whoever started the link.
3. Link hands 7Net the proof and the secret together with its key. From then on the key is proved.

A PC linked with 0.48 does this as a part of linking. One that was linked before does it the first
time Cockpit shows: through the window itself when that is signed in already, else a tab opens in
the browser for a moment.

For the window Link then gets a code that works once and for a minute, and gives it to the window's
own page over the bridge. No code is ever in an address, and nothing here is kept or logged.
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.server
import logging
import re
import secrets
import socket
import socketserver
import threading
import time
import urllib.parse
import webbrowser

from . import api

log = logging.getLogger(__name__)

CODE = re.compile(r"^[A-Za-z0-9_-]{43}$")      # 32 bytes, the way 7Net writes them
BODY_MAX = 2048
DOOR_S = 630.0          # the door closes by itself: the member may have to sign in to 7Net first
BROWSER_S = 600.0       # how long the browser may take
HELD_S = 55.0           # a proof works for a minute
CODE_S = 45.0           # so does the window's code
LINKED_S = 6.0          # right after linking the proof is on its way

NOT_LINKED = "This PC is not linked. Link it in 7Hills Link first."
NO_LONGER = "This PC is no longer linked. Link it again in 7Hills Link."


def new_secret() -> tuple[str, str]:
    """(the secret, what 7Net is told of it: its SHA-256)."""
    secret = secrets.token_urlsafe(32)
    return secret, base64.urlsafe_b64encode(hashlib.sha256(secret.encode("ascii")).digest()).decode("ascii").rstrip("=")


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False          # on Windows that would let another program take the same port

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Not HTTPServer's own: it looks up the PC's name, which can take seconds.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Door:
    """Where the browser hands the proof in, on 127.0.0.1. It answers one thing, POST /proof with a
    code, and what a code is worth is for 7Net to say: a wrong one opens nothing and does not close
    the door for the right one."""

    def __init__(self, take, back: str):
        """take(code): None when it went well, else why not. back: where the browser goes then."""
        self._take, self._back = take, back
        door = self

        class Handler(http.server.BaseHTTPRequestHandler):
            timeout = 5
            server_version, sys_version = "7HillsLink", ""

            def do_POST(self):
                door._answer(self)

            def do_GET(self):
                self.send_error(404)

            def log_message(self, *_):
                pass

        self._server = _Server(("127.0.0.1", 0), Handler)
        self.port = int(self._server.server_address[1])
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.25}, name="cockpit-door", daemon=True).start()

    def shut(self) -> None:
        # From a thread of its own: shutdown() waits for the loop, and the caller may be one of its answers.
        def run():
            self._server.shutdown()
            self._server.server_close()
        threading.Thread(target=run, name="cockpit-door-shut", daemon=True).start()

    def _answer(self, h) -> None:
        # The page that posts sends no referrer, so a browser may say its origin is "null".
        here = (f"127.0.0.1:{self.port}", f"localhost:{self.port}")
        if h.path != "/proof" or (h.headers.get("Host") or "").lower() not in here or h.headers.get("Origin") not in (None, "null", api.BASE):
            return h.send_error(403)
        try:
            size = int(h.headers.get("Content-Length") or 0)
        except ValueError:
            size = 0
        if not 0 < size <= BODY_MAX:
            return h.send_error(400)
        code = urllib.parse.parse_qs(h.rfile.read(size).decode("ascii", "replace")).get("code", [""])[0]
        if not CODE.match(code):
            return h.send_error(400)
        why = self._take(code)
        if why is None:
            h.send_response(303)
            h.send_header("Location", self._back)
            body = b""
        else:
            h.send_response(200)
            h.send_header("Content-Type", "text/html; charset=utf-8")
            body = PAGE.replace("@@", html.escape(why)).encode("utf-8")
        h.send_header("Cache-Control", "no-store")
        h.send_header("Referrer-Policy", "no-referrer")
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)


PAGE = ("<!doctype html><meta charset=utf-8><title>7Hills Link</title>"
        "<body style=\"margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0d0d0d;"
        "color:#e8e8e8;font:18px/1.5 'Segoe UI',sans-serif\"><p style=\"max-width:440px;padding:24px\">"
        "7Hills Link could not confirm this PC: @@<br>Go back to Cockpit and press Try again.</p>")


class _Round:
    """One sign-in of the window: "wait", "browser", then "code" or "error"."""

    def __init__(self):
        self.state, self.code, self.error, self.at, self.over = "wait", None, None, time.monotonic(), False


class SignIn:
    def __init__(self, core, open_url=None):
        self._core = core
        self._open = open_url or webbrowser.open
        self._lock = threading.RLock()
        self._door: Door | None = None
        self._secret: str | None = None              # belongs to the door
        self._linking = False                        # the key this proof is for has not come yet
        self._held: tuple[str, float] | None = None  # so a proof that came first waits for it
        self._linked_at = -LINKED_S
        self._round: _Round | None = None
        self._proved = threading.Event()
        self.came = threading.Event()                # a proof has come: the key is there to be fetched (Core._poll_link)

    # ---------------------------------------------------------------- with Link's own linking

    def for_link(self) -> dict | None:
        """What the link request tells 7Net: {port, challenge}. None when no port could be opened: the
        PC is linked all the same, and confirmed when Cockpit shows."""
        self.reset()
        self._linking = True
        return self._open_door(self._first, "/link?done=1")

    def _first(self, code: str) -> str | None:
        with self._lock:
            if self._linking:
                self._held = (code, time.monotonic())
                self.came.set()
                return None
        self._hand_in(code)
        return None              # the PC is linked either way; Cockpit confirms it later if this did not

    def key_arrived(self) -> None:
        """The PC has just been linked."""
        with self._lock:
            self._linking = False
            self._linked_at = time.monotonic()
            held, self._held = self._held, None
        if held and time.monotonic() - held[1] < HELD_S:
            self._hand_in(held[0])

    def note(self, cockpit) -> None:
        """7Net's settings answer: {open, proved}. Once a key is proved it stays so."""
        if isinstance(cockpit, dict) and cockpit.get("proved") is True:
            self._proved.set()

    def reset(self) -> None:
        """Unlinked, or about to be linked anew: nothing from before counts."""
        with self._lock:
            self._shut()
            self._linking, self._held = False, None
            self._linked_at = -LINKED_S
            self._proved.clear()
            self.came.clear()
            if self._round:
                self._round.over = True
            self._round = None

    @property
    def proved(self) -> bool:
        return self._proved.is_set()

    # ---------------------------------------------------------------- the proof

    def _open_door(self, take, back: str) -> dict | None:
        secret, challenge = new_secret()
        try:
            door = Door(take, api.BASE + back)
        except OSError as e:
            log.warning("cockpit: no port to listen on: %s", e)
            return None
        with self._lock:
            self._shut()
            self._door, self._secret = door, secret
        t = threading.Timer(DOOR_S, self._shut, args=(door,))
        t.daemon = True
        t.start()
        return {"port": door.port, "challenge": challenge}

    def _shut(self, door: Door | None = None) -> None:
        with self._lock:
            if self._door and (door is None or door is self._door):
                self._door.shut()
                self._door = self._secret = None

    def _hand_in(self, code: str) -> str | None:
        """The proof goes to 7Net with the secret. None when this PC is confirmed, else why not."""
        token, secret = self._core.token, self._secret
        if not token or not secret:
            return "7Hills Link was not waiting for this."
        try:
            api.send_proof(token, code, secret)
        except api.ApiError as e:
            log.info("cockpit: the proof was not taken: %s %s", e.status, e.code)
            return self._why(e)
        log.info("cockpit: this PC is confirmed")
        self._proved.set()
        self._shut()
        return None

    def take(self, code: str) -> str | None:
        """The proof the window's own page was given (EdgeApi.edge_proof)."""
        return self._hand_in(code) if CODE.match(code) else "That is not a proof."

    def _on_its_way(self) -> bool:
        """Just linked: the browser is about to hand the proof in. Waits for it a moment."""
        left = self._linked_at + LINKED_S - time.monotonic()
        return left > 0 and self._proved.wait(left)

    def _start_proof(self) -> dict | str:
        """Asks 7Net for a new proof: {url, ask}, or why there is none."""
        token = self._core.token
        if not token:
            return NOT_LINKED
        door = self._open_door(self._hand_in, "/link/here?done=1")
        if not door:
            return "7Hills Link could not open a port on this PC."
        try:
            got = api.start_proof(token, door["port"], door["challenge"])
        except api.ApiError as e:
            return self._why(e)
        if not str(got.get("url") or "").startswith(api.BASE + "/") or not CODE.match(str(got.get("ask") or "")):
            return "7Net gave an answer 7Hills Link does not understand."
        return got

    def _why(self, e: "api.ApiError") -> str:
        if e.status == 401 and e.code:
            self._core.key_refused(e)
            return NO_LONGER
        if e.status == 0:
            return "7Net cannot be reached. Check the connection."
        if e.status in (429, 503):
            return "7Net is busy. Try again in a moment."
        if e.status == 404:
            return "7Net does not have this yet."
        return e.message or "7Net did not answer."

    # ---------------------------------------------------------------- the window

    def ask(self, again: bool = False) -> dict:
        """What the window's sign-in page is told, each time it asks: {state, code or error}. The first
        time starts a sign-in; a code or an error is given once. `again`: the member pressed Try again."""
        with self._lock:
            r = self._round
            if r and r.state == "code" and time.monotonic() - r.at > CODE_S:
                r = None                       # nobody fetched it in time
            if r and again and r.state == "browser":
                r.over = True                  # the tab was closed, or never opened: open it once more
                r = None
            if r is None:
                r = self._round = _Round()
                threading.Thread(target=self._go, args=(r,), name="cockpit-sign-in", daemon=True).start()
                return {"state": "wait"}
            if r.state in ("code", "error"):
                self._round = None
            return {"state": r.state, "code": r.code, "error": r.error}

    def _go(self, r: _Round) -> None:
        for first in (True, False):
            token = self._core.token
            if not token:
                return self._end(r, error=NOT_LINKED)
            try:
                code = api.window_code(token).get("code")
            except api.ApiError as e:
                if not (first and e.status == 409 and e.code == "unproved"):
                    return self._end(r, error=self._why(e))
                why = self._confirm(r, token)
                if why:
                    return self._end(r, error=why)
                continue
            if CODE.match(str(code or "")):
                return self._end(r, code=code)
            return self._end(r, error="7Net gave an answer 7Hills Link does not understand.")

    def _end(self, r: _Round, code: str | None = None, error: str | None = None) -> None:
        with self._lock:
            if r.over:
                return
            r.code, r.error, r.at = code, error, time.monotonic()
            r.state = "code" if code else "error"
            if error:
                log.info("cockpit: not signed in: %s", error)

    def _confirm(self, r: _Round, token: str) -> str | None:
        """Has the member's browser confirm that this is their PC. None when it has."""
        if self._on_its_way():
            return None
        self._proved.clear()                   # 7Net has just said that it is not
        got = self._start_proof()
        if isinstance(got, str):
            return got
        r.state = "browser"
        try:
            opened = self._open(got["url"])
        except Exception as e:  # noqa: BLE001
            log.warning("cockpit: the browser did not open: %s", e)
            opened = False
        if opened is False:
            return "Your browser did not open."
        until = time.monotonic() + BROWSER_S
        while not r.over and time.monotonic() < until:
            if self._proved.wait(0.5):
                return None
            if self._core.token != token:
                return NOT_LINKED
        return "Your browser did not confirm this PC."

    def account(self, user_id: str) -> dict:
        """The window is signed in to 7Net as this member. {other: true} when Link is linked to somebody
        else. {ask} when this PC still has to be confirmed: the page can do that itself."""
        member = self._member()
        if not member or not user_id:
            return {}
        if user_id != member:
            return {"other": True}
        if self.proved or self._on_its_way():
            return {}
        got = self._start_proof()
        return {"ask": got["ask"]} if isinstance(got, dict) else {}

    def _member(self) -> str | None:
        """The id of the member this PC is linked to."""
        c = self._core
        if c.token and not isinstance(c.member, dict):
            c.refresh_settings(force=True)
        m = c.member
        return str(m["id"]) if isinstance(m, dict) and m.get("id") else None
