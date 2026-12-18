"""Assist: what 7Hills Link may press in the game for the member (0.38.0).

One thing so far: the helmet. When the member's oxygen is gone in air that cannot be breathed,
Link presses the game's helmet button once, so the helmet goes on.

The game has ONE helmet button for both on and off (the action `toggleEquipHelmet`) and its
telemetry does not say whether the helmet is worn. Link reads it from the oxygen instead, as
measured on PTU 5.0 (2026-12-18):
  * helmet on in vacuum: the oxygen stays at 1, for minutes;
  * helmet off: the oxygen is 0 in the same frame, and health falls about 6 a second;
  * the button pressed then: the oxygen was back after 3.2 s, about 24 health later.
So oxygen gone means the helmet is off, and that is the only time Link presses. It presses once
per event and never again until the oxygen has been back: a second press would take the helmet
off. Not tried: a helmet that is on with an empty oxygen tank (none could be produced).

Everything is off until the member switches it on (Assist tab): the main switch `assist` and
the helmet's own `assist_helmet`. Nothing here depends on the voice callouts being on.

What was pressed is kept on this PC only, in assist.json (the last 50), with what happened
after: "oxygen back after 3.2 s" or "oxygen still gone".
"""

from __future__ import annotations

import json
import threading
import time

from .paths import data_dir

HELMET_ACTION = "toggleEquipHelmet"
EMPTY = 0.005            # oxygen at or under this share is gone (callouts.EMPTY)
BACK = 0.5               # oxygen over this is back
GAP_QUIET_S = 3.0        # after frames without the player (respawn, move): learn, press nothing
GIVE_UP_S = 8.0          # no oxygen this long after the press: "oxygen still gone"
KEEP = 50


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    return float(v)


def _oxygen(frame: dict) -> float | None:
    g = ((frame.get("actor") or {}).get("vitals") or {}).get("oxygen")
    if not isinstance(g, dict):
        return None
    cur, mx = _num(g.get("current")), _num(g.get("max"))
    if cur is None or not mx or mx <= 0:
        return None
    return max(0.0, min(1.0, cur / mx))


def where(frame: dict) -> str:
    """'on foot', 'in EVA', 'pilot seat', 'in a seat': for the log line."""
    st = (frame.get("actor") or {}).get("state") or {}
    loco = str(st.get("locomotion") or "").upper()
    if "SEATED" in loco:
        return "pilot seat" if "PILOT" in str(st.get("crew_role") or "").upper() else "in a seat"
    return "in EVA" if "EVA" in loco else "on foot"


class Helmet:
    """When to press. feed() returns True in the one frame the button should be pressed."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.armed = False               # the oxygen has been there since the last gap
        self.gone = False                # the oxygen is gone now
        self.pressed_at: float | None = None   # pressed for the event that is on now
        self.valid_at: float | None = -1e9     # None while the game sends no player
        self.outcome: tuple[str, float] | None = None   # ("back" | "still_gone", seconds after the press), once

    def feed(self, frame: dict | None, now: float, allowed: bool) -> bool:
        self.outcome = None
        actor = (frame or {}).get("actor") or {}
        loco = str((actor.get("state") or {}).get("locomotion") or "").upper()
        if not frame or not any(x in loco for x in ("ON_FOOT", "EVA", "SEATED")):
            if frame is None:
                self.reset()
            else:
                self.valid_at = None     # empty frames: learn again when the player is back
            return False
        if self.valid_at is None:
            self.reset()
            self.valid_at = now
        ox = _oxygen(frame)
        if ox is None:
            return False
        env = actor.get("environment") if isinstance(actor.get("environment"), dict) else {}
        if ox > BACK:
            if self.gone and self.pressed_at is not None and self.pressed_at > 0:
                self.outcome = ("back", now - self.pressed_at)
            self.armed, self.gone, self.pressed_at = True, False, None
            return False
        if ox > EMPTY:
            return False
        if self.gone:
            if self.pressed_at is not None and self.pressed_at > 0 and now - self.pressed_at >= GIVE_UP_S:
                self.outcome = ("still_gone", now - self.pressed_at)
                self.pressed_at = -1.0   # said once; the event stays closed until the oxygen is back
            return False
        if not self.armed:
            return False                 # oxygen that starts at 0 (still loading) presses nothing
        self.gone = True
        if not allowed or now - self.valid_at < GAP_QUIET_S or env.get("breathable_atmosphere") is True:
            return False                 # the event is used up all the same: never a late press
        self.pressed_at = now
        return True


class Assist:
    def __init__(self, prefs, stream, on_press=None, folder=None, may=None) -> None:
        """`stream`: a function giving the game stream (or None); `on_press(now)` is told when the
        helmet button was pressed (the callouts say "Helmet on" when the oxygen comes back)."""
        self.prefs = prefs
        self._stream = stream
        self._on_press = on_press
        self._may = may or (lambda: True)      # 7Net's switch for this rank (/admin/link, 0.39.0)
        self.path = (folder or data_dir()) / "assist.json"
        self.helmet = Helmet()
        self._lock = threading.Lock()
        try:
            j = json.loads(self.path.read_text(encoding="utf-8"))
            self.log: list[dict] = [e for e in j.get("log", []) if isinstance(e, dict)][-KEEP:]
        except (OSError, ValueError, AttributeError):
            self.log = []

    # ------------------------------------------------------------ state
    def wants_frames(self) -> bool:
        return bool(self.prefs.get("assist") and self.prefs.get("assist_helmet") and self._may())

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps({"log": self.log[-KEEP:]}), encoding="utf-8")
        except OSError:
            pass

    def status(self) -> dict:
        s = self._stream()
        with self._lock:
            return {
                "on": bool(self.prefs.get("assist")),
                "helmet": bool(self.prefs.get("assist_helmet")),
                "may": bool(self._may()),
                "can_press": bool(s and s.can_trigger()),
                "log": [dict(e) for e in self.log[-10:]][::-1],
            }

    # ------------------------------------------------------------ one frame
    def feed(self, frame: dict | None, now: float | None = None) -> str | None:
        """One telemetry frame in. Returns the action pressed, or None."""
        now = time.time() if now is None else now
        s = self._stream()
        allowed = self.wants_frames() and bool(s and s.can_trigger())
        press = self.helmet.feed(frame, now, allowed)
        if self.helmet.outcome:
            kind, after = self.helmet.outcome
            with self._lock:
                last = next((e for e in reversed(self.log) if e.get("result") == "waiting"), None)
                if last:
                    last["result"] = "back" if kind == "back" else "still_gone"
                    last["after_s"] = round(after, 1)
                    self._save()
        if not press or not frame:
            return None
        env = (frame.get("actor") or {}).get("environment") or {}
        vit = (frame.get("actor") or {}).get("vitals") or {}
        pressure = _num(vit.get("pressure"))
        entry = {"at": round(now), "action": "helmet", "where": where(frame),
                 "no_pressure": pressure is not None and pressure < 0.5,
                 "unbreathable": env.get("breathable_atmosphere") is False}
        try:
            reply = s.trigger(HELMET_ACTION)
        except Exception as e:           # a press must never take the callouts down
            reply = {"ok": False, "status": "ERROR", "error": str(e)[:120]}
        if reply.get("ok"):
            entry["result"] = "waiting"
            if self._on_press:
                try:
                    self._on_press(now)
                except Exception:
                    pass
        else:
            entry["result"] = "refused"
            entry["status"] = str(reply.get("status") or "")[:40]
            self.helmet.pressed_at = -1.0    # nothing was pressed: no outcome to wait for
        with self._lock:
            self.log = (self.log + [entry])[-KEEP:]
            self._save()
        return HELMET_ACTION
