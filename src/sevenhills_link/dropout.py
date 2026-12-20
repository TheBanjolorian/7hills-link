"""Auto drop-out: Link leaves quantum travel for the member at a snare spot (0.40.0).

A quantum snare has to stop inside the last stretch of a route (7Net's Snare Planner gives the
distance). The member picks the route on 7Net, on the Snare tab of the Edge screen or of /live
opened in Link, and arms ONE jump there. While that jump is flown, Link reads how far is left from
the game's telemetry and presses the game's quantum button once when the ship is inside the
stretch.

Two switches, by Costas's decision (2026-12-20):
  * the standing one, on the front of Link ("Auto drop-out", pref `assist_dropout`): on means Link
    may press. It stays as the member leaves it;
  * the arming, from 7Net, for one jump: it is gone after the press, when the member leaves
    quantum without it, when it is cancelled, or ARM_TTL_S after it was set.

When it presses: the ship is travelling, the game names a destination that is the route's, the
distance left is known and at or under the limit less MARGIN (so a press that lands a moment late
is still inside). It never presses for a jump without a destination or toward another place.

The button (`v_toggle_qdrive_engagement`) is a toggle and the game answers OK whether or not it
did anything, so Link reads the quantum state back: travelling ended within CONFIRM_S is "out",
otherwise "still travelling", said once. It never presses twice for one arming.
NOT TRIED IN THE GAME when this was written: that the button ends a jump that is under way.

What was pressed is kept on this PC only, in dropout.json (the last 20).
"""

from __future__ import annotations

import json
import re
import threading
import time

from .paths import data_dir

ACTION = "v_toggle_qdrive_engagement"
MARGIN = 0.03            # press this share inside the limit
ARM_TTL_S = 600.0        # an arming nobody used is dropped after ten minutes
CONFIRM_S = 2.0          # still travelling this long after the press: it did not take
KEEP = 20


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    return float(v)


def _key(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def same_destination(game_name, route_to) -> bool | None:
    """Does the destination the game names mean the route's. The game's name can be longer or
    shorter than the star map's, so either may contain the other. None: the game named none."""
    a, b = _key(game_name), _key(route_to)
    if not a:
        return None
    if not b:
        return False
    return a == b or a in b or b in a


def quantum(frame: dict | None) -> dict | None:
    """The quantum drive of the ship in the frame: {travelling, destination, distance_m}."""
    vs = ((frame or {}).get("vehicle") or {}).get("state")
    q = vs.get("quantum_travel") if isinstance(vs, dict) else None
    if not isinstance(q, dict):
        return None
    dest = q.get("destination") if isinstance(q.get("destination"), dict) else {}
    dist = _num(q.get("remaining_distance_m"))
    return {
        "travelling": "TRAVELING" in str(q.get("state") or "").upper(),
        "destination": str(dest.get("display_name") or dest.get("id") or "") or None,
        "distance_m": dist if dist is not None and 0 <= dist < 1e15 else None,
    }


class DropOut:
    def __init__(self, prefs, stream, may=None, folder=None) -> None:
        """`stream`: a function giving the game stream (or None); `may()`: 7Net's switch for this rank."""
        self.prefs = prefs
        self._stream = stream
        self._may = may or (lambda: True)
        self.path = (folder or data_dir()) / "dropout.json"
        self._lock = threading.Lock()
        self.armed: dict | None = None        # {"to", "from", "limit_m", "at"}
        self.pressed_at: float | None = None  # the press this arming made; waiting for the read-back
        self.seen_travel = False              # the armed jump has been under way
        self.note: str | None = None          # why it is not pressing now: "no_destination" | "other_destination"
        self.last: dict | None = None         # what the last arming came to, for the page
        try:
            j = json.loads(self.path.read_text(encoding="utf-8"))
            self.log: list[dict] = [e for e in j.get("log", []) if isinstance(e, dict)][-KEEP:]
        except (OSError, ValueError, AttributeError):
            self.log = []

    # ------------------------------------------------------------ state
    def on(self) -> bool:
        return bool(self.prefs.get("assist_dropout")) and bool(self._may())

    def wants_frames(self) -> bool:
        return self.armed is not None

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps({"log": self.log[-KEEP:]}), encoding="utf-8")
        except OSError:
            pass

    def status(self) -> dict:
        s = self._stream()
        with self._lock:
            a = self.armed
            return {
                "on": bool(self.prefs.get("assist_dropout")),
                "may": bool(self._may()),
                "can_press": bool(s and s.can_trigger()),
                "armed": None if not a else {"to": a["to"], "from": a.get("from"), "limit_m": a["limit_m"],
                                             "left_s": max(0, round(ARM_TTL_S - (time.time() - a["at"])))},
                "pressing": self.pressed_at is not None,
                "note": self.note,
                "last": dict(self.last) if self.last else None,
                "log": [dict(e) for e in self.log[-5:]][::-1],
            }

    def arm(self, to, limit_m, origin=None, now: float | None = None) -> dict:
        """One jump toward `to`: press at `limit_m` metres left (less the margin)."""
        now = time.time() if now is None else now
        name = str(to or "").strip()[:80]
        limit = _num(limit_m)
        if not self.on():
            return {"ok": False, "error": "Auto drop-out is off in 7Hills Link" if self._may() else "Not available for your rank"}
        if not name or limit is None or not (1000 <= limit < 1e15):
            return {"ok": False, "error": "A route with a stop distance is needed"}
        s = self._stream()
        if not (s and s.can_trigger()):
            return {"ok": False, "error": "The game does not take actions from Link now"}
        with self._lock:
            self.armed = {"to": name, "from": str(origin or "").strip()[:80] or None, "limit_m": limit, "at": now}
            self.pressed_at, self.seen_travel, self.note, self.last = None, False, None, None
        return {"ok": True}

    def cancel(self, why: str = "cancelled") -> dict:
        with self._lock:
            if self.armed and self.pressed_at is None:
                self.last = {"result": why, "to": self.armed["to"]}
            self.armed, self.pressed_at, self.seen_travel, self.note = None, None, False, None
        return {"ok": True}

    def _done(self, entry: dict) -> None:
        with self._lock:
            self.last = {k: entry.get(k) for k in ("result", "to", "at_m", "after_s", "status") if entry.get(k) is not None}
            self.log = (self.log + [entry])[-KEEP:]
            self._save()
            self.armed, self.pressed_at, self.seen_travel, self.note = None, None, False, None

    # ------------------------------------------------------------ one frame
    def feed(self, frame: dict | None, now: float | None = None) -> str | None:
        """One telemetry frame in. Returns the action pressed, or None."""
        a = self.armed
        if a is None:
            return None
        now = time.time() if now is None else now
        q = quantum(frame)
        travelling = bool(q and q["travelling"])

        if self.pressed_at is not None:
            # Read back: the press is good when the ship is no longer travelling.
            if frame is not None and not travelling:
                self._done({**self._entry, "result": "out", "after_s": round(now - self.pressed_at, 1)})
            elif now - self.pressed_at >= CONFIRM_S:
                self._done({**self._entry, "result": "still_travelling", "after_s": round(now - self.pressed_at, 1)})
            return None

        if now - a["at"] > ARM_TTL_S:
            self.cancel("expired")
            return None
        if frame is None or q is None:
            return None                    # no game, or a build without the quantum drive: wait
        if not travelling:
            if self.seen_travel:
                self.cancel("left_quantum")   # the member left quantum without Link
            return None
        self.seen_travel = True
        same = same_destination(q["destination"], a["to"])
        if same is None:
            self.note = "no_destination"
            return None
        if same is False:
            self.note = "other_destination"
            return None
        self.note = None
        dist = q["distance_m"]
        if dist is None or dist > a["limit_m"] * (1 - MARGIN):
            return None
        s = self._stream()
        if not (self.on() and s and s.can_trigger()):
            return None
        self._entry = {"at": round(now), "to": a["to"], "from": a.get("from"), "limit_m": round(a["limit_m"]), "at_m": round(dist)}
        try:
            reply = s.trigger(ACTION)
        except Exception as e:           # a press must never take the callouts down
            reply = {"ok": False, "status": "ERROR", "error": str(e)[:120]}
        if not reply.get("ok"):
            self._done({**self._entry, "result": "refused", "status": str(reply.get("status") or "")[:40]})
            return None
        self.pressed_at = now
        return ACTION
