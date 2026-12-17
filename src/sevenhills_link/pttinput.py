"""Talk buttons for voice: keyboard keys, mouse side buttons and joystick buttons (Windows).

Only reads whether a button is held. Nothing is sent to the game and nothing is pressed,
so the same button keeps working in the game (an approved exception to "no joystick
features in Link", 2026-12-07: buttons are read, never written).

A binding is a small dict, kept in voice.json:

  {"kind": "key", "vk": 120, "label": "F9"}
  {"kind": "joy", "dev": 0, "button": 14, "label": "Joy1 B14", "name": "VPC Stick MT-50CM3"}
  {"kind": "combo", "parts": [<key or joy>, ...], "label": "LCtrl+F9"}   (2-3 parts, 0.16.1)

Keys and mouse buttons: GetAsyncKeyState. Joysticks (0.35.0): DirectInput, read shared
(game/dinput.py), the same API and the same order the game uses, and nothing taken
exclusively. SDL2 (0.16.2 to 0.34) is the fallback: when DirectInput cannot be used, or with
the setting "sticks_sdl" (Settings → Voice). A joystick binding is kept by the device, not its
order:

  {"kind": "joy", "id": "di:{<instance GUID>}", "button": 47, "label": "Joy2 B47", "name": "VPC Throttle",
   "vid": 13124, "pid": 404}
  {"kind": "joy", "id": "<SDL guid>/<serial>", ...}          (0.16.2 to 0.34; SDL's GUID)

Either kind of id is found by either reader: through the USB vendor and product id (in SDL's
GUID, in DirectInput's product GUID, or "vid"/"pid"), and the device's name when two match.
Bindings from 0.16.0/0.16.1 ("dev": winmm number, first 32 buttons) still work through winmm.
Elsewhere than Windows nothing is held; the Stream Deck still works.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time

IS_WINDOWS = sys.platform == "win32"

# Left and right mouse buttons are never bindings: the click on "Set" would bind itself.
_SKIP_VK = {0x01, 0x02}
# Modifier keys report both the generic and the left/right code; bind the specific one.
_GENERIC_VK = {0x10, 0x11, 0x12}

_NAMES = {
    0x04: "Mouse 3", 0x05: "Mouse 4", 0x06: "Mouse 5", 0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter",
    0x13: "Pause", 0x14: "Caps Lock", 0x1B: "Esc", 0x20: "Space", 0x21: "Page Up", 0x22: "Page Down",
    0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down", 0x2D: "Insert",
    0x2E: "Delete", 0x5B: "Left Win", 0x5C: "Right Win", 0x60: "Num 0", 0x61: "Num 1", 0x62: "Num 2",
    0x63: "Num 3", 0x64: "Num 4", 0x65: "Num 5", 0x66: "Num 6", 0x67: "Num 7", 0x68: "Num 8", 0x69: "Num 9",
    0x6A: "Num *", 0x6B: "Num +", 0x6D: "Num -", 0x6E: "Num .", 0x6F: "Num /", 0x90: "Num Lock",
    0x91: "Scroll Lock", 0xA0: "Left Shift", 0xA1: "Right Shift", 0xA2: "Left Ctrl", 0xA3: "Right Ctrl",
    0xA4: "Left Alt", 0xA5: "Right Alt",
}


def key_label(vk: int) -> str:
    if vk in _NAMES:
        return _NAMES[vk]
    if 0x70 <= vk <= 0x87:
        return "F" + str(vk - 0x6F)
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if IS_WINDOWS:
        try:
            user32 = ctypes.windll.user32
            scan = user32.MapVirtualKeyW(vk, 0)
            buf = ctypes.create_unicode_buffer(32)
            if user32.GetKeyNameTextW(scan << 16, buf, 32):
                return buf.value
        except Exception:  # noqa: BLE001
            pass
    return "Key " + str(vk)


class _JOYINFOEX(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint32) for n in (
        "dwSize", "dwFlags", "dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos", "dwVpos",
        "dwButtons", "dwButtonNumber", "dwPOV", "dwReserved1", "dwReserved2")]


class _JOYCAPSW(ctypes.Structure):
    _fields_ = [("wMid", ctypes.c_uint16), ("wPid", ctypes.c_uint16), ("szPname", ctypes.c_wchar * 32)] + [
        (n, ctypes.c_uint32) for n in ("wXmin", "wXmax", "wYmin", "wYmax", "wZmin", "wZmax", "wNumButtons",
                                       "wPeriodMin", "wPeriodMax", "wRmin", "wRmax", "wUmin", "wUmax", "wVmin",
                                       "wVmax", "wCaps", "wMaxAxes", "wNumAxes", "wMaxButtons")] + [
        ("szRegKey", ctypes.c_wchar * 32), ("szOEMVxD", ctypes.c_wchar * 260)]


JOY_RETURNBUTTONS = 0x80
MAX_JOY = 16


def prefer_sdl() -> bool:
    """Settings → Voice, "Read sticks the old way (SDL)" (0.35.0): for a stick that misbehaves
    with DirectInput. Read from app.json, so the voice engine's process sees it too."""
    try:
        from .paths import data_dir
        return bool(json.loads((data_dir() / "app.json").read_text(encoding="utf-8")).get("sticks_sdl"))
    except Exception:  # noqa: BLE001
        return False


def _ids_of_key(key: str) -> tuple[int, int] | None:
    """(vendor, product) from a binding's device id, SDL's or DirectInput's."""
    if key.startswith("di:"):
        return None
    h = key.split("/", 1)[0].split("#", 1)[0].strip().lower()
    if len(h) != 32 or any(c not in "0123456789abcdef" for c in h):
        return None
    vendor = int(h[10:12] + h[8:10], 16)
    product = int(h[18:20] + h[16:18], 16)
    return (vendor, product) if vendor else None


class _Dinput:
    """Joysticks through DirectInput, shared (0.35.0). The same interface as _Sdl. All calls from
    one thread (the engine's button loop)."""

    def __init__(self) -> None:
        from .game import dinput
        self.r = dinput.Reader()
        self.open: dict[int, tuple] = {}     # DirectInput order -> (device, key, name, buttons)
        self.by_key: dict[str, tuple] = {}
        self.states: dict[str, list[bool]] = {}
        self._alias: dict[str, str | None] = {}
        self.rescan = getattr(self.r, "rescan", None) or dinput.Rescan(dinput.hid_signature)
        self.rescan.due()                     # the first look counts as this one
        self.scan()

    def scan(self) -> None:
        order = self.r.scan()
        self.open = {i: (self.r.devices[k], "di:" + k, self.r.devices[k].name, self.r.devices[k].buttons)
                     for i, k in enumerate(order)}
        self.by_key = {v[1]: v for v in self.open.values()}
        self._alias = {}

    def tick(self) -> None:
        # Only when the list of devices can have changed (0.36.1, dinput.Rescan), not every 2 s.
        if self.rescan.due():
            self.scan()
        self.r.pump()
        states = {}
        for dev, key, _name, _n in self.open.values():
            st = dev.read()
            if st is not None:
                states[key] = st[2]
            else:
                self.rescan.lost()
        self.states = states

    def close(self) -> None:
        try:
            self.r.close()
        except Exception:  # noqa: BLE001
            pass
        self.open, self.by_key, self.states = {}, {}, {}

    def resolve(self, key: str, name: str = "", ids: tuple | None = None) -> str | None:
        """A binding's device id -> this reader's key. SDL ids (0.16.2 to 0.34) go by the USB ids
        in them; "#2" picks the second of two such sticks."""
        key = str(key)
        if key in self.by_key:
            return key
        if key in self._alias:
            return self._alias[key]
        ids = ids or _ids_of_key(key)
        nth = int(key.rsplit("#", 1)[1]) if "#" in key and key.rsplit("#", 1)[1].isdigit() else 1
        cands = [v for _, v in sorted(self.open.items()) if ids and (v[0].vendor, v[0].product) == tuple(ids)]
        if len(cands) > 1 and name:
            named = [v for v in cands if v[2].strip().lower() == name.strip().lower()]
            cands = named or cands
        pick = cands[nth - 1][1] if len(cands) >= nth else None
        self._alias[key] = pick
        return pick

    def ids(self, key: str) -> tuple[int | None, int | None]:
        v = self.by_key.get(key)
        return (v[0].vendor, v[0].product) if v else (None, None)

    def order(self, key: str) -> int:
        keys = [v[1] for _, v in sorted(self.open.items())]
        k = self.resolve(key)
        return keys.index(k) + 1 if k in keys else 0

    def button(self, key: str, button: int, name: str = "", ids: tuple | None = None) -> bool:
        k = self.resolve(key, name, ids)
        st = self.states.get(k) if k else None
        return bool(st and 1 <= button <= len(st) and st[button - 1])

    def masks(self) -> dict[str, int]:
        out = {}
        for key, st in self.states.items():
            m = 0
            for i, b in enumerate(st):
                if b:
                    m |= 1 << i
            if m:
                out[key] = m
        return out


class _Sdl:
    """Joysticks through SDL2. All calls from one thread (the engine's button loop)."""

    RESCAN_S = 2.0

    def __init__(self) -> None:
        import sdl2dll
        # Always this exe's own SDL2.dll (0.24.1). sdl2dll leaves PYSDL2_DLL_PATH alone when it is
        # already set, and a process started by an older 7Hills Link (the restart after an update)
        # inherited the old exe's unpack folder there, which is deleted when that exe exits. SDL2
        # then did not load and only one stick with 32 buttons was seen, through winmm.
        os.environ["PYSDL2_DLL_PATH"] = sdl2dll.get_dllpath()
        import sdl2
        self.s = sdl2
        # Read the sticks while another window (the game) has focus.
        sdl2.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
        if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK) != 0:
            raise RuntimeError((sdl2.SDL_GetError() or b"").decode(errors="replace"))
        self.open: dict[int, tuple] = {}     # instance id -> (joystick, key, name, buttons)
        self.by_key: dict[str, tuple] = {}
        self._scan_at = 0.0
        self.scan()

    def scan(self) -> None:
        s = self.s
        s.SDL_PumpEvents()
        for iid, (j, *_rest) in list(self.open.items()):
            if not s.SDL_JoystickGetAttached(j):
                s.SDL_JoystickClose(j)
                del self.open[iid]
        used = {v[1] for v in self.open.values()}
        for i in range(s.SDL_NumJoysticks()):
            iid = s.SDL_JoystickGetDeviceInstanceID(i)
            if iid in self.open:
                continue
            j = s.SDL_JoystickOpen(i)
            if not j:
                continue
            name = (s.SDL_JoystickName(j) or b"").decode(errors="replace") or "Joystick"
            buf = ctypes.create_string_buffer(33)
            s.SDL_JoystickGetGUIDString(s.SDL_JoystickGetGUID(j), buf, 33)
            serial = b""
            try:
                serial = s.SDL_JoystickGetSerial(j) or b""
            except Exception:  # noqa: BLE001 - older SDL
                pass
            base = buf.value.decode() + ("/" + serial.decode(errors="replace") if serial else "")
            key, k = base, 2
            while key in used:                  # two of the same stick without a serial
                key, k = f"{base}#{k}", k + 1
            used.add(key)
            self.open[iid] = (j, key, name, max(0, s.SDL_JoystickNumButtons(j)))
        self.by_key = {v[1]: v for v in self.open.values()}
        self._scan_at = time.monotonic()

    def tick(self) -> None:
        if time.monotonic() - self._scan_at > self.RESCAN_S:
            self.scan()
        self.s.SDL_JoystickUpdate()

    def close(self) -> None:
        """Let go of every stick (same thread as the rest), so another process reads them alone."""
        s = self.s
        for j, *_rest in self.open.values():
            try:
                s.SDL_JoystickClose(j)
            except Exception:  # noqa: BLE001
                pass
        self.open, self.by_key = {}, {}
        s.SDL_QuitSubSystem(s.SDL_INIT_JOYSTICK)

    def order(self, key: str) -> int:
        keys = [v[1] for _, v in sorted(self.open.items())]
        return keys.index(key) + 1 if key in keys else 0

    def button(self, key: str, button: int) -> bool:
        v = self.by_key.get(key)
        return bool(v and 1 <= button <= v[3] and self.s.SDL_JoystickGetButton(v[0], button - 1))

    def masks(self) -> dict[str, int]:
        out = {}
        for j, key, _name, n in self.open.values():
            m = 0
            for b in range(n):
                if self.s.SDL_JoystickGetButton(j, b):
                    m |= 1 << b
            if m:
                out[key] = m
        return out


class Inputs:
    """Reads the buttons. Cheap enough to call 100 times a second for the bound ones."""

    def __init__(self) -> None:
        self._user32 = ctypes.windll.user32 if IS_WINDOWS else None
        self._winmm = None
        self.sdl = None                  # the joystick reader: _Dinput (0.35.0) or _Sdl
        self.sdl_error: str | None = None
        self.dinput_error: str | None = None
        self.via: str | None = None
        if IS_WINDOWS:
            try:
                self._winmm = ctypes.windll.winmm
            except OSError:
                self._winmm = None
            if not prefer_sdl():
                try:
                    self.sdl, self.via = _Dinput(), "DirectInput"
                except Exception as e:  # noqa: BLE001 - SDL below
                    self.dinput_error = f"{type(e).__name__}: {e}"
            if self.sdl is None:
                try:
                    self.sdl, self.via = _Sdl(), "SDL"
                except Exception as e:  # noqa: BLE001 - winmm is still there for the first 32 buttons
                    self.sdl, self.sdl_error = None, f"{type(e).__name__}: {e}"
        self._dead_joys: set[int] = set()
        self._names: dict[int, str] = {}

    def tick(self) -> None:
        """Once per loop, before held() and snapshot()."""
        if self.sdl:
            try:
                self.sdl.tick()
            except Exception as e:  # noqa: BLE001
                if isinstance(self.sdl, _Dinput):   # DirectInput broke: SDL from here on
                    self.dinput_error = f"{type(e).__name__}: {e}"
                    try:
                        self.sdl.close()
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        self.sdl, self.via = _Sdl(), "SDL"
                        return
                    except Exception as e2:  # noqa: BLE001
                        e = e2
                self.sdl, self.sdl_error = None, f"{type(e).__name__}: {e}"

    def close(self) -> None:
        """Give the sticks back (0.23.2): the voice engine and the main program never both hold them."""
        if self.sdl:
            try:
                self.sdl.close()
            except Exception:  # noqa: BLE001
                pass
            self.sdl = None

    def devices(self) -> list[dict]:
        """For the Voice tab: which sticks are seen, so a member can tell why one does not bind."""
        if self.sdl:
            return [{"n": i + 1, "name": v[2], "buttons": v[3]} for i, (_, v) in enumerate(sorted(self.sdl.open.items()))]
        out = []
        for dev in range(MAX_JOY):
            if self._winmm and self._winmm_present(dev):
                out.append({"n": dev + 1, "name": self.joy_name(dev) or "Joystick", "buttons": 32})
        return out

    def _winmm_present(self, dev: int) -> bool:
        info = _JOYINFOEX()
        info.dwSize = ctypes.sizeof(_JOYINFOEX)
        info.dwFlags = JOY_RETURNBUTTONS
        return self._winmm.joyGetPosEx(int(dev), ctypes.byref(info)) == 0

    def joy_ids(self, dev) -> tuple[int | None, int | None]:
        """USB vendor and product of a stick, for a new binding (0.35.0)."""
        if isinstance(dev, str) and isinstance(self.sdl, _Dinput):
            return self.sdl.ids(dev)
        return None, None

    def joy_label(self, dev) -> str:
        n = self.sdl.order(dev) if isinstance(dev, str) and self.sdl else (int(dev) + 1 if not isinstance(dev, str) else 0)
        return f"Joy{n or '?'}"

    def key_down(self, vk: int) -> bool:
        if not self._user32:
            return False
        return bool(self._user32.GetAsyncKeyState(int(vk)) & 0x8000)

    def joy_buttons(self, dev: int) -> int:
        """Bitmask of the buttons held on joystick `dev` (0 when it is not there)."""
        if not self._winmm or dev in self._dead_joys:
            return 0
        info = _JOYINFOEX()
        info.dwSize = ctypes.sizeof(_JOYINFOEX)
        info.dwFlags = JOY_RETURNBUTTONS
        if self._winmm.joyGetPosEx(int(dev), ctypes.byref(info)) != 0:
            return 0
        return int(info.dwButtons)

    def joy_name(self, dev) -> str:
        if isinstance(dev, str):
            v = self.sdl.by_key.get(dev) if self.sdl else None
            return v[2] if v else ""
        if dev in self._names:
            return self._names[dev]
        name = ""
        if self._winmm:
            caps = _JOYCAPSW()
            if self._winmm.joyGetDevCapsW(int(dev), ctypes.byref(caps), ctypes.sizeof(_JOYCAPSW)) == 0:
                name = caps.szPname
        self._names[dev] = name
        return name

    def held(self, binding: dict | None) -> bool:
        if not binding:
            return False
        try:
            if binding.get("kind") == "key":
                return self.key_down(int(binding["vk"]))
            if binding.get("kind") == "joy":
                if "id" in binding:
                    if not self.sdl:
                        return False
                    if isinstance(self.sdl, _Dinput):
                        ids = (binding.get("vid"), binding.get("pid")) if binding.get("vid") else None
                        return self.sdl.button(str(binding["id"]), int(binding["button"]), binding.get("name") or "", ids)
                    return self.sdl.button(_sdl_key(self.sdl, binding), int(binding["button"]))
                return bool(self.joy_buttons(int(binding["dev"])) & (1 << (int(binding["button"]) - 1)))
            if binding.get("kind") == "combo":
                ps = parts(binding)
                return bool(ps) and all(p.get("kind") != "combo" and self.held(p) for p in ps)
        except (KeyError, TypeError, ValueError):
            return False
        return False

    def snapshot(self) -> tuple[set[int], dict[int, int]]:
        """Every key and joystick button held now, for learning a new binding."""
        keys = set()
        if self._user32:
            for vk in range(1, 255):
                if vk in _SKIP_VK or vk in _GENERIC_VK:
                    continue
                if self.key_down(vk):
                    keys.add(vk)
        if self.sdl:
            return keys, self.sdl.masks()
        joys: dict = {}
        for dev in range(MAX_JOY):
            b = self.joy_buttons(dev)
            if b:
                joys[dev] = b
        return keys, joys


def _sdl_key(sdl: "_Sdl", binding: dict) -> str:
    """A binding learned with DirectInput (0.35.0), read by SDL: the SDL stick with the same USB ids."""
    key = str(binding.get("id") or "")
    if not key.startswith("di:") or not binding.get("vid"):
        return key
    for _iid, (_j, k, name, _n) in sorted(sdl.open.items()):
        ids = _ids_of_key(k)
        if ids == (binding.get("vid"), binding.get("pid")):
            return k
    return key


# Modifiers come first in a combo's label: "LCtrl+F9", not "F9+LCtrl".
_MODIFIER_VK = {0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}
MAX_PARTS = 3
_SHORT = {"Left Ctrl": "LCtrl", "Right Ctrl": "RCtrl", "Left Shift": "LShift", "Right Shift": "RShift",
          "Left Alt": "LAlt", "Right Alt": "RAlt", "Left Win": "LWin", "Right Win": "RWin"}


def _part_id(b: dict) -> tuple:
    if b.get("kind") == "key":
        return ("key", int(b.get("vk", -1)))
    if b.get("kind") == "joy":
        dev = ("sdl", str(b["id"])) if "id" in b else ("mm", int(b.get("dev", -1)))
        return ("joy",) + dev + (int(b.get("button", -1)),)
    return ("?",)


def parts(binding: dict | None) -> list[dict]:
    """The single buttons a binding needs held: one, or all of a combo's."""
    if not binding:
        return []
    if binding.get("kind") == "combo":
        return [p for p in binding.get("parts") or [] if isinstance(p, dict)]
    return [binding]


def part_ids(binding: dict | None) -> frozenset:
    return frozenset(_part_id(p) for p in parts(binding))


def make_binding(pressed: list[dict]) -> dict:
    """One button stays a plain binding (as before 0.16.1); two or three become a combo."""
    pressed = pressed[:MAX_PARTS]
    if len(pressed) == 1:
        return pressed[0]
    ordered = sorted(pressed, key=lambda b: 0 if b.get("kind") == "key" and b.get("vk") in _MODIFIER_VK else 1)
    return {"kind": "combo", "parts": ordered, "label": "+".join(_SHORT.get(b["label"], b["label"]) for b in ordered)}


class Learner:
    """Learns a talk button: one key, mouse side button or joystick button, or a combo of up
    to three (keys and joystick buttons mixed, e.g. Left Ctrl+F9 or Joy1 B3+Joy1 B14).

    Everything pressed after it started counts; the binding is saved when the first of them is
    let go. Things already held when it started (the click on "Set") are ignored until let go.
    Esc cancels.
    """

    def __init__(self, inputs: Inputs) -> None:
        self.inputs = inputs
        self.keys, self.joys = inputs.snapshot()
        self.pressed: list[dict] = []

    def _joy(self, dev, button: int) -> dict:
        if isinstance(dev, str):            # SDL or DirectInput: kept by the device, not its order
            label = getattr(self.inputs, "joy_label", lambda d: "Joy?")(dev)
            out = {"kind": "joy", "id": dev, "button": button, "label": f"{label} B{button}",
                   "name": self.inputs.joy_name(dev)}
            vid, pid = getattr(self.inputs, "joy_ids", lambda d: (None, None))(dev)
            if vid:
                out["vid"], out["pid"] = int(vid), int(pid)
            return out
        return {"kind": "joy", "dev": dev, "button": button, "label": f"Joy{dev + 1} B{button}",
                "name": self.inputs.joy_name(dev)}

    @staticmethod
    def _joy_id(dev, button: int) -> dict:
        return {"kind": "joy", "id": dev, "button": button} if isinstance(dev, str) else {"kind": "joy", "dev": dev, "button": button}

    def poll(self) -> dict | None:
        keys, joys = self.inputs.snapshot()
        if 0x1B in keys - self.keys:
            return {"kind": "cancel"}
        have = {_part_id(b) for b in self.pressed}
        for vk in sorted(keys - self.keys):
            if ("key", vk) not in have:
                self.pressed.append({"kind": "key", "vk": vk, "label": key_label(vk)})
        for dev in sorted(joys, key=str):
            new = joys[dev] & ~self.joys.get(dev, 0)
            while new:
                bit = new & -new
                new ^= bit
                button = bit.bit_length()
                if _part_id(self._joy_id(dev, button)) not in have:
                    self.pressed.append(self._joy(dev, button))
        # The first one let go ends it.
        if self.pressed:
            for b in self.pressed:
                if b["kind"] == "key" and b["vk"] not in keys:
                    return make_binding(self.pressed)
                if b["kind"] == "joy" and not joys.get(b.get("id", b.get("dev")), 0) & (1 << (b["button"] - 1)):
                    return make_binding(self.pressed)
        # Let go of something held at the start: it may be pressed again as part of the binding.
        self.keys &= keys
        self.joys = {d: m & joys.get(d, 0) for d, m in self.joys.items()}
        return None


def same(a: dict | None, b: dict | None) -> bool:
    """The same buttons, in any order."""
    if not a or not b:
        return False
    ia, ib = part_ids(a), part_ids(b)
    return bool(ia) and ia == ib and ("?",) not in ia


def suppressed(bindings: dict, held: set) -> set:
    """Nets whose binding is held only as part of a longer held combo.

    F9 for Party and Left Ctrl+F9 for Org: holding Left Ctrl+F9 talks in Org only.
    `held` holds the net ids whose bindings are fully held now.
    """
    ids = {k: part_ids(bindings.get(k)) for k in held}
    return {k for k in held if any(o != k and ids[k] < ids[o] for o in held)}
