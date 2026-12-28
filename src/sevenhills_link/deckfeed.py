"""Local feed for the 7Hills Deck Stream Deck plugin.

The plugin reads everything from 7Hills Link, never from 7Net or the game's telemetry
directly, so a crew sees the same ship on the Stream Deck as on 7hills.space:

  status   game, 7Net and telemetry state, the same as the window's status line
  frame    the member's own telemetry frame, straight from the game (up to 10 a second)
  view     the member's running party from 7Net (GET /api/telemetry/device/view), the
           same view as the party page on the site, about once a second while in one
  voice    the voice nets (voicenet.py deck_payload), whenever one changes: a new net or
           group, who talks, on/off, ear, Mute comms, the comms level ("voices", 0 to 1.5)
  timers   the game timers 7Net keeps (Executive Hangar, …): anchor and phases, asked for every
           five minutes; the plugin counts down by itself (0.26.0)

The plugin can also post: /v1/voice/ptt (a talk key held or let go; repeated every second
while held; "to:<profile id>" talks to one person), /v1/voice/prepare (Talk to… shows or
picked these people: join their inboxes ahead), /v1/voice/deafen (Mute comms: {"on": bool}, or
{"toggle": true}), /v1/voice/comms (Comms - and +: {"step": -1 | 1}, 0.30.0), /v1/voice/active
(Previous or Next channel; the net id "active" in /v1/voice/ptt talks in the active one),
/v1/ai/key (the 7Net AI's talk key, repeated every second while held, as a talk key is) and
/v1/ship (0.56.0: {"do": "mark" | "back" | "stop"}, with "back" also {"id": <the ship NEXT SHIP
picked>}, passed on to 7Net, which keeps the marks and works out the way back; answers what 7Net said).

It is a small HTTP server on 127.0.0.1 only. At start it writes a fresh random key to
deck.json in the client's data folder; the plugin reads the file and sends the key with
every request. Requests without the key, with a browser's Origin header or for another
Host are refused, so a web page cannot read it. Nothing here sends anything to the game:
ship actions are the plugin's own (see gamecfg.set_actions). While they are on, status also
carries the game's telemetry passphrase so the plugin can send them (passphrase.py).
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from . import __version__, api, widgetfeed
from .log import log
from .paths import data_dir

API = 1
DEFAULT_PORT = 47862
FRAME_GAP = 0.1          # at most 10 frames a second to the plugin
KEEPALIVE = 15.0
WHERE_GAP = 1.0          # position for waypoint guidance: once a second is enough
VIEW_EVERY = 1.0         # while in a party
VIEW_IDLE = 10.0         # not in a party: look again now and then
VIEW_WAY = 2.0           # on the way back to a ship: the step, the height and the target change all the time
SHIP_PRESSES = ("mark", "back", "stop")
SHIP_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")   # a mark on 7Net
VIEW_ERROR_WAIT = 5.0
TIMERS_EVERY = 300.0     # the game timers again every five minutes (a reset or a switch on 7Net)
TIMERS_RETRY = 60.0      # until the first answer


class DeckFeed:
    def __init__(self, core, folder: Path | None = None, port: int = DEFAULT_PORT,
                 get_view: Callable[[str], dict] = api.get_view) -> None:
        self.core = core
        self.folder = folder or data_dir()
        self.want_port = port
        self.get_view = get_view
        self.key = ""
        self.generation = 0
        self.port: int | None = None
        self.error: str | None = None
        self.view: dict | None = None
        self.view_at = 0.0
        self.view_error: str | None = None
        # Game timers from 7Net (0.26.0): asked for every TIMERS_EVERY while a plugin listens.
        self.timers: dict | None = None
        self.timers_at = 0.0
        self._timers_try = 0.0
        self.clients: dict[int, dict] = {}
        self.widget = widgetfeed.WidgetKey(self.folder)     # the iCUE widget's own key (widgetfeed.py)
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._stop = threading.Event()
        self._look = threading.Event()      # ask for the view now
        self.ask_ship: Callable[[str, str, str | None], dict] = api.ship_press

    @property
    def file(self) -> Path:
        return self.folder / "deck.json"

    @property
    def running(self) -> bool:
        return self._server is not None

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        if self._server:
            return
        self._stop.clear()
        handler = _make_handler(self)
        server = None
        for port in (self.want_port, 0):
            try:
                server = ThreadingHTTPServer(("127.0.0.1", port), handler)
                break
            except OSError as e:
                self.error = f"port {port}: {e}"
        if server is None:
            log.warning("deck feed could not start: %s", self.error)
            return
        server.daemon_threads = True
        self._server = server
        self.port = server.server_address[1]
        self.error = None
        self._new_key()
        self.widget.start(self.port)
        threading.Thread(target=server.serve_forever, name="deck-feed", daemon=True).start()
        threading.Thread(target=self._view_loop, name="deck-view", daemon=True).start()
        log.info("deck feed on 127.0.0.1:%s", self.port)

    def stop(self) -> None:
        self._stop.set()
        self._look.set()
        server, self._server = self._server, None
        if server:
            server.shutdown()
            server.server_close()
        self.generation += 1
        try:
            if self.file.exists() and json.loads(self.file.read_text(encoding="utf-8")).get("key") == self.key:
                self.file.unlink()
        except (OSError, ValueError):
            pass
        with self._lock:
            self.clients.clear()
        self.port = None

    def new_key(self) -> None:
        """A fresh key: connected plugins are cut off until they read deck.json again."""
        if self._server:
            self._new_key()
            self.widget.renew()

    def _new_key(self) -> None:
        self.key = secrets.token_urlsafe(32)
        self.generation += 1
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"api": API, "port": self.port, "key": self.key, "pid": os.getpid(), "version": __version__}), encoding="utf-8")
        os.replace(tmp, self.file)

    # ------------------------------------------------------------ data

    def status_payload(self) -> dict:
        c = self.core
        stream = getattr(c, "stream", None)
        return {
            "version": __version__,
            "channel": getattr(c, "channel", None),
            "game": bool(stream and stream.connected) or bool(getattr(c, "place_only", False)),
            "telemetry": bool(stream and stream.connected),
            "linked": bool(getattr(c, "linked", False)),
            "sending": bool(getattr(c, "last_upload", 0)) and not getattr(c, "upload_error", None),
            # Off for the plugin when the seat is not the pilot's and the member is no engineer.
            "ship_actions": (bool(c.prefs.get("ship_actions")) and (c.ship_actions_ok() if hasattr(c, "ship_actions_ok") else True)) if getattr(c, "prefs", None) else False,
            "engineer": c.engineer() if hasattr(c, "engineer") else False,
            # The plugin sends ship actions to the game itself, so it needs the game's telemetry
            # passphrase too (passphrase.py). Only while ship actions are on; this feed is local
            # and keyed, the same as the frames. Pasted once in 7Hills Link, not in the plugin.
            # The one the running game took (0.55.1): with "Read the passphrase from the game" on it can be
            # another than the one Link keeps. The kept one only until the stream is up.
            "game_passphrase": (getattr(stream, "secret", None) or getattr(c, "passphrase", None)) if (getattr(c, "prefs", None) and c.prefs.get("ship_actions")) else None,
            "member": (getattr(c, "member", None) or {}).get("handle"),
            "callouts": self._callouts(),
        }

    def _callouts(self) -> dict | None:
        """Voice callouts, for keys that show them: on or off, whole ship, and the last one said."""
        co = getattr(self.core, "callouts", None)
        if co is None:
            return None
        last = co.last_said
        from .voice import words
        says = next((words(c.get("says")) or None for c in co.published if last and c.get("key") == last[0]), None) if last else None
        return {"on": co.on, "whole_ship": co.whole_ship,
                "last": {"key": last[0], "says": says, "at": round(last[1], 1)} if last else None}

    def frame_payload(self) -> dict | None:
        from .core import without_uec
        stream = getattr(self.core, "stream", None)
        if not stream or not stream.connected:
            return None
        return without_uec(stream.peek())

    def where_payload(self) -> dict | None:
        """Where the member is, for waypoint guidance on the Stream Deck: the exact position on a
        body (`pos`) or in open space (`space`) and the place, as 7Net gets them. Only what the
        member shares with "Share exact position"; it stays on this PC (the feed is local)."""
        from .core import aged
        tracker = getattr(self.core, "tracker", None)
        if tracker is None:
            return None
        try:
            snap = aged(tracker.snapshot(), time.time()) or {}
        except Exception:  # noqa: BLE001 - a reading in progress must not end the stream
            return None
        out = {k: snap[k] for k in ("place_id", "pos", "space") if snap.get(k) is not None}
        return out or None

    def view_payload(self) -> dict | None:
        if self.view is None:
            return None
        return {**self.view, "fetched_at": self.view_at}

    def voice_payload(self) -> dict | None:
        """The voice nets for the plugin's Voice page: one talk key per net (voicenet.py)."""
        voice = getattr(self.core, "voice", None)
        if voice is None:
            return None
        try:
            payload = voice.deck_payload()
            # The 7Net AI's talk key (0.25.0): whether it is there for this member and what it does now.
            ai = getattr(self.core, "ai", None)
            if ai is not None and isinstance(payload, dict):
                payload["ai"] = ai.deck_status()
            return payload
        except Exception:  # noqa: BLE001 - voice must never end the stream
            return None

    def timers_payload(self) -> dict | None:
        """The game timers (Executive Hangar, …) as 7Net gave them, with how far this PC's clock is
        from 7Net's: the plugin works out lights and countdowns itself, every second."""
        t = self.timers
        if not t:
            return None
        return {"timers": t.get("timers") or [], "clock_offset_ms": t.get("clock_offset_ms", 0), "fetched_at": self.timers_at}

    def _fetch_timers(self, token: str) -> None:
        now = time.time()
        if now - self._timers_try < (TIMERS_EVERY if self.timers else TIMERS_RETRY):
            return
        self._timers_try = now
        try:
            got = api.get_device_timers(token)
        except api.ApiError as e:
            # An older 7Net, or not a member: keep what we have and try again later.
            log.info("deck feed: timers not loaded: %s %s", e.status, e.message)
            return
        except Exception as e:  # noqa: BLE001 - never let the thread die
            log.info("deck feed: timers not loaded: %s", e)
            return
        offset = 0
        try:
            from datetime import datetime
            server = datetime.fromisoformat(str(got.get("server_now")).replace("Z", "+00:00")).timestamp()
            offset = int(round((server - time.time()) * 1000))
        except (TypeError, ValueError):
            pass
        self.timers = {"timers": [t for t in got.get("timers") or [] if isinstance(t, dict)], "clock_offset_ms": offset}
        self.timers_at = time.time()

    def snapshot(self) -> dict:
        return {"api": API, "status": self.status_payload(), "frame": self.frame_payload(), "view": self.view_payload(),
                "where": self.where_payload(), "voice": self.voice_payload(), "timers": self.timers_payload()}

    def status(self) -> dict:
        """For the window."""
        with self._lock:
            clients = [{"name": v["name"], "since": v["since"]} for v in self.clients.values()]
        v = self.view or {}
        ship = None
        if v.get("my_ship_id"):
            ship = next((s for s in v.get("ships") or [] if s.get("vehicle_id") == v["my_ship_id"]), None)
        return {
            "on": self.running, "port": self.port, "error": self.error, "file": str(self.file), "clients": clients,
            "widget": self.running and self.widget.connected,
            "party": (v.get("party") or {}).get("name"),
            "ship": ship.get("label") if ship else None,
            "aboard": len(set((ship or {}).get("crew_seated") or []) | set((ship or {}).get("crew_aboard") or [])) if ship else 0,
            "view_age": round(time.time() - self.view_at, 1) if self.view_at else None,
            "view_error": self.view_error,
        }

    def _view_loop(self) -> None:
        while not self._stop.is_set():
            wait = VIEW_EVERY
            token = getattr(self.core, "token", None)
            with self._lock:
                listening = bool(self.clients) or self.widget.connected
            self.widget.tick()
            if not listening or not token:
                self.view, self.view_at = (None, 0.0) if not token else (self.view, self.view_at)
                wait = VIEW_EVERY
            else:
                self._fetch_timers(token)
                try:
                    v = self.get_view(token)
                    self.view, self.view_at, self.view_error = v, time.time(), None
                    if not v.get("party"):
                        wait = VIEW_WAY if (v.get("my_ship") or {}).get("way") else VIEW_IDLE
                except api.ApiError as e:
                    self.view_error = e.message
                    wait = VIEW_ERROR_WAIT
                except Exception as e:  # never let the thread die
                    self.view_error = str(e)
                    wait = VIEW_ERROR_WAIT
            # A press on a ship key changes how often: it does not wait out the slow turn.
            self._look.wait(wait)
            self._look.clear()

    def ship_press(self, what: str, ship_id: str | None = None) -> tuple[int, dict]:
        """MARK MY SHIP or BACK TO MY SHIP on the Stream Deck -> (status, answer). 7Net does it; the new
        state goes into the view at once, so every key on the deck shows it."""
        token = getattr(self.core, "token", None)
        if not token:
            return 409, {"error": "This PC is not linked to 7Net", "short": "link this PC"}
        try:
            got = self.ask_ship(token, what, ship_id)
        except api.ApiError as e:
            if e.status == 0:
                return 502, {"error": e.message, "short": "7Net not reached"}
            if e.code == "ship":
                return e.status, {"error": e.message, "short": e.reason or "7Net said no"}
            # Not about the ship: a key 7Net no longer takes, or a 7Net from before the ship keys.
            return 502, {"error": e.message, "short": "link this PC" if e.status == 401 else "7Net said no"}
        view = self.view
        if view is not None and "ship" in got:
            self.view = {**view, "my_ship": got["ship"]}
            self._look.set()
        return 200, {"ok": True, "text": got.get("text"), "ship": got.get("ship")}


def _make_handler(feed: DeckFeed):
    class Handler(BaseHTTPRequestHandler):
        server_version = "7HillsLinkDeck"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # quiet: no request lines in the log
            return

        def _refuse(self, code: int, msg: str) -> None:
            body = json.dumps({"error": msg}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def _allowed(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            if host not in (f"127.0.0.1:{feed.port}", f"localhost:{feed.port}"):
                self._refuse(403, "wrong host")
                return False
            if self.headers.get("Origin") is not None:
                self._refuse(403, "browsers are not allowed")
                return False
            got = self.headers.get("Authorization") or ""
            if not feed.key or not hmac.compare_digest(got.encode(), ("Bearer " + feed.key).encode()):
                self._refuse(401, "missing or wrong key")
                return False
            return True

        # ---- the iCUE widget (widgetfeed.py): its own key, one address, only to read

        def _widget(self, ask: bool = False) -> None:
            """GET /v1/widget, or with ask the browser's question whether it may (OPTIONS)."""
            origin, w = self.headers.get("Origin"), feed.widget
            host = (self.headers.get("Host") or "").lower()
            if origin and origin != w.origin:
                w.origin = origin[:80]
                log.info("widget: asked from %r", w.origin)
            if host not in (f"127.0.0.1:{feed.port}", f"localhost:{feed.port}"):
                return self._refuse(403, "wrong host")
            if not widgetfeed.origin_ok(origin):
                return self._refuse(403, "web pages are not allowed")
            got = self.headers.get("Authorization") or ""
            code, payload = 200, b""
            if ask:
                code = 204
            elif not w.key or not hmac.compare_digest(got.encode(), ("Bearer " + w.key).encode()):
                code, payload = 401, b'{"error": "missing or wrong key"}'
            else:
                if not w.connected:
                    log.info("widget: connected")
                    feed._look.set()             # the party view is fetched only while somebody looks
                w.asked_at = time.time()
                payload = json.dumps(widgetfeed.answer(feed), default=str).encode()
            self.send_response(code)
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            if ask:
                self.send_header("Access-Control-Allow-Methods", "GET")
                self.send_header("Access-Control-Allow-Headers", "Authorization")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Access-Control-Max-Age", "600")
            else:
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def do_OPTIONS(self):  # noqa: N802
            if self.path == "/v1/widget":
                return self._widget(ask=True)
            self._refuse(403, "browsers are not allowed")

        def do_GET(self):  # noqa: N802
            if self.path == "/v1/widget":
                return self._widget()
            if not self._allowed():
                return
            if self.path == "/v1/state":
                body = json.dumps(feed.snapshot(), default=str).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/v1/stream":
                return self._stream()
            self._refuse(404, "not found")

        def do_POST(self):  # noqa: N802
            if not self._allowed():
                return
            if self.path == "/v1/voice/ptt":
                # A talk key on the Stream Deck: {"net": "<net id>", "down": true|false}.
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
                    net, down = str(body["net"]), bool(body.get("down"))
                except (ValueError, KeyError, TypeError):
                    return self._refuse(400, "bad request")
                voice = getattr(feed.core, "voice", None)
                if voice is not None:
                    voice.deck_ptt(net, down)
                self.send_response(204)
                self.end_headers()
                return
            if self.path == "/v1/voice/prepare":
                # Talk to… on the Stream Deck shows or picked these people: {"ids": [profile id, …]}.
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    ids = json.loads(self.rfile.read(min(n, 4096)) or b"{}")["ids"]
                    if not isinstance(ids, list):
                        raise TypeError
                except (ValueError, KeyError, TypeError):
                    return self._refuse(400, "bad request")
                voice = getattr(feed.core, "voice", None)
                if voice is not None:
                    voice.deck_prepare([str(i) for i in ids][:20])
                self.send_response(204)
                self.end_headers()
                return
            if self.path in ("/v1/voice/active", "/v1/ai/key"):
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
                    if self.path == "/v1/voice/active":
                        # Previous or Next channel on the Stream Deck: {"step": -1 | 1}.
                        step = int(body["step"])
                        if step not in (-1, 1):
                            raise ValueError
                    else:
                        # The AI talk key on the Stream Deck: {"down": true|false}, repeated every second while held.
                        down = bool(body["down"])
                except (ValueError, KeyError, TypeError):
                    return self._refuse(400, "bad request")
                if self.path == "/v1/voice/active":
                    voice = getattr(feed.core, "voice", None)
                    if voice is not None:
                        voice.step_active(step)
                else:
                    ai = getattr(feed.core, "ai", None)
                    if ai is not None:
                        ai.deck_key(down)
                self.send_response(204)
                self.end_headers()
                return
            if self.path == "/v1/voice/deafen":
                # Mute comms on the Stream Deck: {"on": true|false}, or {"toggle": true} (0.30.0),
                # the same as Mute comms in the window.
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
                    toggle = body.get("toggle") is True
                    on = None if toggle else bool(body["on"])
                except (ValueError, KeyError, TypeError, AttributeError):
                    return self._refuse(400, "bad request")
                voice = getattr(feed.core, "voice", None)
                if voice is not None:
                    if toggle:
                        voice.toggle_mute("Stream Deck")
                    else:
                        voice.set_mute(on, "Stream Deck")
                self.send_response(204)
                self.end_headers()
                return
            if self.path == "/v1/voice/comms":
                # Comms - and + on the Stream Deck (0.30.0): {"step": -1 | 1}, 10 at a time.
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    step = int(json.loads(self.rfile.read(min(n, 4096)) or b"{}")["step"])
                    if step not in (-1, 1):
                        raise ValueError
                except (ValueError, KeyError, TypeError):
                    return self._refuse(400, "bad request")
                voice = getattr(feed.core, "voice", None)
                if voice is not None:
                    voice.step_voices(step, "Stream Deck")
                self.send_response(204)
                self.end_headers()
                return
            if self.path == "/v1/ship":
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
                    what, ship_id = body["do"], body.get("id") if body["do"] == "back" else None
                    if what not in SHIP_PRESSES or (ship_id is not None and not SHIP_ID.fullmatch(ship_id)):
                        raise ValueError
                except (ValueError, KeyError, TypeError):
                    return self._refuse(400, "bad request")
                return self._answer(*feed.ship_press(what, ship_id))
            self._refuse(404, "not found")

        def _answer(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _stream(self) -> None:
            gen = feed.generation
            cid = id(self)
            name = (self.headers.get("User-Agent") or "client")[:60]
            with feed._lock:
                feed.clients[cid] = {"name": name, "since": time.strftime("%H:%M")}
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                last = {"status": "", "frame": "", "view": "", "where": "", "voice": "", "timers": ""}
                last_frame_sent = 0.0
                last_where = 0.0
                last_write = time.time()
                self._event("hello", {"api": API, "version": __version__})
                while not feed._stop.is_set() and feed.generation == gen:
                    now = time.time()
                    for kind, payload in (("status", feed.status_payload()), ("view", feed.view_payload()),
                                          ("voice", feed.voice_payload()), ("timers", feed.timers_payload())):
                        js = json.dumps(payload, sort_keys=True, default=str)
                        if js != last[kind]:
                            last[kind] = js
                            self._raw(kind, js)
                            last_write = now
                    if now - last_frame_sent >= FRAME_GAP:
                        js = json.dumps(feed.frame_payload(), sort_keys=True, default=str)
                        if js != last["frame"]:
                            last["frame"] = js
                            last_frame_sent = now
                            self._raw("frame", js)
                            last_write = now
                    if now - last_where >= WHERE_GAP:
                        last_where = now
                        js = json.dumps(feed.where_payload(), sort_keys=True, default=str)
                        if js != last["where"]:
                            last["where"] = js
                            self._raw("where", js)
                            last_write = now
                    if now - last_write >= KEEPALIVE:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        last_write = now
                    time.sleep(0.05)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                with feed._lock:
                    feed.clients.pop(cid, None)
                    last = not feed.clients
                # The plugin is gone: no Stream Deck talk key stays held.
                voice = getattr(feed.core, "voice", None)
                if last and voice is not None:
                    try:
                        voice.release_deck()
                    except Exception:  # noqa: BLE001 - voice must never take the feed down
                        pass

        def _event(self, kind: str, payload) -> None:
            self._raw(kind, json.dumps(payload, default=str))

        def _raw(self, kind: str, js: str) -> None:
            self.wfile.write(f"event: {kind}\ndata: {js}\n\n".encode())
            self.wfile.flush()

    return Handler
