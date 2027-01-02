"""Talks to 7Net (www.7hills.space) and keeps the device key."""

from __future__ import annotations

import http.client
import json
import os
import platform
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import __version__
from .paths import data_dir

BASE = os.environ.get("SEVENHILLS_LINK_BASE", "https://www.7hills.space")
UA = f"7HillsLink/{__version__} ({platform.system()} {platform.release()})"
KEYRING_SERVICE = "7HillsLink"


# Bytes sent to and received from 7Net, for the traffic readout in the window.
traffic = {"out": 0, "in": 0}


class ApiError(Exception):
    """status 0 means 7Net could not be reached. code and reason come from 7Net's
    answer when a PC key is refused: code 'unlinked' (reason user, admin,
    replaced, limit or all), 'expired', 'unauthorized' or 'not_member'."""

    def __init__(self, status: int, message: str, code: str | None = None, reason: str | None = None):
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message
        self.code = code
        self.reason = reason


# ------------------------------------------------------------------ transport (0.36.1)
# Until 0.36.0 every call went through urllib.request.urlopen: a new TLS context (on Windows
# that reads the system's certificate store), a new TCP connection and a new handshake, up
# to five times a second while flying. Now a few connections to 7Net are kept open and
# shared by all threads, with one TLS context for the whole run. Behind a proxy, and for a
# redirect, a call still goes the old way.

POOL_MAX = 4           # idle connections kept; more threads than this at once open their own
IDLE_MAX_S = 20.0      # an idle connection older than this is not trusted: the far end may have closed it
_STALE = (http.client.RemoteDisconnected, http.client.CannotSendRequest, ConnectionResetError,
          ConnectionAbortedError, BrokenPipeError)

_pool_lock = threading.Lock()
_pool: list[tuple[str, http.client.HTTPConnection, float]] = []    # (origin, connection, idle since)
_ctx: ssl.SSLContext | None = None
_opener: urllib.request.OpenerDirector | None = None


def _context() -> ssl.SSLContext:
    global _ctx
    if _ctx is None:
        _ctx = ssl.create_default_context()
    return _ctx


def _take(origin: str) -> http.client.HTTPConnection | None:
    """An idle connection to `origin` that is still fresh; stale ones are closed on the way."""
    now = time.monotonic()
    found = None
    with _pool_lock:
        keep = []
        for o, conn, since in _pool:
            if now - since > IDLE_MAX_S or o != origin:
                _close(conn)
            elif found is None:
                found = conn
            else:
                keep.append((o, conn, since))
        _pool[:] = keep
    return found


def _give(origin: str, conn: http.client.HTTPConnection) -> None:
    with _pool_lock:
        if len(_pool) < POOL_MAX:
            _pool.append((origin, conn, time.monotonic()))
            return
    _close(conn)


def _close(conn) -> None:
    try:
        conn.close()
    except Exception:  # noqa: BLE001
        pass


def close_connections() -> None:
    """Drops every kept connection (the client stops, or BASE changed in a test)."""
    with _pool_lock:
        for _o, conn, _since in _pool:
            _close(conn)
        _pool.clear()


def _connect(u: urllib.parse.SplitResult, timeout: float) -> http.client.HTTPConnection:
    if u.scheme == "https":
        conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout, context=_context())
    else:
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    conn.connect()
    # http.client sends the headers and the body as two writes. On a kept connection the
    # second then waits for the far end's delayed acknowledgement of the first (about 40 ms
    # measured) unless the socket sends small writes at once.
    try:
        conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    return conn


def _by_urllib(method: str, url: str, data: bytes | None, headers: dict, timeout: float, limit: int | None):
    """The old way, for a proxy or a redirect. One opener, so the TLS context is still made once."""
    global _opener
    if _opener is None:
        _opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_context()))
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with _opener.open(req, timeout=timeout) as r:
            return r.status, r.reason, (r.read(limit) if limit else r.read())
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
        except Exception:  # noqa: BLE001
            raw = b""
        return e.code, e.reason, raw


def _send(method: str, path: str, data: bytes | None, headers: dict, timeout: float, limit: int | None = None):
    """One request to 7Net -> (status, reason, body). Raises OSError (http.client's errors
    included) when 7Net cannot be reached."""
    url = BASE + path
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise OSError(f"bad address: {BASE}")
    if urllib.request.getproxies().get(u.scheme) and not urllib.request.proxy_bypass(u.hostname):
        return _by_urllib(method, url, data, headers, timeout, limit)
    origin = f"{u.scheme}://{u.netloc}"
    target = (u.path or "/") + ("?" + u.query if u.query else "")
    for attempt in (0, 1):
        conn = _take(origin) if attempt == 0 else None
        reused = conn is not None
        if conn is None:
            conn = _connect(u, timeout)
        try:
            conn.timeout = timeout
            if conn.sock is not None:
                conn.sock.settimeout(timeout)
            conn.request(method, target, body=data, headers=headers)
            r = conn.getresponse()
            raw = r.read()
        except _STALE:
            # A kept connection the far end had already closed: nothing was answered, so the
            # same request goes once more on a new one. On a new connection it is an error.
            _close(conn)
            if reused:
                continue
            raise
        except BaseException:
            _close(conn)
            raise
        if r.will_close:
            _close(conn)
        else:
            _give(origin, conn)
        if r.status in (301, 302, 303, 307, 308):
            return _by_urllib(method, url, data, headers, timeout, limit)
        return r.status, r.reason, (raw[:limit] if limit else raw)
    raise OSError("7Net closed the connection")       # not reached: the second attempt returns or raises


def _refused(status: int, reason: str, raw: bytes) -> "ApiError":
    code = why = None
    try:
        j = json.loads(raw or b"{}")
        msg = j.get("error", reason)
        code, why = j.get("code"), j.get("reason")
    except Exception:  # noqa: BLE001
        msg = str(reason)
    return ApiError(status, str(msg), code if isinstance(code, str) else None, why if isinstance(why, str) else None)


def _call(method: str, path: str, body: dict | None = None, token: str | None = None, timeout: float = 10) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": UA}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    traffic["out"] += len(data or b"") + 300   # body plus roughly the request headers
    try:
        status, reason, raw = _send(method, path, data, headers, timeout)
        if status >= 400:
            raise _refused(status, reason, raw)
        raw = raw or b"{}"
        traffic["in"] += len(raw) + 200
        # A 200 that is not 7Net's JSON (a hotel wifi sign-in page, a block page from a
        # filter) is a network problem, not an answer: report it like one instead of
        # letting the decode error end the thread that called.
        try:
            answer = json.loads(raw)
        except ValueError:
            raise ApiError(0, "Got a web page instead of an answer from 7Net. Check the connection.") from None
        if not isinstance(answer, dict):
            raise ApiError(0, "Unexpected answer from 7Net.")
        return answer
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:
        raise ApiError(0, str(e)) from None


def device_name() -> str:
    return (platform.node() or "PC")[:60]


def install_id() -> str:
    """A random id for this installation, made on first use and kept in the data folder.
    When the same installation is linked again, 7Net unlinks its old key. Not tied to
    the hardware."""
    f = data_dir() / "install.id"
    try:
        return str(uuid.UUID(f.read_text().strip()))
    except (OSError, ValueError):
        pass
    new = str(uuid.uuid4())
    try:
        f.write_text(new)
    except OSError:
        pass
    return new


def start_link(proof: dict | None = None) -> dict:
    """proof (0.48.0, cockpitlogin.py): {port, challenge}, where the member's browser can show that it
    is on this PC. Left out, or on an older 7Net, the PC is linked all the same."""
    body = {"device_name": device_name(), "install_id": install_id()}
    if proof:
        body["proof"] = proof
    return _call("POST", "/api/telemetry/link/start", body)


def start_proof(token: str, port: int, challenge: str) -> dict:
    """A PC that was linked before 0.48 asks to show that it is the member's own: {url, ask, expires_in}."""
    return _call("POST", "/api/telemetry/device/proof/start", {"port": port, "challenge": challenge}, token=token)


def send_proof(token: str, code: str, verifier: str) -> dict:
    """The proof the browser handed over, with the secret it belongs to. 403 and 410: it does not work."""
    return _call("POST", "/api/telemetry/device/proof", {"code": code, "verifier": verifier}, token=token)


def window_code(token: str) -> dict:
    """A code that signs Cockpit's window in, once and within a minute: {code}. 409 "unproved" first."""
    return _call("POST", "/api/telemetry/device/window", {}, token=token)


def unlink_device(token: str) -> dict:
    """Asks 7Net to stop accepting this PC's key. Call before forgetting the key."""
    return _call("POST", "/api/telemetry/device/unlink", {}, token=token, timeout=6)


def poll_link(code: str, poll_secret: str) -> dict:
    return _call("POST", "/api/telemetry/link/poll", {"code": code, "poll_secret": poll_secret})


_UNSET = object()
# The newest upload 7Net took, as it was sent, for Settings › Your data (0.54.0): {"at", "body"}. In
# memory only.
last_ingest: dict = {}


def ingest(token: str, frame: dict | None, events: list[str], location=_UNSET, why: str | None = None) -> dict:
    """location: a place from Game.log (location.Tracker.snapshot), None to clear it, or left out.
    why: with no frame, why the game sends no telemetry (telereason.py, 0.42.0)."""
    body = {"client_version": __version__, "frame": frame, "events": events}
    if location is not _UNSET:
        body["location"] = location
    if frame is None and why:
        body["tele"] = {"why": why}
    reply = _call("POST", "/api/telemetry/ingest", body, token=token)
    global last_ingest
    last_ingest = {"at": time.time(), "body": body}
    return reply


def send_blueprints(token: str, live: bool, sessions: list[dict]) -> dict:
    """Received Blueprint lines from LIVE's Game.log (blueprints.py). live: seen as they were written."""
    body = {"client_version": __version__, "live": bool(live), "sessions": sessions}
    return _call("POST", "/api/link/blueprints", body, token=token, timeout=30)


def send_gamelog(token: str, live: bool, sessions: list[dict]) -> dict:
    """Game log events (gamelog.py): sessions [{"started", "items": [{"at", "raw", "k"}]}]."""
    body = {"client_version": __version__, "live": bool(live), "sessions": sessions}
    return _call("POST", "/api/link/gamelog", body, token=token, timeout=45)


def send_kill(token: str, event: dict) -> dict:
    """One kill or loss of the member's, the moment the log has it (killfeed.py), with the places
    it may pop up in. Answers the card: the other player's name and org."""
    body = {"client_version": __version__, "event": event}
    return _call("POST", "/api/link/kill", body, token=token, timeout=12)


def test_kill(token: str, place: str, kind: str) -> dict:
    """A made-up kill in one place of the member's own pages: "edge", "float" or "live"."""
    return _call("POST", "/api/link/kill", {"client_version": __version__, "test": {"place": place, "kind": kind}}, token=token, timeout=12)


def send_blackbox(token: str, body: dict) -> dict:
    """One black box recording: {"v": 1, "data": base64 of the gzipped JSON} (blackbox.py)."""
    return _call("POST", "/api/link/blackbox", body, token=token, timeout=30)

def sync_locations(token: str, state: dict, pairs: list[dict], channel: str | None = None) -> dict:
    """The game's location numbers, learnt together: sends the pairs this PC's Game.log taught
    it and gets back 7Net's merged table when it holds another one (location.LocationTable)."""
    body = {"client_version": __version__, "generation": state.get("generation"), "revision": state.get("revision"), "pairs": pairs}
    if channel:
        body["channel"] = channel.lower()
    return _call("POST", "/api/telemetry/locations", body, token=token, timeout=20)


def get_settings(token: str) -> dict:
    return _call("GET", "/api/telemetry/device/settings", token=token)


def get_view(token: str) -> dict:
    """The member's running party as 7Net shows it (same as /api/party/:id/view), for the
    Stream Deck plugin; {"party": None} when not in one."""
    return _call("GET", "/api/telemetry/device/view", token=token, timeout=6)


def ship_press(token: str, what: str, ship_id: str | None = None) -> dict:
    """A press on the Stream Deck's ship keys (0.56.0): "mark" the ship where it stands, the way "back"
    to it (`ship_id`: which of the marked ones), or "stop". {"ok", "text", "ship"}; an ApiError says why
    not, in a few words in `reason`."""
    return _call("POST", "/api/telemetry/device/ship", {"do": what, **({"id": ship_id} if ship_id else {})}, token=token, timeout=8)


def get_device_timers(token: str) -> dict:
    """The game timers switched on for the web (Executive Hangar, …): anchor and phases, for the
    Stream Deck plugin's TIMERS page. {"timers": [...], "server_now": iso}."""
    return _call("GET", "/api/telemetry/device/timers", token=token, timeout=8)


def get_callouts(token: str, pack: str = "") -> dict:
    """The voice callouts 7Net has published (voice.py): families, callouts, a hash per sound.
    `pack` (0.44.0): the voice the member chose; 7Net answers with that voice's sounds, and with
    the standard voice for a line the pack does not have."""
    return _call("GET", "/api/telemetry/device/callouts" + ("?pack=" + urllib.parse.quote(pack, safe="") if pack else ""), token=token)


def get_voice_name_audio(token: str, net_id: str, limit: int = 1_200_000) -> bytes:
    """The spoken name of a voice channel, a WAV (0.22.1, 7Net migration 207): said when the active
    channel changes. 404 when 7Net has no sound for it (yet). Raises ApiError like _call."""
    req = urllib.request.Request(BASE + "/api/voice/names/audio?net=" + urllib.parse.quote(net_id, safe=""), method="GET")
    req.add_header("User-Agent", UA)
    req.add_header("Authorization", "Bearer " + token)
    traffic["out"] += 300
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(limit + 1)
        traffic["in"] += len(data) + 200
        if len(data) > limit or data[:4] != b"RIFF":
            raise ApiError(0, "7Net sent something that is not a sound.")
        return data
    except urllib.error.HTTPError as e:
        raise ApiError(e.code, str(e.reason)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(0, str(e)) from None


def get_callout_audio(token: str, key: str, limit: int, pack: str = "") -> bytes:
    """The published sound of one callout, a WAV. Raises ApiError like _call."""
    req = urllib.request.Request(BASE + "/api/telemetry/device/callouts/audio?key=" + urllib.parse.quote(key, safe="")
                                 + ("&pack=" + urllib.parse.quote(pack, safe="") if pack else ""), method="GET")
    req.add_header("User-Agent", UA)
    req.add_header("Authorization", "Bearer " + token)
    traffic["out"] += 300
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(limit + 1)
        traffic["in"] += len(data) + 200
        if len(data) > limit or data[:4] != b"RIFF":
            raise ApiError(0, "7Net sent something that is not a callout sound.")
        return data
    except urllib.error.HTTPError as e:
        raise ApiError(e.code, str(e.reason)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(0, str(e)) from None


def get_callout_weapon_audio(token: str, weapon: str, limit: int) -> bytes:
    """The spoken name of one gun for "weapon inop" (0.32.0), e.g. "Size 4, M7A Cannon, inop",
    a WAV made by 7Net. `weapon` is the gun's class without its item number. Raises ApiError
    like _call (404: 7Net knows no gun by that name)."""
    req = urllib.request.Request(BASE + "/api/telemetry/device/callouts/weapon?cls=" + urllib.parse.quote(weapon, safe=""), method="GET")
    req.add_header("User-Agent", UA)
    req.add_header("Authorization", "Bearer " + token)
    traffic["out"] += 300
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(limit + 1)
        traffic["in"] += len(data) + 200
        if len(data) > limit or data[:4] != b"RIFF":
            raise ApiError(0, "7Net sent something that is not a sound.")
        return data
    except urllib.error.HTTPError as e:
        raise ApiError(e.code, str(e.reason)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(0, str(e)) from None


# ---- talking to the 7Net AI (aivoice.py). This PC's key makes the place 'link' on 7Net. ----

def ai_status(token: str) -> dict:
    """May I talk to the AI here, how it is set up, how many questions I asked in 24 hours and
    the limit, and the phrases the recognizer should listen for."""
    return _call("GET", "/api/assistant/voice?place=link", token=token, timeout=15)


def ai_speech_token(token: str) -> dict:
    """A ten-minute Azure Speech token for the microphone: {token, region}."""
    return _call("POST", "/api/assistant/voice", {"place": "link"}, token=token, timeout=15)


def ai_history(token: str, after: int | None = None) -> dict:
    """My questions of the last 24 hours from every place, oldest first."""
    return _call("GET", "/api/assistant/voice/history?place=link" + (f"&after={int(after)}" if after else ""), token=token, timeout=15)


def ai_first_sound(token: str, log_id: int, ms: int) -> dict:
    return _call("POST", "/api/assistant/voice/history", {"place": "link", "log_id": log_id, "first_sound_ms": ms}, token=token)


def ai_ask(token: str, body: dict, timeout: float = 90):
    """Asks; yields the answer's events as dicts while it is written (start, delta, retract,
    done, error). Raises ApiError like _call. Closing the generator ends the request."""
    data = json.dumps({**body, "place": "link"}).encode()
    req = urllib.request.Request(BASE + "/api/assistant/voice/ask", data=data, method="POST")
    req.add_header("User-Agent", UA)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "text/event-stream")
    req.add_header("Authorization", "Bearer " + token)
    traffic["out"] += len(data) + 300
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read() or b"{}")
            msg, code = j.get("error", e.reason), j.get("code")
        except Exception:
            msg, code = str(e.reason), None
        raise ApiError(e.code, str(msg), code if isinstance(code, str) else None) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(0, str(e)) from None
    try:
        for raw in r:
            traffic["in"] += len(raw)
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data: "):
                continue
            try:
                ev = json.loads(line[6:])
            except ValueError:
                continue
            if isinstance(ev, dict):
                yield ev
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(0, str(e)) from None
    finally:
        r.close()


def ai_speak(token: str, text: str, lang: str, first: bool, log_id: int, limit: int = 4_000_000) -> bytes:
    """One sentence of an answer as a WAV, in the voice set on 7Net. Raises ApiError like _call."""
    data = json.dumps({"place": "link", "text": text, "lang": lang, "first": first, "log_id": log_id}).encode()
    req = urllib.request.Request(BASE + "/api/assistant/voice/speak", data=data, method="POST")
    req.add_header("User-Agent", UA)
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + token)
    traffic["out"] += len(data) + 300
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            wav = r.read(limit + 1)
        traffic["in"] += len(wav) + 200
        if len(wav) > limit or wav[:4] != b"RIFF":
            raise ApiError(0, "7Net sent something that is not a sound.")
        return wav
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read() or b"{}").get("error", e.reason)
        except Exception:
            msg = str(e.reason)
        raise ApiError(e.code, str(msg)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(0, str(e)) from None


def patch_settings(token: str, patch: dict) -> dict:
    return _call("PATCH", "/api/telemetry/device/settings", patch, token=token)


def get_voice_nets(token: str) -> dict:
    """The voice nets the member is in now (voicenet.py): {enabled, reason, url, nets: [...]}."""
    # sections=1 (0.29.0): the ship's sections too; 7Net leaves them out for a client that does not ask.
    # vc=1 (0.64.0): and "vc", the VC channel of Talk that the member's Cockpit or browser is in.
    return _call("GET", "/api/voice/nets?sections=1&vc=1", token=token, timeout=8)


def get_voice_rooms(token: str) -> dict:
    """The VC channels of Talk with who is in them (0.64.0): {open, in, rooms: [...]}, as on 7hills.space/talk."""
    return _call("GET", "/api/voice/rooms", token=token, timeout=8)


def post_voice_comms(token: str, body: dict) -> dict:
    """Mute comms, the comms level and the nets as this PC has them (0.30.0, commsrelay.py), for
    the Comms card on 7hills.space/live and /mobile. Kept in 7Net's memory only."""
    return _call("POST", "/api/voice/comms", body, token=token, timeout=8)


def wait_voice_comms(token: str, wait_s: int = 25) -> dict:
    """What /live, /mobile or a browser's /edge asked Link to do (mute, unmute, Comms - / +):
    {commands: [...]}. 7Net holds the request up to `wait_s` seconds and answers at once when a
    press comes, so a press on the phone reaches this PC within a moment."""
    return _call("GET", "/api/voice/comms/wait?s=" + str(int(wait_s)), token=token, timeout=wait_s + 10)


def get_voice_token(token: str, net: str) -> dict:
    """A LiveKit token and the end-to-end key for one net: {url, room, token, key, version, can_talk}."""
    return _call("POST", "/api/voice/token", {"net": net}, token=token, timeout=8)


def get_voice_people(token: str) -> dict:
    """The People panel: members with Link, voice online, Do not disturb, blocks, own groups."""
    return _call("GET", "/api/voice/people", token=token, timeout=8)


def voice_groups(token: str, method: str, body: dict) -> dict:
    """Own voice groups: POST make, PATCH change (owner), DELETE delete (owner) or leave."""
    return _call(method, "/api/voice/groups", body, token=token, timeout=8)


def voice_me(token: str, body: dict) -> dict:
    """Do not disturb and blocks: {dnd} | {block: id} | {unblock: id}."""
    return _call("POST", "/api/voice/me", body, token=token, timeout=8)


def voice_who(token: str, net: str, ids: list[str]) -> dict:
    """Names behind the sealed identities of a net (Org and the squadron nets, 0.20.0):
    {"who": {identity: {"id", "name"}}}. 7Net names whoever talks, and whom the rank rule shows."""
    return _call("POST", "/api/voice/who", {"net": net, "ids": ids[:50]}, token=token, timeout=6)


def get_chats(token: str) -> dict:
    """The Party, Ship and Event squad chats the member is in now, with unread counts (chat.py)."""
    return _call("GET", "/api/comms", token=token, timeout=8)


def get_friends(token: str) -> dict:
    """Friends and own groups with unread counts, as the top bar on 7Net has them."""
    return _call("GET", "/api/friends", token=token, timeout=8)


def get_presence(token: str) -> dict:
    """The member's own presence status (0.31.0): {status: 'auto' | 'dnd' | 'hidden' | 'offline',
    until, chosen, lamp}. Read when Link starts, before going live (Do not disturb is left alone)."""
    return _call("GET", "/api/presence", token=token, timeout=8)


def set_presence(token: str, status: str, dnd: str | None = None) -> dict:
    """The member's own presence status (0.28.0, 7Net migration 235): 'auto' (Online), 'dnd' with a
    length ('1h' | '4h' | 'tomorrow' | 'manual'), 'hidden' or 'offline'. Answers {status, until}."""
    body: dict = {"status": status}
    if dnd:
        body["dnd"] = dnd
    return _call("PATCH", "/api/presence", body, token=token, timeout=8)


def friend_patch(token: str, friend_id: str, body: dict) -> dict:
    """One friend's switches, from the menu on a friend in the Chat tab (0.22.0, 7Net migration 206):
    {"muted": bool} | {"show_me": bool} | {"block": bool}."""
    return _call("PATCH", "/api/friends/" + urllib.parse.quote(friend_id, safe=""), body, token=token, timeout=8)


def chat_messages(token: str, kind: str, chat_id: str) -> dict:
    """The newest messages of one chat; reading marks it read. kind: comms | group | friend."""
    q = urllib.parse.quote(chat_id, safe="")
    path = {"comms": "/api/comms/messages?net=" + q, "group": "/api/friends/groups/" + q + "/messages",
            "friend": "/api/friends/messages?with=" + q}[kind]
    return _call("GET", path, token=token, timeout=8)


def chat_send(token: str, kind: str, chat_id: str, body: str) -> dict:
    if kind == "comms":
        return _call("POST", "/api/comms/messages", {"net": chat_id, "body": body}, token=token, timeout=8)
    if kind == "group":
        return _call("POST", "/api/friends/groups/" + urllib.parse.quote(chat_id, safe="") + "/messages", {"body": body}, token=token, timeout=8)
    return _call("POST", "/api/friends/messages", {"to": chat_id, "body": body}, token=token, timeout=8)


def dispatch_asks(token: str) -> dict:
    """What Org Command asked this member to help with: {"asks": [{id, sos_id, status, name, level, needs, where}]}."""
    return _call("GET", "/api/dispatch/asks", token=token, timeout=8)


def dispatch_answer(token: str, sos_id: str, answer: str) -> dict:
    return _call("POST", "/api/dispatch/answer", {"sos_id": sos_id, "answer": answer}, token=token, timeout=8)


# ------------------------------------------------------------------ settings backups (game/manager.py)
# The same 7Net endpoints 7Bind used (7Bind's docs/API.md): one gzip'd blob per backup.

def _raw(method: str, path: str, data: bytes | None, token: str, content_type: str = "application/gzip",
         timeout: float = 60) -> bytes:
    headers = {"User-Agent": UA, "Authorization": "Bearer " + token}
    if data is not None:
        headers["Content-Type"] = content_type
    traffic["out"] += len(data or b"") + 300
    try:
        status, reason, body = _send(method, path, data, headers, timeout, limit=8_000_000)
        if status >= 400:
            raise _refused(status, reason, body)
        traffic["in"] += len(body) + 200
        return body
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:
        raise ApiError(0, str(e)) from None


def upload_backup(token: str, meta: dict, blob: bytes) -> dict:
    """POST the backup blob; the index fields travel in the query so the body stays the exact blob."""
    req_meta = {k: meta.get(k) for k in ("id", "channel", "kind", "name", "game_version", "game_build",
                                          "content_hash", "created_at", "pc")}
    path = "/api/bind/backups?meta=" + urllib.parse.quote(json.dumps(req_meta, separators=(",", ":")))
    body = _raw("POST", path, blob, token)
    try:
        answer = json.loads(body or b"{}")
    except ValueError:
        raise ApiError(0, "Got a web page instead of an answer from 7Net. Check the connection.") from None
    return answer if isinstance(answer, dict) else {}


def list_backups(token: str, channel: str | None = None) -> list[dict]:
    q = "?channel=" + urllib.parse.quote(channel) if channel else ""
    return _call("GET", "/api/bind/backups" + q, token=token, timeout=20).get("backups") or []


def download_backup(token: str, cloud_id: str) -> bytes:
    return _raw("GET", f"/api/bind/backups/{urllib.parse.quote(cloud_id)}/download", None, token)


# ------------------------------------------------------------------ device key

def _key_file():
    return data_dir() / "device.key"


def load_token() -> str | None:
    try:
        import keyring  # type: ignore
        t = keyring.get_password(KEYRING_SERVICE, "device")
        if t:
            return t
    except Exception:
        pass
    f = _key_file()
    return f.read_text().strip() or None if f.exists() else None


def save_token(token: str) -> None:
    try:
        import keyring  # type: ignore
        keyring.set_password(KEYRING_SERVICE, "device", token)
        return
    except Exception:
        pass
    _key_file().write_text(token)


def clear_token() -> None:
    try:
        import keyring  # type: ignore
        keyring.delete_password(KEYRING_SERVICE, "device")
    except Exception:
        pass
    f = _key_file()
    if f.exists():
        f.unlink()
