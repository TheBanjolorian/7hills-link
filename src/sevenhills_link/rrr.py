"""Repair, rearm, refuel: a reminder when you ask ATC to open the hangar (0.44.0).

The game logs the call itself, whatever button made it (Costas's LIVE logs, 2026-12-21):

    Added notification "Hangar Request Completed: " [n]
    Added notification "Joined hangar queue. " [n]

The same notice comes when you ask to land, so the ship decides: standing on the ground = you are
leaving, and the reminder names only what is short. In the air, or with nothing short, nothing is
said. Ammunition is not in the telemetry and is never mentioned.

What is short:
- fuel: hydrogen or quantum under FUEL_BELOW (quantum only when the ship reports any at all; it has
  read 0 for full tanks on some builds);
- hull: under HULL_BELOW;
- countermeasures: fewer than the most this ship has had since Link started (the game does not say
  how many it can hold).
"""

from __future__ import annotations

import re
import threading
import time

from .loadout import _ts

RE_CALL = re.compile(r'Added notification "Hangar Request Completed', re.I)
RE_QUEUE = re.compile(r'Added notification "Joined hangar queue', re.I)

FUEL_BELOW = 0.90
HULL_BELOW = 0.995
LINE_AGE_S = 20.0        # an older line is the log being read back, not a call made now
GRACE_S = 5.0            # the frame may come a moment after the line
SAY_AGAIN_S = 60.0
SHOW_S = 25.0            # how long Edge shows it

# One thing short -> its own line; more than one -> the short form.
LINES = {"refuel": "rrr_refuel", "repair": "rrr_repair", "rearm": "rrr_rearm"}


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _counts(frame: dict) -> dict[str, int]:
    out = {}
    for c in ((frame.get("weapons") or {}).get("countermeasures") or []):
        n = _num(c.get("amount")) if isinstance(c, dict) else None
        if n is not None:
            out[str(c.get("type"))] = int(n)
    return out


def needs(frame: dict | None, most: dict[str, int] | None = None) -> list[str] | None:
    """What the ship is short of, or None when you are not in a ship standing on the ground."""
    vs = ((frame or {}).get("vehicle") or {}).get("state") or {}
    flight = vs.get("flight") or {}
    if not vs or (flight.get("state") or {}).get("is_landed") is not True:
        return None
    inst = flight.get("instruments") or {}
    out = []
    hull = _num(vs.get("health"))
    if hull is not None and 0 < hull < HULL_BELOW:
        out.append("repair")
    if any(n < (most or {}).get(k, 0) for k, n in _counts(frame or {}).items()):
        out.append("rearm")
    hydrogen, quantum = _num(inst.get("hydrogen_fuel")), _num(inst.get("quantum_fuel"))
    if (hydrogen is not None and 0 < hydrogen < FUEL_BELOW) or (quantum is not None and 0 < quantum < FUEL_BELOW):
        out.append("refuel")
    return out


class Reminder:
    """`feed_line` gets every Game.log line, `feed` the newest frame a few times a second. `say` is
    asked with a callout key, and `shown()` is what the Edge page shows."""

    def __init__(self, say=lambda key: False, clock=time.time) -> None:
        self._say = say
        self._clock = clock
        self._lock = threading.Lock()
        self._called: float | None = None
        self._queued_at: float | None = None
        self._said_at = 0.0
        self._most: dict[str, dict[str, int]] = {}
        self._show: dict | None = None

    def on_new_log(self) -> None:
        with self._lock:
            self._called = self._queued_at = self._show = None

    @property
    def pending(self) -> bool:
        """A call was just made and waits for a frame."""
        return self._called is not None

    def feed_line(self, line: str) -> None:
        if "angar" not in line:
            return
        call, queue = RE_CALL.search(line), RE_QUEUE.search(line)
        ts = _ts(line)
        if not (call or queue) or ts is None or abs(self._clock() - ts) > LINE_AGE_S:
            return
        with self._lock:
            if call:
                self._called, self._queued_at = self._clock(), None
            else:
                self._queued_at = self._clock()

    def feed(self, frame: dict | None) -> list[str] | None:
        now = self._clock()
        vs = ((frame or {}).get("vehicle") or {}).get("state") or {}
        ship = str(vs.get("name") or "")
        with self._lock:
            if ship:
                most = self._most.setdefault(ship, {})
                for k, n in _counts(frame or {}).items():
                    most[k] = max(most.get(k, 0), n)
            if self._called is None:
                return None
            if now - self._called > GRACE_S:
                self._called = None
                return None
            short = needs(frame, self._most.get(ship))
            if short is None:
                return None            # not in a landed ship (yet)
            self._called = None
            if not short or now - self._said_at < SAY_AGAIN_S:
                return short
            self._said_at = now
            self._show = {"needs": short, "at": now}
        self._say(LINES[short[0]] if len(short) == 1 else "rrr_all")
        return short

    def shown(self) -> dict | None:
        """{needs, queue}: what Edge shows now, or None."""
        now = self._clock()
        with self._lock:
            show = self._show["needs"] if self._show and now - self._show["at"] < SHOW_S else None
            queue = self._queued_at is not None and now - self._queued_at < 600
        return {"needs": show or [], "queue": queue} if show or queue else None
