"""Voice nets: which nets to be in, the member's choices, and the voice engine process.

7Net decides who is in which net (www.7hills.space/api/voice/nets): Org, the party, the
event squad, the event's Command, each squadron and Squadron Leads. Every 20 seconds this
asks for the list; for a net that is new, or whose key version or talk right changed, it
asks 7Net for a token and the net's end-to-end key and tells the engine to join. A net
that is no longer listed is left at once.

The member's choices are kept in voice.json: voice on or off, microphone and headphones,
noise suppression, radio click, release delay, the Voices level, per net on/off (Org,
Squadron Leads and squadrons) and volume, and a talk button per net. Talk buttons for the
party, the event squad and Command are kept by kind, so the same button works in the
next party or event; the others by net.

The engine (voiceengine.py) is a second copy of the client started with --voice-engine:
it keeps the rooms, the microphone, the headphones and the talk buttons. It runs while
voice is on and this PC is linked. Nothing is sent unless a talk button is held.
"""

from __future__ import annotations

import importlib.util
import json
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import api
from .log import log
from .paths import data_dir

POLL_S = 20.0
RETRY_S = 6.0
TOKEN_REFRESH_S = 8 * 60    # a fresh token before the 10-minute one runs out, for a reconnect
BY_KIND = ("party", "event_squad", "command", "ship")

DEFAULTS = {
    "on": True, "input": None, "output": None, "noise": True, "click": True, "release_ms": 150,
    "voices": 0.85, "off": {}, "volume": {}, "bind": {}, "pan": {},
}


def bind_key(net: dict) -> str:
    """Where a net's talk button and volume are kept: by kind for nets that come and go.
    The inbox (type direct) holds the one Direct talk button, which sends to the ticked people."""
    return net["type"] if net.get("type") in BY_KIND + ("direct",) else net["id"]


PERSON = "person:"          # bind key prefix for one person's own talk button
PEOPLE_S = 60               # the People list again after a minute
CALLER_KEEP_S = 10 * 60     # a reply goes to the last caller for ten minutes
MAX_TARGETS = 10            # direct sends at once
DECK_HOLD_S = 2.5           # a Stream Deck talk key is repeated every second; let go when it stops


def available() -> bool:
    """The voice packages are in this build (not in the Linux test setup without them)."""
    return all(importlib.util.find_spec(m) is not None for m in ("livekit", "sounddevice", "numpy"))


class VoiceNets:
    def __init__(self, token=lambda: None, folder: Path | None = None, on_refused=None) -> None:
        self._token = token
        self._on_refused = on_refused
        self.path = (folder or data_dir()) / "voice.json"
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}
        if not isinstance(stored, dict):
            stored = {}
        # A copy of the defaults: the dicts in DEFAULTS must never be filled by one member's choices.
        self.p = json.loads(json.dumps({k: stored.get(k, v) for k, v in DEFAULTS.items()}))
        for k in ("off", "volume", "bind", "pan"):
            if not isinstance(self.p[k], dict):
                self.p[k] = {}
        self.nets: list[dict] = []
        self.server: dict = {"enabled": False, "reason": None, "url": None}
        self.error: str | None = None
        self.engine: dict = {}
        self.learning: str | None = None
        self.learn_error: str | None = None
        self.hear_self = False
        self.deaf = False
        self._joined: dict[str, tuple] = {}      # net id -> (version, can_talk, token time)
        # Direct sends and own groups (7Net migration 193)
        self.people: dict = {"me": None, "dnd": False, "people": [], "groups": []}
        self.people_error: str | None = None
        self._people_at = 0.0
        self.direct: dict = {"can_send": False, "dnd": False}
        self.ticked: list[str] = []               # profile ids to send Direct to
        self.last_caller: dict | None = None      # {id, name, at}
        self.send_errors: dict[str, str] = {}     # profile id -> why a send room was refused
        self._join_at: dict[str, float] = {}
        # Stream Deck talk keys held now: net id -> (engine rooms pressed, last repeat).
        self._deck: dict[str, tuple[list[str], float]] = {}
        self._deck_watch: threading.Thread | None = None
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="voice-nets", daemon=True)

    # ------------------------------------------------------------ choices

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.p), encoding="utf-8")
        except OSError:
            pass

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._stop_engine()

    def wake(self) -> None:
        self._wake.set()

    def set_on(self, on: bool) -> None:
        with self._lock:
            self.p["on"] = bool(on)
            self._save()
        self._wake.set()

    def set_net(self, net_id: str, on: bool | None = None, volume: float | None = None,
                pan: str | None = None) -> None:
        """pan: which earcup the net plays in, "left", "right" or "both" (kept per bind_key like volume)."""
        with self._lock:
            net = next((n for n in self.nets if n["id"] == net_id), None)
            if on is not None and net and net.get("optional"):
                if on:
                    self.p["off"].pop(net_id, None)
                else:
                    self.p["off"][net_id] = True
            key = bind_key(net) if net else net_id
            if volume is not None:
                self.p["volume"][key] = max(0.0, min(1.5, float(volume)))
            if pan is not None:
                if pan in ("left", "right"):
                    self.p["pan"][key] = pan
                else:
                    self.p["pan"].pop(key, None)
            if volume is not None or pan is not None:
                self._send({"op": "volume", "net": net_id, "volume": self.p["volume"].get(key, 1.0),
                            "pan": self.p["pan"].get(key, "both")})
            self._save()
        self._wake.set()

    def set_option(self, key: str, value) -> None:
        with self._lock:
            if key in ("input", "output"):
                self.p[key] = str(value) if value else None
            elif key in ("noise", "click"):
                self.p[key] = bool(value)
            elif key == "release_ms":
                self.p[key] = int(max(0, min(1000, float(value))))
            elif key == "voices":
                self.p[key] = max(0.0, min(1.5, float(value)))
            elif key == "hear_self":
                self.hear_self = bool(value)
            elif key == "deafen":
                self.deaf = bool(value)
                self._send({"op": "deafen", "on": self.deaf})
                return
            else:
                return
            if key != "hear_self":
                self._save()
            self._send_config()

    def learn(self, key: str | None) -> None:
        """Wait for the next button for `key` (a bind_key); None stops waiting."""
        with self._lock:
            self.learning = key
            self.learn_error = None
        self._send({"op": "learn", "on": key is not None})

    def unbind(self, key: str) -> None:
        with self._lock:
            self.p["bind"].pop(key, None)
            self._save()
            self._send_bindings()

    def _ptt_rooms(self, net_id: str) -> list[str]:
        """The engine rooms a talk key talks in: the net itself, or, for the inbox (Direct), which
        has no microphone of its own, the send rooms of the targets."""
        net = next((n for n in self.nets if n.get("id") == net_id), None)
        if net and net.get("type") == "direct":
            targets = set(self.targets())
            return [room for room in self._send_rooms() if room.split(":", 1)[1] in targets]
        return [net_id]

    def ptt(self, net_id: str, down: bool) -> None:
        """A touch talk button on the Edge page (edgewin.py): held as long as the finger is on it."""
        for room in self._ptt_rooms(str(net_id)):
            self._send({"op": "ptt", "net": room, "down": bool(down)})

    def deck_ptt(self, net_id: str, down: bool) -> None:
        """A talk key on the Stream Deck (deckfeed.py).

        The plugin repeats the press every second while the key is held; a press that is not
        repeated for DECK_HOLD_S is let go here, so a closed plugin or a lost key-up never
        leaves the microphone open. The rooms are kept for the whole press, so a Direct key
        lets go of the same people it started sending to."""
        net_id = str(net_id)
        with self._lock:
            if down:
                have = self._deck.get(net_id)
                rooms = have[0] if have else self._ptt_rooms(net_id)
                self._deck[net_id] = (rooms, time.time())
            else:
                have = self._deck.pop(net_id, None)
                rooms = have[0] if have else self._ptt_rooms(net_id)
            if down and self._deck_watch is None:
                self._deck_watch = threading.Thread(target=self._watch_deck, name="voice-deck", daemon=True)
                self._deck_watch.start()
        for room in rooms:
            self._send({"op": "ptt", "net": room, "down": bool(down)})

    def release_deck(self) -> None:
        """Let go of every Stream Deck talk key (the plugin went away)."""
        with self._lock:
            held, self._deck = self._deck, {}
        for rooms, _ in held.values():
            for room in rooms:
                self._send({"op": "ptt", "net": room, "down": False})

    def _expire_deck(self, now: float) -> None:
        with self._lock:
            stale = [k for k, (_, at) in self._deck.items() if now - at > DECK_HOLD_S]
            gone = [self._deck.pop(k)[0] for k in stale]
        for rooms in gone:
            for room in rooms:
                self._send({"op": "ptt", "net": room, "down": False})

    def _watch_deck(self) -> None:
        while not self._stop.wait(0.5):
            self._expire_deck(time.time())

    # ------------------------------------------------------------ callouts (voice.Player.route)

    def can_play(self) -> bool:
        return self._sock is not None and not self.engine.get("out_error")

    def play_sound(self, file: str) -> None:
        self._send({"op": "play", "path": str(file)})

    def stop_sound(self) -> None:
        self._send({"op": "stop_sound"})

    # ------------------------------------------------------------ engine process

    def _send(self, msg: dict) -> None:
        sock = self._sock
        if not sock:
            return
        data = (json.dumps(msg, separators=(",", ":")) + "\n").encode()
        with self._send_lock:
            try:
                sock.sendall(data)
            except OSError:
                pass

    def _send_config(self) -> None:
        self._send({"op": "config", "input": self.p["input"], "output": self.p["output"], "noise": self.p["noise"],
                    "click": self.p["click"], "release_ms": self.p["release_ms"], "voices": self.p["voices"],
                    "hear_self": self.hear_self})

    def _send_bindings(self) -> None:
        with self._lock:
            mapping: dict = {n["id"]: self.p["bind"].get(bind_key(n)) for n in self.nets
                             if n.get("type") != "direct" and self.p["bind"].get(bind_key(n))}
            # Send rooms: the Direct button for the ticked people (or the last caller), and
            # a person's own talk button for them. A room may have both.
            targets = set(self.targets())
            for room in self._send_rooms():
                pid = room.split(":", 1)[1]
                bl = []
                if pid in targets and self.p["bind"].get("direct"):
                    bl.append(self.p["bind"]["direct"])
                if self.p["bind"].get(PERSON + pid):
                    bl.append(self.p["bind"][PERSON + pid])
                if bl:
                    mapping[room] = bl
        self._send({"op": "bindings", "map": mapping})

    # ------------------------------------------------------------ direct and groups

    def targets(self) -> list[str]:
        """Who Direct sends to: the ticked people, or else the last caller (a reply)."""
        with self._lock:
            if self.ticked:
                return list(self.ticked[:MAX_TARGETS])
            c = self.last_caller
            if c and time.time() - c["at"] < CALLER_KEEP_S:
                return [c["id"]]
            return []

    def bound_people(self) -> list[str]:
        """People with their own talk button (bind key 'person:<id>')."""
        with self._lock:
            return [k[len(PERSON):] for k in self.p["bind"] if k.startswith(PERSON)]

    def _send_rooms(self) -> list[str]:
        if not self.direct.get("can_send"):
            return []
        with self._lock:
            reach = {p["id"]: p.get("reachable", True) for p in self.people.get("people") or []}
            loaded = bool(self.people.get("me"))
        out = []
        for t in self.targets() + self.bound_people():
            if t in self.send_errors or (loaded and not reach.get(t, False)):
                continue
            if t not in out:
                out.append(t)
        return ["direct:" + t for t in out]

    def add_binding(self, name: str = "") -> str | None:
        """'Add to bindings' in People: one ticked person gets a talk button of their own;
        two or more become an own group (named, or after them) with a talk button. Starts
        learning the button; an error text or None."""
        with self._lock:
            ids = list(self.ticked)
            names = {p["id"]: p.get("name") or "?" for p in self.people.get("people") or []}
        if not ids:
            return "Tick one or more people first"
        if len(ids) == 1:
            self.tick_only([])
            self.learn(PERSON + ids[0])
            return None
        token = self._token()
        if not token:
            return "Link this PC first"
        title = (name or "").strip() or ", ".join(names.get(i, "?") for i in ids)
        if len(title) > 40:
            title = title[:39].rstrip(", ") + "…"
        try:
            got = api.voice_groups(token, "POST", {"name": title, "members": ids})
        except api.ApiError as e:
            return e.message if e.status else "7Net cannot be reached"
        self.tick_only([])
        self._people_at = 0.0
        self._refresh_people(token)
        if got.get("id"):
            self.learn("group:" + str(got["id"]))
        self._wake.set()
        return None

    def remove_binding(self, key: str) -> str | None:
        """✕ on a binding: a person's button goes; an own group is deleted, someone else's left."""
        if key.startswith(PERSON):
            self.unbind(key)
            self._wake.set()
            return None
        if key.startswith("group:"):
            err = self.delete_group(key.split(":", 1)[1])
            if err is None:
                self.unbind(key)
            return err
        self.unbind(key)
        return None

    def bindings_list(self) -> list[dict]:
        """For the People panel: each person with a button of their own, and each group."""
        with self._lock:
            names = {p["id"]: p.get("name") or "?" for p in self.people.get("people") or []}
            out = []
            for pid in self.bound_people():
                b = self.p["bind"].get(PERSON + pid) or {}
                out.append({"key": PERSON + pid, "kind": "person", "id": pid, "name": names.get(pid, "Someone"),
                            "binding": b.get("label"), "error": self.send_errors.get(pid)})
            for g in self.people.get("groups") or []:
                b = self.p["bind"].get("group:" + g["id"]) or {}
                out.append({"key": "group:" + g["id"], "kind": "group", "id": g["id"], "name": g.get("name"),
                            "binding": b.get("label"), "mine": bool(g.get("mine")), "members": len(g.get("members") or [])})
            return out

    def tick(self, profile_id: str, on: bool) -> None:
        with self._lock:
            pid = str(profile_id)
            if on and pid not in self.ticked and len(self.ticked) < MAX_TARGETS:
                self.ticked.append(pid)
            elif not on and pid in self.ticked:
                self.ticked.remove(pid)
            self.send_errors.pop(pid, None)
        self._wake.set()

    def tick_only(self, ids: list) -> None:
        with self._lock:
            self.ticked = [str(i) for i in ids][:MAX_TARGETS]
            self.send_errors.clear()
        self._wake.set()

    def _people_call(self, fn) -> str | None:
        """Runs a call to 7Net about people or groups; refreshes the list; an error text or None."""
        token = self._token()
        if not token:
            return "Link this PC first"
        try:
            fn(token)
        except api.ApiError as e:
            return e.message if e.status else "7Net cannot be reached"
        self._people_at = 0.0
        self._refresh_people(token)
        self._wake.set()
        return None

    def save_group(self, name: str, group_id: str | None = None) -> str | None:
        """A group of the ticked people (new), or the ticked people as an own group's members."""
        members = self.targets() if self.ticked else []
        if group_id:
            return self._people_call(lambda t: api.voice_groups(t, "PATCH", {"id": group_id, "members": members, **({"name": name} if name else {})}))
        return self._people_call(lambda t: api.voice_groups(t, "POST", {"name": name, "members": members}))

    def delete_group(self, group_id: str) -> str | None:
        """Deletes an own group, or leaves someone else's."""
        return self._people_call(lambda t: api.voice_groups(t, "DELETE", {"id": group_id}))

    def set_dnd(self, on: bool) -> str | None:
        return self._people_call(lambda t: api.voice_me(t, {"dnd": bool(on)}))

    def block(self, profile_id: str, on: bool) -> str | None:
        if on:
            self.tick(profile_id, False)
        return self._people_call(lambda t: api.voice_me(t, {"block" if on else "unblock": str(profile_id)}))

    def _refresh_people(self, token: str) -> None:
        try:
            got = api.get_voice_people(token)
        except api.ApiError as e:
            self.people_error = e.message if e.status else "7Net cannot be reached"
            return
        with self._lock:
            self.people = {"me": got.get("me"), "dnd": bool(got.get("dnd")),
                           "people": [p for p in (got.get("people") or []) if isinstance(p, dict) and p.get("id")],
                           "groups": [g for g in (got.get("groups") or []) if isinstance(g, dict) and g.get("id")]}
            # Someone who blocked you or turned on Do not disturb is untucked.
            reach = {p["id"]: p.get("reachable", True) for p in self.people["people"]}
            self.ticked = [t for t in self.ticked if reach.get(t, False)]
        self.people_error = None
        self._people_at = time.time()

    def _note_callers(self, msg: dict) -> None:
        """Whoever talks in your inbox is the one a reply goes to."""
        me = self.people.get("me")
        for nid, st in (msg.get("nets") or {}).items():
            if not nid.startswith("direct:") or (me and nid != "direct:" + me):
                continue
            if not any(n.get("id") == nid and n.get("type") == "direct" for n in self.nets):
                continue
            ids = st.get("talking_ids") or {}
            if ids:
                pid, name = next(iter(ids.items()))
                fresh = not self.last_caller or self.last_caller["id"] != pid
                self.last_caller = {"id": pid, "name": name, "at": time.time()}
                if fresh and not self.ticked:
                    self._wake.set()     # join their inbox now, so a reply goes out at once

    def _start_engine(self) -> bool:
        if self._sock is not None and self._proc is not None and self._proc.poll() is None:
            return True
        self._stop_engine()
        secret = secrets.token_hex(16)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(30)
        port = listener.getsockname()[1]
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--voice-engine", str(port), secret]
        else:
            cmd = [sys.executable, "-m", "sevenhills_link", "--voice-engine", str(port), secret]
        flags = 0x08000000 if sys.platform == "win32" else 0    # CREATE_NO_WINDOW
        try:
            self._proc = subprocess.Popen(cmd, creationflags=flags, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            conn, _ = listener.accept()
            conn.settimeout(10)
            first = b""
            while not first.endswith(b"\n") and len(first) < 100:
                b = conn.recv(1)
                if not b:
                    break
                first += b
            if first.strip().decode(errors="replace") != secret:
                conn.close()
                raise OSError("the voice engine did not answer")
            conn.settimeout(None)
            self._sock = conn
        except (OSError, socket.timeout) as e:
            self.error = "Voice could not start: " + str(e)
            log.warning("voice: %s", self.error)
            self._stop_engine()
            return False
        finally:
            listener.close()
        self.error = None
        self._joined.clear()
        threading.Thread(target=self._reader, args=(conn,), name="voice-engine-reader", daemon=True).start()
        self._send_config()
        if self.deaf:
            self._send({"op": "deafen", "on": True})
        return True

    def _stop_engine(self) -> None:
        sock, self._sock = self._sock, None
        if sock:
            try:
                sock.sendall(b'{"op":"quit"}\n')
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        proc, self._proc = self._proc, None
        if proc:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._joined.clear()
        with self._lock:
            self.engine = {}

    def _reader(self, sock: socket.socket) -> None:
        buf = b""
        while True:
            try:
                chunk = sock.recv(65536)
            except OSError:
                chunk = b""
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                self._on_engine(msg)
        if self._sock is sock:
            # The engine went away by itself: start it again on the next round.
            self._sock = None
            self.error = "Voice stopped; starting it again"
            self._wake.set()

    def _on_engine(self, msg: dict) -> None:
        op = msg.get("op")
        if op in ("state", "hello"):
            with self._lock:
                if op == "hello":
                    self.engine = {"devices": msg.get("devices") or {}}
                else:
                    was = self.engine.get("nets") or {}
                    self.engine = msg
                    self._note_callers(msg)
                    for nid, st in (msg.get("nets") or {}).items():
                        if st.get("state") in ("failed", "disconnected") and (was.get(nid) or {}).get("state") != st.get("state"):
                            self._wake.set()
        elif op == "learned":
            b = msg.get("binding")
            with self._lock:
                key, self.learning = self.learning, None
                if key and b:
                    from .pttinput import same
                    clash = next((k for k, v in self.p["bind"].items() if k != key and same(v, b)), None)
                    if clash:
                        self.learn_error = f"{b.get('label')} is already the talk button for {self._label_of(clash)}"
                    else:
                        self.p["bind"][key] = b
                        self._save()
            self._send_bindings()
        elif op == "log":
            log.info("voice engine: %s", msg.get("text"))

    def _label_of(self, key: str) -> str:
        if key.startswith(PERSON):
            pid = key[len(PERSON):]
            return next((p.get("name") for p in self.people.get("people") or [] if p["id"] == pid), "someone")
        if key == "direct":
            return "Direct"
        if key in BY_KIND:
            return {"party": "Party", "event_squad": "Event squad", "command": "Command", "ship": "Ship"}[key]
        n = next((n for n in self.nets if n["id"] == key), None)
        return n["label"] if n else "another net"

    # ------------------------------------------------------------ the loop

    def _run(self) -> None:
        while not self._stop.is_set():
            wait = POLL_S
            try:
                wait = self._tick()
            except Exception as e:  # noqa: BLE001 - voice must never take the client down
                self.error = str(e)
                log.warning("voice: %s", e)
            self._wake.wait(wait)
            self._wake.clear()

    def _tick(self) -> float:
        token = self._token()
        if not self.p["on"] or not token or not available():
            self._stop_engine()
            with self._lock:
                self.nets = []
            return POLL_S
        try:
            got = api.get_voice_nets(token)
        except api.ApiError as e:
            self.error = "7Net: " + e.message if e.status else "7Net cannot be reached"
            if self._on_refused and e.code in ("unlinked", "expired", "unauthorized"):
                self._on_refused(e)
            return RETRY_S * 2
        with self._lock:
            self.server = {"enabled": bool(got.get("enabled")), "reason": got.get("reason"), "url": got.get("url")}
            self.nets = [n for n in (got.get("nets") or []) if isinstance(n, dict) and n.get("id")]
            d = got.get("direct") or {}
            self.direct = {"can_send": bool(d.get("can_send")), "dnd": bool(d.get("dnd"))}
        if self.server["enabled"] and time.time() - self._people_at > PEOPLE_S:
            self._refresh_people(token)
        if not self.server["enabled"]:
            self._stop_engine()
            self.error = None
            return POLL_S
        if not self._start_engine():
            return RETRY_S * 3
        self._send_bindings()
        now = time.time()
        soonest = POLL_S
        with self._lock:
            wanted = [n for n in self.nets if not (n.get("optional") and self.p["off"].get(n["id"]))]
            # Direct: a send-only room in each target's inbox, joined before the button is pressed.
            names = {p["id"]: p.get("name") for p in self.people.get("people") or []}
            for room in self._send_rooms():
                pid = room.split(":", 1)[1]
                wanted.append({"id": room, "type": "direct_send", "label": names.get(pid) or "Direct",
                               "version": (self._joined.get(room) or (None,))[0], "can_talk": True, "send": True})
            states = (self.engine.get("nets") or {})
        for n in wanted:
            nid = n["id"]
            have = self._joined.get(nid)
            st = (states.get(nid) or {}).get("state")
            broken = st in ("failed", "disconnected")
            stale = have is not None and now - have[2] > TOKEN_REFRESH_S and st != "connected"
            if have and have[0] == n.get("version") and have[1] == bool(n.get("can_talk")) and not broken and not stale:
                continue
            if broken and now - self._join_at.get(nid, 0) < RETRY_S:
                soonest = min(soonest, RETRY_S)
                continue
            try:
                t = api.get_voice_token(token, nid)
            except api.ApiError as e:
                if n.get("send"):
                    # A send room refused (Do not disturb, blocked, no Link): drop it until ticked again.
                    with self._lock:
                        self.send_errors[nid.split(":", 1)[1]] = e.message or "Cannot send"
                    self._send_bindings()
                    continue
                self.error = f"{n.get('label')}: {e.message}"
                soonest = min(soonest, RETRY_S * 2)
                continue
            self._join_at[nid] = now
            self._joined[nid] = (t.get("version"), bool(t.get("can_talk")), now)
            self._send({"op": "join", "net": nid, "url": t.get("url"), "token": t.get("token"), "key": t.get("key"),
                        "version": t.get("version"), "can_talk": bool(t.get("can_talk")), "force": broken,
                        "volume": self.p["volume"].get(bind_key(n), 1.0), "pan": self.p["pan"].get(bind_key(n), "both")})
        keep = {n["id"] for n in wanted}
        for nid in list(self._joined):
            if nid not in keep:
                self._joined.pop(nid, None)
                self._send({"op": "leave", "net": nid})
        self.error = None
        return soonest

    # ------------------------------------------------------------ for the window and the deck

    def status(self) -> dict:
        with self._lock:
            eng = self.engine
            states = eng.get("nets") or {}
            nets = []
            names = {p["id"]: p.get("name") for p in self.people.get("people") or []}
            sending = [states.get(r) or {} for r in self._send_rooms()]
            for n in self.nets:
                st = states.get(n["id"]) or {}
                b = self.p["bind"].get(bind_key(n))
                if n.get("type") == "direct":
                    # The inbox row carries the Direct talk button: it sends to the ticked people,
                    # or replies to the last caller.
                    tg = self.targets()
                    to = ", ".join(names.get(t) or (self.last_caller or {}).get("name") or "?" for t in tg)
                    n = {**n, "can_talk": bool(self.direct.get("can_send")),
                         "sub": ("To " + to) if self.ticked else ("Reply to " + to) if tg else "Tick people to send"}
                    st = {**st, "me": any(x.get("me") for x in sending)}
                nets.append({
                    **n,
                    "on": not (n.get("optional") and self.p["off"].get(n["id"])),
                    "bind_key": bind_key(n),
                    "binding": b.get("label") if isinstance(b, dict) else None,
                    "volume": self.p["volume"].get(bind_key(n), 1.0),
                    "pan": self.p["pan"].get(bind_key(n), "both"),
                    "state": st.get("state") or ("off" if n.get("optional") and self.p["off"].get(n["id"]) else "waiting"),
                    "people": st.get("people") or 0,
                    "talking": st.get("talking") or [],
                    "me": bool(st.get("me")),
                    "error": st.get("error"),
                })
            return {
                "available": available(),
                "on": bool(self.p["on"]),
                "running": self._sock is not None,
                "server": dict(self.server),
                "error": self.error,
                "level": eng.get("level") or 0,
                "deaf": self.deaf,
                "mic_error": eng.get("mic_error"),
                "out_error": eng.get("out_error"),
                "devices": eng.get("devices") or {"inputs": [], "outputs": []},
                "joysticks": eng.get("joysticks") or [],
                "input": self.p["input"], "output": self.p["output"], "noise": self.p["noise"], "click": self.p["click"],
                "release_ms": self.p["release_ms"], "voices": self.p["voices"], "hear_self": self.hear_self,
                "learning": self.learning, "learn_error": self.learn_error,
                "nets": nets,
                "direct": dict(self.direct),
                "people": self.people.get("people") or [],
                "groups": self.people.get("groups") or [],
                "dnd": bool(self.people.get("dnd") or self.direct.get("dnd")),
                "people_error": self.people_error,
                "ticked": list(self.ticked),
                "last_caller": dict(self.last_caller) if self.last_caller and time.time() - self.last_caller["at"] < CALLER_KEEP_S else None,
                "send_errors": dict(self.send_errors),
                "bindings": self.bindings_list(),
            }

    def deck_payload(self) -> dict:
        """The nets for the 7Hills Deck plugin's Voice page: one talk key per net."""
        s = self.status()
        return {
            "on": s["on"] and s["running"],
            "deaf": s["deaf"],
            "nets": [{k: n.get(k) for k in ("id", "type", "label", "tag", "color", "home", "can_talk", "me", "talking", "on",
                                            "pan", "state", "people", "sub")}
                     for n in s["nets"]],
        }
