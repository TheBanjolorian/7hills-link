"""Chats and Dispatch in the client (0.20.0).

Chats: the same chats as Comms on the phone and the Crew tab of /edge. Party, Ship and Event
squad (7Net's /api/comms), own groups and friends (/api/friends), read and written with this
PC's key. The window shows them on the Voice tab; nothing is stored on this PC.

Dispatch: what Org Command has asked this member to help with (7Net's /api/dispatch/asks).
The Home view shows a prompt with Coming and Can't, and a tone plays when a new ask comes.
Because this client asks for them, 7Net sends the member no Discord DM on top.

Friends (0.22.0): listed online first with a bubble; a right-click on a friend has Mute, Hide from
and Block, and the members you blocked are listed last with Unblock. 7Net keeps all of it; a muted
friend comes with no unread count, which is what keeps the tone and the tab number quiet.

Presence (0.28.0, 7Net migration 235): the member's own status, the dot in the window's header: Online (auto),
Do not disturb (with a length), Hidden, Offline. 7Net keeps it and answers it as me_status with the
friend list; a friend's own status comes as status (online | dnd | offline) beside the online flag.

Both ask 7Net every 10 seconds; an open chat every 2 (halved in 0.23.0). Keys: a comms chat is its net id
('party:<id>'), a group 'group:<id>', a friend 'friend:<id>'.
"""
from __future__ import annotations

import logging
import threading
import time

from . import api

log = logging.getLogger(__name__)

LIST_S = 10.0
OPEN_S = 2.0
ASKS_S = 10.0
MAX_BODY = 2000
PRESENCE = ("auto", "dnd", "hidden", "offline")
LAMPS = ("voice", "online", "dnd", "offline")   # the status lamp (0.31.0): green, red, red with a bar, grey
DND_LENGTHS = ("1h", "4h", "tomorrow", "manual")


def chat_key(kind: str, chat_id: str) -> str:
    return chat_id if kind == "comms" else kind + ":" + chat_id


class Chats:
    def __init__(self, token=lambda: None, on_new=lambda: None, calls=api) -> None:
        self._token = token
        self._on_new = on_new
        self._api = calls
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.channels: list[dict] = []          # {"key", "kind", "id", "label", "sub", "unread"}; a friend also "online", "status", "muted", "hidden"
        self.me_status: str = "auto"            # own presence: auto | dnd | hidden | offline (7Net migration 235)
        self.me_until: str | None = None        # when a dnd ends, ISO, or None
        self.blocked: list[dict] = []           # {"id", "name", "friend"}: members this member blocked
        self.open: dict | None = None           # {"key", "kind", "id", "label"}
        self.messages: list[dict] = []
        self.loading = False
        self.error: str | None = None
        self.send_error: str | None = None
        self.notify = True                      # a tone on a new message; the member's choice
        self._seen_total: int | None = None
        self._next_list = 0.0
        self._next_open = 0.0
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="chats", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:      # a bad answer must not end the thread
                log.exception("chats")
            self._wake.wait(1.0)
            self._wake.clear()

    # ------------------------------------------------------------ polling
    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        token = self._token()
        if not token:
            with self._lock:
                self.channels, self.blocked, self.open, self.messages, self._seen_total = [], [], None, [], None
            return
        if now >= self._next_list:
            self._next_list = now + LIST_S
            self._load_list(token)
        with self._lock:
            cur = dict(self.open) if self.open else None
        if cur and now >= self._next_open:
            self._next_open = now + OPEN_S
            self._load_open(token, cur)

    def _load_list(self, token: str) -> None:
        out: list[dict] = []
        blocked: list[dict] | None = None
        err = None
        try:
            for c in self._api.get_chats(token).get("chats") or []:
                label = {"party": "Party", "ship": "Ship"}.get(c.get("type"), c.get("label") or "Chat")
                out.append({"key": c["id"], "kind": "comms", "id": c["id"], "label": label, "sub": c.get("sub") or "",
                            "unread": int(c.get("unread") or 0)})
        except api.ApiError as e:
            err = e.message
        except (KeyError, TypeError, ValueError):
            err = "Unexpected answer from 7Net."
        me_status, me_until = None, None
        try:
            f = self._api.get_friends(token)
            if f.get("me_status") in PRESENCE:
                me_status, me_until = f["me_status"], f.get("me_until")
            for g in f.get("groups") or []:
                out.append({"key": "group:" + g["id"], "kind": "group", "id": g["id"], "label": g.get("name") or "Group",
                            "sub": "Group", "unread": int(g.get("unread") or 0)})
            for p in f.get("friends") or []:
                out.append({"key": "friend:" + p["id"], "kind": "friend", "id": p["id"], "label": p.get("name") or "Friend",
                            "sub": "Friend", "unread": int(p.get("unread") or 0), "online": p.get("online") is True,
                            "status": p.get("status") if p.get("status") in ("online", "dnd", "offline") else ("online" if p.get("online") is True else "offline"),
                            # The status lamp (0.31.0, 7Net 2026-12-14): voice | online | dnd | offline, why, and the game.
                            "lamp": p.get("lamp") if p.get("lamp") in LAMPS else None,
                            "via": p.get("via") if p.get("via") in ("link", "comms", "web") else None,
                            "game": p.get("game") is True, "ship": p.get("ship") if isinstance(p.get("ship"), str) else None,
                            "muted": p.get("muted") is True, "hidden": p.get("show_me") is False})
            blocked = [{"id": b["id"], "name": b.get("name") or "Member", "friend": b.get("friend") is True}
                       for b in f.get("blocked") or []]
        except api.ApiError as e:
            if e.status != 403:        # 403: friends are not open to this rank; the other chats still work
                err = err or e.message
        except (KeyError, TypeError, ValueError):
            pass
        ring = False
        with self._lock:
            open_key = self.open["key"] if self.open else None
            for c in out:
                if c["key"] == open_key:
                    c["unread"] = 0            # it is on screen
            total = sum(c["unread"] for c in out)
            if self._seen_total is not None and total > self._seen_total:
                ring = True
            self._seen_total = total
            self.channels = out
            if blocked is not None:
                self.blocked = blocked
            if me_status is not None:
                self.me_status, self.me_until = me_status, me_until
            self.error = err
            if self.open and not any(c["key"] == open_key for c in out) and err is None:
                self.open, self.messages = None, []      # left the party, the ship or the group
        if ring and self.notify:
            try:
                self._on_new()
            except Exception:
                log.exception("chat tone")

    def _load_open(self, token: str, cur: dict) -> None:
        try:
            j = self._api.chat_messages(token, cur["kind"], cur["id"])
            msgs = [{"id": m.get("id"), "mine": bool(m.get("mine")), "from": m.get("from") or ("You" if m.get("mine") else cur["label"]),
                     "body": str(m.get("body") or ""), "at": m.get("at"),
                     # A shared spot or waypoint (7Net migration 205): the window opens it in the browser.
                     "share": str(m["share"]["id"]) if isinstance(m.get("share"), dict) and m["share"].get("id") else None}
                    for m in j.get("messages") or []]
            err = None
        except api.ApiError as e:
            msgs, err = None, e.message
        with self._lock:
            if not self.open or self.open["key"] != cur["key"]:
                return
            self.loading = False
            if msgs is not None:
                self.messages = msgs
            self.send_error = err if msgs is None else self.send_error

    # ------------------------------------------------------------ the window
    def open_chat(self, key: str) -> dict:
        with self._lock:
            c = next((c for c in self.channels if c["key"] == key), None)
            if not c:
                return {"error": "That chat is not open to you now."}
            self.open = {k: c[k] for k in ("key", "kind", "id", "label")}
            self.messages, self.loading, self.send_error = [], True, None
            c["unread"] = 0
            self._seen_total = sum(x["unread"] for x in self.channels)
            self._next_open = 0.0
        self._wake.set()
        return {"ok": True}

    def close_chat(self) -> None:
        with self._lock:
            self.open, self.messages, self.loading = None, [], False
            self._next_list = 0.0
        self._wake.set()

    def send(self, text: str) -> dict:
        body = str(text or "").strip()[:MAX_BODY]
        token = self._token()
        with self._lock:
            cur = dict(self.open) if self.open else None
        if not body:
            return {"error": "Write a message first."}
        if not (cur and token):
            return {"error": "Open a chat first."}
        try:
            self._api.chat_send(token, cur["kind"], cur["id"], body)
        except api.ApiError as e:
            with self._lock:
                self.send_error = e.message
            return {"error": e.message}
        with self._lock:
            self.send_error = None
            self._next_open = 0.0
        self._wake.set()
        return {"ok": True}

    FRIEND_ACTIONS = {"mute": {"muted": True}, "unmute": {"muted": False}, "hide": {"show_me": False}, "show": {"show_me": True},
                      "block": {"block": True}, "unblock": {"block": False}}

    def friend_set(self, friend_id: str, action: str) -> dict:
        """The menu on a friend: mute, unmute, hide, show, block, unblock. 7Net keeps it; the list is read again."""
        body = self.FRIEND_ACTIONS.get(action)
        token = self._token()
        if not body or not friend_id:
            return {"error": "Unknown choice."}
        if not token:
            return {"error": "Link this PC first."}
        try:
            self._api.friend_patch(token, friend_id, body)
        except api.ApiError as e:
            # 7Net before migration 206 takes this only from the website.
            return {"error": "7Net cannot do that from here yet." if e.status in (401, 404, 405) else e.message}
        with self._lock:
            if action == "block" and self.open and self.open["key"] == "friend:" + friend_id:
                self.open, self.messages, self.loading = None, [], False
        self._load_list(token)
        return {"ok": True}

    def set_presence(self, status: str, dnd: str | None = None) -> dict:
        """The status menu on the dot in the header. 7Net keeps it; the list is read again."""
        token = self._token()
        if status not in PRESENCE or (dnd and dnd not in DND_LENGTHS):
            return {"error": "Unknown choice."}
        if not token:
            return {"error": "Link this PC first."}
        try:
            got = self._api.set_presence(token, status, dnd if status == "dnd" else None)
        except api.ApiError as e:
            # 7Net before migration 235 has no /api/presence.
            return {"error": "7Net cannot do that from here yet." if e.status in (401, 404, 405) else e.message}
        with self._lock:
            self.me_status = got.get("status") if got.get("status") in PRESENCE else status
            self.me_until = got.get("until")
        self._load_list(token)
        return {"ok": True}

    def set_notify(self, on: bool) -> None:
        with self._lock:
            self.notify = bool(on)

    def status(self) -> dict:
        with self._lock:
            return {"channels": [dict(c) for c in self.channels], "blocked": [dict(b) for b in self.blocked], "open": dict(self.open) if self.open else None,
                    "messages": list(self.messages), "loading": self.loading, "error": self.error, "send_error": self.send_error,
                    "unread": sum(c["unread"] for c in self.channels), "notify": self.notify,
                    "me_status": self.me_status, "me_until": self.me_until}


class Dispatch:
    def __init__(self, token=lambda: None, on_ask=lambda: None, calls=api) -> None:
        self._token = token
        self._on_ask = on_ask
        self._api = calls
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.asks: list[dict] = []
        self.error: str | None = None
        self._rung: dict[str, int] = {}         # ask id -> ask_count it last rang for
        self._next = 0.0
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="dispatch", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("dispatch")
            self._wake.wait(1.0)
            self._wake.clear()

    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        token = self._token()
        if not token:
            with self._lock:
                self.asks, self._rung = [], {}
            return
        if now < self._next:
            return
        self._next = now + ASKS_S
        try:
            asks = [a for a in self._api.dispatch_asks(token).get("asks") or [] if isinstance(a, dict) and a.get("id") and a.get("sos_id")]
        except api.ApiError as e:
            # An older 7Net without the route answers 404: nothing to show, nothing to say.
            with self._lock:
                self.error = None if e.status in (404, 403) else e.message
            return
        ring = False
        with self._lock:
            for a in asks:
                count = int(a.get("ask_count") or 1)
                if a.get("status") == "asked" and self._rung.get(a["id"], 0) < count:
                    ring = True
                self._rung[a["id"]] = max(count, self._rung.get(a["id"], 0))
            self._rung = {k: v for k, v in self._rung.items() if any(a["id"] == k for a in asks)}
            self.asks, self.error = asks, None
        if ring:
            try:
                self._on_ask()
            except Exception:
                log.exception("dispatch tone")

    def answer(self, sos_id: str, answer: str) -> dict:
        token = self._token()
        if answer not in ("coming", "cant") or not token:
            return {"error": "Answer Coming or Can't."}
        try:
            self._api.dispatch_answer(token, str(sos_id), answer)
        except api.ApiError as e:
            return {"error": e.message}
        with self._lock:
            for a in self.asks:
                if a.get("sos_id") == sos_id:
                    a["status"] = answer
            self._next = 0.0
        self._wake.set()
        return {"ok": True}

    def status(self) -> dict:
        with self._lock:
            return {"asks": [dict(a) for a in self.asks], "error": self.error}
