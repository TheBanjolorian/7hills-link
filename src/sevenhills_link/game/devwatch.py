"""Which game controllers are plugged in right now, without opening them (0.34.2).

winmm's joyGetDevCaps and joyGetPosEx, read only: nothing is acquired, nothing is exclusive, so
the game and Joystick Gremlin are never in the way. Used while the game runs to tell the player
that a stick dropped off USB (Edge, a tone, the tray). Elsewhere than Windows it sees nothing.
"""

from __future__ import annotations

import ctypes
import sys

IS_WINDOWS = sys.platform == "win32"


def present() -> set[tuple[int, int]] | None:
    """(vendor, product) of every controller Windows reports as plugged in; None when it cannot
    be told (not Windows, winmm missing)."""
    if not IS_WINDOWS:
        return None
    try:
        from ..pttinput import _JOYCAPSW, _JOYINFOEX, JOY_RETURNBUTTONS, MAX_JOY
        winmm = ctypes.windll.winmm
    except Exception:  # noqa: BLE001
        return None
    out: set[tuple[int, int]] = set()
    for dev in range(MAX_JOY):
        info = _JOYINFOEX()
        info.dwSize = ctypes.sizeof(_JOYINFOEX)
        info.dwFlags = JOY_RETURNBUTTONS
        try:
            if winmm.joyGetPosEx(dev, ctypes.byref(info)) != 0:
                continue
            caps = _JOYCAPSW()
            if winmm.joyGetDevCapsW(dev, ctypes.byref(caps), ctypes.sizeof(_JOYCAPSW)) != 0:
                continue
        except Exception:  # noqa: BLE001
            continue
        out.add((int(caps.wMid), int(caps.wPid)))
    return out


class LostSticks:
    """Remembers what was plugged in when the game started and reports what went away since.
    feed() once every couple of seconds while the game runs; reset() when it closes. A stick
    counts as gone only when two looks in a row miss it, so one failed read is no alarm."""

    MISSES = 2

    def __init__(self) -> None:
        self.start: set[tuple[int, int]] | None = None
        self.lost: dict[tuple[int, int], float] = {}      # (vendor, product) -> when it went
        self.miss: dict[tuple[int, int], int] = {}        # looks in a row that missed it

    def reset(self) -> None:
        self.start = None
        self.lost = {}
        self.miss = {}

    def feed(self, now_present: set[tuple[int, int]] | None, now: float) -> tuple[list, list]:
        """Returns (newly lost, back again) as lists of (vendor, product)."""
        if now_present is None:
            return [], []
        if self.start is None:
            self.start = set(now_present)
            return [], []
        for d in self.start:
            self.miss[d] = 0 if d in now_present else self.miss.get(d, 0) + 1
        gone = [d for d in self.start if self.miss.get(d, 0) >= self.MISSES and d not in self.lost]
        back = [d for d in list(self.lost) if d in now_present]
        for d in gone:
            self.lost[d] = now
        for d in back:
            self.lost.pop(d, None)
        return gone, back
