"""Which stick is js1, js2 …: the game's numbers, live presses, nicknames and number locks.

The numbers are the game's own: the <options type="joystick" instance="N" Product="NAME {GUID}">
lines in actionmaps.xml, written when the game last closed. The game numbers the sticks at
start in the order Windows lists them, so a stick can come up with another number after a
reboot or a USB change. Link cannot choose the order; the game itself can swap two numbers
with the console command `pp_resortdevices joystick A B`. A locked stick that came up with
another number gets that command, ready to copy.

Live presses come from SDL (the same library the voice talk buttons use) while the Game tab is
open. A stick is matched to the game's number by its USB vendor and product id, which both the
game's GUID ("{80CC3344-0000-...}" = product 0x80CC, vendor 0x3344) and SDL give; by name when
the ids do not tell two sticks apart. SDL counts buttons from 0, the game from 1.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from . import actionmaps
from .paths import sub

# SDL axis index -> the game's axis name, in DirectInput order. Checked against real sticks
# before the editor trusts it for axes (Virpil: to test on Costas's PC).
SDL_AXES = ["x", "y", "z", "rotx", "roty", "rotz", "slider1", "slider2"]
HAT_DIRS = {1: "up", 2: "right", 4: "down", 8: "left"}
AXIS_MOVE = 16000          # of 32767: a deliberate move, not noise


def ids_from_guid(guid: str | None) -> tuple[int, int] | None:
    """(vendor, product) from the game's DirectInput product GUID."""
    m = re.match(r"^\{?([0-9A-Fa-f]{8})-0000-0000-0000-504944564944\}?$", guid or "")
    if not m:
        return None
    v = int(m.group(1), 16)
    return v & 0xFFFF, (v >> 16) & 0xFFFF


def ids_from_sdl_guid(guid: str | None) -> tuple[int, int] | None:
    """(vendor, product) from an SDL joystick GUID as 7Hills Link keeps it for talk buttons
    ("0300026144330000cc80000000000000", optionally "/serial"): little-endian 16-bit fields,
    vendor in bytes 4-5, product in bytes 8-9."""
    h = (guid or "").split("/", 1)[0].strip().lower()
    if len(h) != 32 or any(c not in "0123456789abcdef" for c in h):
        return None
    vendor = int(h[10:12] + h[8:10], 16)
    product = int(h[18:20] + h[16:18], 16)
    return (vendor, product) if vendor else None


def game_sticks(profile: actionmaps.Profile | None) -> list[dict]:
    if not profile:
        return []
    per: dict[int, int] = {}
    for b in profile.active:
        if b.kind == "joystick" and b.instance is not None:
            per[b.instance] = per.get(b.instance, 0) + 1
    out = []
    for d in profile.joysticks:
        ids = ids_from_guid(d.guid)
        out.append({"js": d.instance, "name": d.name, "guid": d.guid, "vendor": ids[0] if ids else None,
                    "product": ids[1] if ids else None, "bindings": per.get(d.instance, 0),
                    "virtual": "vjoy" in (d.name or "").lower()})
    return sorted(out, key=lambda s: s["js"])


def swap_commands(current: dict[str, int], locks: dict[str, int]) -> list[dict]:
    """The pp_resortdevices swaps that put every locked stick back on its number.
    current: device key -> js number now. locks: device key -> wanted js number."""
    pos = dict(current)                       # key -> number
    at = {n: k for k, n in pos.items()}       # number -> key
    out = []
    for key, want in sorted(locks.items(), key=lambda kv: kv[1]):
        have = pos.get(key)
        if have is None or have == want:
            continue
        other = at.get(want)
        out.append({"a": min(have, want), "b": max(have, want),
                    "command": f"pp_resortdevices joystick {min(have, want)} {max(have, want)}"})
        pos[key], at[want] = want, key
        if other is not None:
            pos[other], at[have] = have, other
        else:
            at.pop(have, None)
    return out


class Choices:
    """Nicknames and number locks, kept per stick (by GUID, else by name)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (sub("game") / "joysticks.json")
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        self.nicks: dict[str, str] = {str(k): str(v) for k, v in (d.get("nicks") or {}).items()}
        self.locks: dict[str, int] = {str(k): int(v) for k, v in (d.get("locks") or {}).items() if str(v).isdigit()}

    def _write(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"nicks": self.nicks, "locks": self.locks}), encoding="utf-8")
        tmp.replace(self.path)

    def set_nick(self, key: str, nick: str | None) -> None:
        nick = (nick or "").strip()[:24]
        if nick:
            self.nicks[key] = nick
        else:
            self.nicks.pop(key, None)
        self._write()

    def set_lock(self, key: str, js: int | None) -> None:
        if js:
            self.locks[key] = int(js)
        else:
            self.locks.pop(key, None)
        self._write()


def stick_key(s: dict) -> str:
    return (s.get("guid") or "name:" + (s.get("name") or "").lower()).upper()


class LiveSticks:
    """Reads the sticks through SDL while the Game tab is open. One thread; nothing runs when
    the tab is closed, so the voice engine has the sticks to itself."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.want = False
        self.thread: threading.Thread | None = None
        self.sticks: list[dict] = []          # attached: {sdl, name, vendor, product, buttons, axes, hats}
        self.last: dict | None = None         # {"sdl": i, "input": "button14", "at": t, "kind": "button"|"axis"|"hat"}
        self.events: list[dict] = []          # the last 64 of those, oldest first (0.34.2: first press wins)
        self.error: str | None = None
        self.learn_since = 0.0

    def _event(self, ev: dict) -> None:
        self.last = ev
        self.events.append(ev)
        del self.events[:-64]

    def first_since(self, since: float, kinds: set[str]) -> dict | None:
        """The first input after `since` of these kinds (the editor's listening window)."""
        return next((e for e in list(self.events) if e["at"] > since and e["kind"] in kinds), None)

    def watch(self, on: bool) -> None:
        with self.lock:
            self.want = bool(on)
            if on and (self.thread is None or not self.thread.is_alive()):
                self.thread = threading.Thread(target=self._run, name="game-sticks", daemon=True)
                self.thread.start()

    def _run(self) -> None:
        try:
            import sdl2dll  # type: ignore
            os.environ["PYSDL2_DLL_PATH"] = sdl2dll.get_dllpath()
            import sdl2  # type: ignore
        except Exception as e:  # noqa: BLE001 - not on Windows, or SDL missing
            self.error = f"Sticks cannot be read here ({type(e).__name__})"
            return
        s = sdl2
        s.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
        if s.SDL_InitSubSystem(s.SDL_INIT_JOYSTICK) != 0:
            self.error = (s.SDL_GetError() or b"").decode(errors="replace")
            return
        opened: dict[int, object] = {}
        prev: dict[int, tuple] = {}
        rest: dict[int, list[int]] = {}
        scan_at = 0.0
        try:
            while self.want:
                now = time.monotonic()
                if now - scan_at > 2:
                    scan_at = now
                    s.SDL_PumpEvents()
                    for iid, j in list(opened.items()):
                        if not s.SDL_JoystickGetAttached(j):
                            s.SDL_JoystickClose(j)
                            opened.pop(iid, None)
                            prev.pop(iid, None)
                            rest.pop(iid, None)
                    for i in range(s.SDL_NumJoysticks()):
                        iid = s.SDL_JoystickGetDeviceInstanceID(i)
                        if iid not in opened:
                            j = s.SDL_JoystickOpen(i)
                            if j:
                                opened[iid] = j
                    sticks = []
                    for iid, j in sorted(opened.items()):
                        sticks.append({"sdl": iid, "name": (s.SDL_JoystickName(j) or b"").decode(errors="replace"),
                                       "vendor": s.SDL_JoystickGetVendor(j), "product": s.SDL_JoystickGetProduct(j),
                                       "buttons": s.SDL_JoystickNumButtons(j), "axes": s.SDL_JoystickNumAxes(j),
                                       "hats": s.SDL_JoystickNumHats(j)})
                    self.sticks = sticks
                s.SDL_JoystickUpdate()
                for iid, j in opened.items():
                    nb, na, nh = s.SDL_JoystickNumButtons(j), s.SDL_JoystickNumAxes(j), s.SDL_JoystickNumHats(j)
                    buttons = tuple(s.SDL_JoystickGetButton(j, b) for b in range(nb))
                    hats = tuple(s.SDL_JoystickGetHat(j, h) for h in range(nh))
                    axes = [s.SDL_JoystickGetAxis(j, a) for a in range(na)]
                    old = prev.get(iid)
                    if old is not None:
                        for b, (was, now_on) in enumerate(zip(old[0], buttons)):
                            if now_on and not was:
                                self._event({"sdl": iid, "kind": "button", "input": f"button{b + 1}", "at": time.time()})
                        for h, (was, val) in enumerate(zip(old[1], hats)):
                            if val and val != was and val in HAT_DIRS:
                                self._event({"sdl": iid, "kind": "hat", "input": f"hat{h + 1}_{HAT_DIRS[val]}", "at": time.time()})
                    if iid not in rest:
                        rest[iid] = axes
                    else:
                        for a, v in enumerate(axes):
                            if a < len(rest[iid]) and abs(v - rest[iid][a]) > AXIS_MOVE and a < len(SDL_AXES):
                                self._event({"sdl": iid, "kind": "axis", "input": SDL_AXES[a], "at": time.time()})
                                rest[iid][a] = v
                    prev[iid] = (buttons, hats)
                time.sleep(0.02)
        finally:
            for j in opened.values():
                try:
                    s.SDL_JoystickClose(j)
                except Exception:  # noqa: BLE001
                    pass
            s.SDL_QuitSubSystem(s.SDL_INIT_JOYSTICK)


def match(live: list[dict], game: list[dict]) -> dict[int, int]:
    """SDL instance id -> game js number."""
    out: dict[int, int] = {}
    used: set[int] = set()
    for st in live:
        cands = [g for g in game if g["vendor"] == st.get("vendor") and g["product"] == st.get("product")
                 and g["vendor"] is not None and g["js"] not in used]
        if len(cands) > 1:
            named = [g for g in cands if (g["name"] or "").strip().lower() == (st.get("name") or "").strip().lower()]
            cands = named or cands[:1]
        if not cands:
            cands = [g for g in game if (g["name"] or "").strip().lower() == (st.get("name") or "").strip().lower()
                     and g["js"] not in used]
        if cands:
            out[st["sdl"]] = cands[0]["js"]
            used.add(cands[0]["js"])
    return out
