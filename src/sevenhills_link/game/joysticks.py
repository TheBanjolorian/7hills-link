"""Which stick is js1, js2 …: the game's numbers, live presses, nicknames and number locks.

The numbers are the game's own: the <options type="joystick" instance="N" Product="NAME {GUID}">
lines in actionmaps.xml, written when the game last closed. The game numbers the sticks at
start in the order Windows lists them, so a stick can come up with another number after a
reboot or a USB change. Link cannot choose the order; the game itself can swap two numbers
with the console command `pp_resortdevices joystick A B`. A locked stick that came up with
another number gets that command, ready to copy.

Live presses (0.35.0) come from DirectInput, read shared (dinput.py), the same API the game
reads: its product GUID is the one in actionmaps.xml and its axes have the game's names. A stick
is matched to the game's number by that GUID, in DirectInput's order when two sticks share it.
Elsewhere than Windows, or when DirectInput fails, SDL reads them as before 0.35 (matched by the
USB vendor and product id in the GUID, "{80CC3344-0000-...}" = product 0x80CC, vendor 0x3344;
SDL names the axes in its own order, which is not always the game's).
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

# SDL axis index -> an axis name. SDL counts only the axes a device has, so this is the game's
# name only when the device has all of them in this order (a panel's two sliders come out as x
# and y). Used only when DirectInput cannot be (dinput.py has the game's names).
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


# A button's place on Link's drawing (ui/joysticks.js) -> the number the stick sends for it: "17", "K3", "S1".
_NUMBERS_KEY = re.compile(r"^(?:[1-9]\d{0,2}|[A-Z]{1,2}\d?)$")


def clean_numbers(v) -> dict | None:
    """What the bindings window learned about a stick whose buttons count another way than its drawing
    (0.48.0): {"as": "plain" | "newer", "own": {place: number}}, or None when it is nothing."""
    if not isinstance(v, dict) or v.get("as") not in ("plain", "newer"):
        return None
    own = {str(a): str(b) for a, b in (v.get("own") or {}).items()} if isinstance(v.get("own") or {}, dict) else {}
    own = {a: b for a, b in own.items() if a != b and _NUMBERS_KEY.match(a) and _NUMBERS_KEY.match(b)}
    return {"as": v["as"], "own": dict(list(own.items())[:200])}


def clean_order(v) -> list[str]:
    """The order the member has put the joysticks in on the page (0.59.0): each one's key, with "#2" after the second
    of two that are alike. [] when there is none. Only for show: the game's numbers are the game's."""
    return list(dict.fromkeys(x for x in v if isinstance(x, str) and 0 < len(x) <= 200))[:50] if isinstance(v, list) else []


class Choices:
    """Nicknames, number locks, how the buttons are numbered (per stick, by GUID, else by name) and the order they are shown in."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (sub("game") / "joysticks.json")
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        self.nicks: dict[str, str] = {str(k): str(v) for k, v in (d.get("nicks") or {}).items()}
        self.locks: dict[str, int] = {str(k): int(v) for k, v in (d.get("locks") or {}).items() if str(v).isdigit()}
        self.numbers: dict[str, dict] = {str(k): n for k, v in (d.get("numbers") or {}).items() if (n := clean_numbers(v))}
        self.order: list[str] = clean_order(d.get("order"))

    def _write(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"nicks": self.nicks, "locks": self.locks, "numbers": self.numbers,
                                   "order": self.order}), encoding="utf-8")
        tmp.replace(self.path)

    def set_numbers(self, key: str, numbers: dict | None) -> None:
        got = clean_numbers(numbers)
        if got:
            self.numbers[key] = got
        else:
            self.numbers.pop(key, None)
        self._write()

    def set_order(self, order: list | None) -> None:
        self.order = clean_order(order)
        self._write()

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
    """Reads the sticks while Assist shows the bindings, and (0.35.0) a few times a second while the
    game runs when a limiter lever is bound, for the limiter check. DirectInput, shared; SDL only
    while the tab is open and DirectInput cannot be used, as SDL takes each stick exclusively.
    One thread."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.want = False                     # somebody looks (watchers): every 20 ms
        self.watchers: set[str] = set()       # who does: Assist, the bindings window, "Press and see" (0.48.0)
        self.slow = False                     # the game runs and a limiter needs watching: 4 a second
        self.thread: threading.Thread | None = None
        self.sticks: list[dict] = []          # {dev, name, guid, vendor, product, buttons, axes, hats, via}
        self.axes: dict = {}                  # dev -> {axis name: -1.0 .. 1.0} now
        self.reach: dict = {}                 # dev -> {axis name: [lowest, highest]} since somebody began to look
        self.held: dict = {}                  # dev -> inputs held now ("button14", "hat1_up")
        self.last: dict | None = None         # {"dev": d, "input": "button14", "at": t, "kind": "button"|"axis"|"hat"}
        self.events: list[dict] = []          # the last 64 of those, oldest first (0.34.2: first press wins)
        self.error: str | None = None
        self.via: str | None = None           # "dinput" or "sdl"
        self.dinput_error: str | None = None
        self.learn_since = 0.0

    def _event(self, ev: dict) -> None:
        self.last = ev
        self.events.append(ev)
        del self.events[:-64]

    def first_since(self, since: float, kinds: set[str]) -> dict | None:
        """The first input after `since` of these kinds (a new binding waits for one press)."""
        return next((e for e in list(self.events) if e["at"] > since and e["kind"] in kinds), None)

    def active(self) -> bool:
        return self.want or self.slow

    def watch(self, on: bool, who: str = "game") -> None:
        """Counted per caller (0.48.0): leaving Assist must not stop the bindings window from hearing
        the sticks, nor the other way round."""
        with self.lock:
            if on and not self.watchers:
                self.reach = {}
            (self.watchers.add if on else self.watchers.discard)(who)
            self.want = bool(self.watchers)
            self._ensure()

    def axes_of(self, dev) -> dict:
        """One joystick's axes for the drawing (0.53.0): {"now": {"x": -0.12}, "reach": {"x": [-1.0, 0.86]}}. Nothing when
        the sticks are read the old way: SDL does not name an axis as the game does."""
        if not self.want or self.via != "dinput" or dev not in self.axes:
            return {}
        return {"now": {a: round(v, 3) for a, v in self.axes[dev].items()},
                "reach": {a: [round(lo, 2), round(hi, 2)] for a, (lo, hi) in dict(self.reach.get(dev) or {}).items()}}

    def _reached(self, axes: dict) -> None:
        """How far every axis has been: a lever that does not go all the way shows by it."""
        for dev, now in axes.items():
            seen = self.reach.setdefault(dev, {})
            for a, v in now.items():
                was = seen.get(a)
                seen[a] = [min(was[0], v), max(was[1], v)] if was else [v, v]

    def stop(self) -> None:
        with self.lock:
            self.watchers.clear()
            self.want = self.slow = False

    def watch_slow(self, on: bool) -> None:
        with self.lock:
            self.slow = bool(on)
            self._ensure()

    def _ensure(self) -> None:
        if (self.want or self.slow) and (self.thread is None or not self.thread.is_alive()):
            self.thread = threading.Thread(target=self._run, name="game-sticks", daemon=True)
            self.thread.start()

    def _run(self) -> None:
        from ..pttinput import prefer_sdl
        reader = None
        if prefer_sdl():
            self.dinput_error = "SDL chosen in Settings"
        else:
            try:
                from . import dinput
                reader = dinput.Reader()
            except Exception as e:  # noqa: BLE001 - not Windows, or no DirectInput: SDL while the tab is open
                self.dinput_error = f"{type(e).__name__}: {e}"[:160]
        if reader is not None:
            self.via, self.error, self.dinput_error = "dinput", None, None
            try:
                self._run_dinput(reader)
            except Exception as e:  # noqa: BLE001
                self.error = f"Sticks cannot be read ({type(e).__name__})"
            finally:
                reader.close()
            return
        if self.want:
            self.via = "sdl"
            self._run_sdl()

    def _run_dinput(self, reader) -> None:
        from . import dinput
        rescan = getattr(reader, "rescan", None) or dinput.Rescan(dinput.hid_signature)
        while self.want or self.slow:
            # Only when the list of devices can have changed (0.36.1, dinput.Rescan), not every 2 s.
            if rescan.due():
                reader.scan()
                self.sticks = [dinput.describe(reader.devices[k]) for k in reader.order if not reader.devices[k].xinput]
            reader.pump()
            axes, held = {}, {}
            for k in list(reader.order):
                d = reader.devices.get(k)
                if d is None or d.xinput:
                    continue
                st = d.read()
                if st is None:
                    rescan.lost()
                    continue
                for kind, inp in d.tracker.feed(*st):
                    self._event({"dev": k, "kind": kind, "input": inp, "at": time.time()})
                axes[k] = {a: v for a, v in zip(dinput.AXES, st[0]) if v is not None}
                held[k] = [f"button{i + 1}" for i, b in enumerate(st[2]) if b] + \
                          [f"hat{i + 1}_{h}" for i, h in enumerate(st[1]) if h]
            self.axes, self.held = axes, held
            if self.want:
                self._reached(axes)
            time.sleep(0.02 if self.want else 0.25)

    def _run_sdl(self) -> None:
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
                        sticks.append({"dev": iid, "name": (s.SDL_JoystickName(j) or b"").decode(errors="replace"),
                                       "guid": None, "vendor": s.SDL_JoystickGetVendor(j),
                                       "product": s.SDL_JoystickGetProduct(j),
                                       "buttons": s.SDL_JoystickNumButtons(j), "hats": s.SDL_JoystickNumHats(j),
                                       "axes": SDL_AXES[:max(0, min(len(SDL_AXES), s.SDL_JoystickNumAxes(j)))],
                                       "via": "sdl"})
                    self.sticks = sticks
                s.SDL_JoystickUpdate()
                axes_now = {}
                for iid, j in opened.items():
                    nb, na, nh = s.SDL_JoystickNumButtons(j), s.SDL_JoystickNumAxes(j), s.SDL_JoystickNumHats(j)
                    buttons = tuple(s.SDL_JoystickGetButton(j, b) for b in range(nb))
                    hats = tuple(s.SDL_JoystickGetHat(j, h) for h in range(nh))
                    axes = [s.SDL_JoystickGetAxis(j, a) for a in range(na)]
                    axes_now[iid] = {SDL_AXES[a]: max(-1.0, min(1.0, v / 32767)) for a, v in enumerate(axes) if a < len(SDL_AXES)}
                    old = prev.get(iid)
                    if old is not None:
                        for b, (was, now_on) in enumerate(zip(old[0], buttons)):
                            if now_on and not was:
                                self._event({"dev": iid, "kind": "button", "input": f"button{b + 1}", "at": time.time()})
                        for h, (was, val) in enumerate(zip(old[1], hats)):
                            if val and val != was and val in HAT_DIRS:
                                self._event({"dev": iid, "kind": "hat", "input": f"hat{h + 1}_{HAT_DIRS[val]}", "at": time.time()})
                    if iid not in rest:
                        rest[iid] = axes
                    else:
                        for a, v in enumerate(axes):
                            if a < len(rest[iid]) and abs(v - rest[iid][a]) > AXIS_MOVE and a < len(SDL_AXES):
                                self._event({"dev": iid, "kind": "axis", "input": SDL_AXES[a], "at": time.time()})
                                rest[iid][a] = v
                    prev[iid] = (buttons, hats)
                self.axes = axes_now
                time.sleep(0.02)
        finally:
            for j in opened.values():
                try:
                    s.SDL_JoystickClose(j)
                except Exception:  # noqa: BLE001
                    pass
            s.SDL_QuitSubSystem(s.SDL_INIT_JOYSTICK)


def match(live: list[dict], game: list[dict]) -> dict:
    """Device id -> game js number. DirectInput gives the game's own product GUID; two sticks with
    the same GUID go by DirectInput's order, which is the order the game numbers them in."""
    out: dict = {}
    used: set[int] = set()
    for st in live:
        g_id = (st.get("guid") or "").strip("{}").upper()
        cands = [g for g in game if g_id and (g.get("guid") or "").strip("{}").upper() == g_id and g["js"] not in used]
        if not cands:
            cands = [g for g in game if g["vendor"] == st.get("vendor") and g["product"] == st.get("product")
                     and g["vendor"] is not None and g["js"] not in used]
        if len(cands) > 1:
            named = [g for g in cands if (g["name"] or "").strip().lower() == (st.get("name") or "").strip().lower()]
            cands = named or cands[:1]
        if not cands:
            cands = [g for g in game if (g["name"] or "").strip().lower() == (st.get("name") or "").strip().lower()
                     and g["js"] not in used]
        if cands:
            out[st["dev"]] = cands[0]["js"]
            used.add(cands[0]["js"])
    return out
