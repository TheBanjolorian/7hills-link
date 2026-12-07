"""Talk buttons for voice: keyboard keys, mouse side buttons and joystick buttons (Windows).

Only reads whether a button is held. Nothing is sent to the game and nothing is pressed,
so the same button keeps working in the game (an approved exception to "no joystick
features in Link", 2026-12-07: buttons are read, never written).

A binding is a small dict, kept in voice.json:

  {"kind": "key", "vk": 120, "label": "F9"}
  {"kind": "joy", "dev": 0, "button": 14, "label": "Joy1 B14", "name": "VPC Stick MT-50CM3"}

Keys and mouse buttons: GetAsyncKeyState. Joysticks: winmm joyGetPosEx, 16 devices and
their first 32 buttons. Elsewhere than Windows nothing is held; the Stream Deck still works.
"""

from __future__ import annotations

import ctypes
import sys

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


class Inputs:
    """Reads the buttons. Cheap enough to call 100 times a second for the bound ones."""

    def __init__(self) -> None:
        self._user32 = ctypes.windll.user32 if IS_WINDOWS else None
        self._winmm = None
        if IS_WINDOWS:
            try:
                self._winmm = ctypes.windll.winmm
            except OSError:
                self._winmm = None
        self._dead_joys: set[int] = set()
        self._names: dict[int, str] = {}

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

    def joy_name(self, dev: int) -> str:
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
                return bool(self.joy_buttons(int(binding["dev"])) & (1 << (int(binding["button"]) - 1)))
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
        joys: dict[int, int] = {}
        for dev in range(MAX_JOY):
            b = self.joy_buttons(dev)
            if b:
                joys[dev] = b
        return keys, joys


class Learner:
    """Waits for a button that was not held when it started, and returns its binding."""

    def __init__(self, inputs: Inputs) -> None:
        self.inputs = inputs
        self.keys, self.joys = inputs.snapshot()

    def poll(self) -> dict | None:
        keys, joys = self.inputs.snapshot()
        for vk in sorted(keys - self.keys):
            if vk == 0x1B:
                return {"kind": "cancel"}
            return {"kind": "key", "vk": vk, "label": key_label(vk)}
        for dev, mask in joys.items():
            new = mask & ~self.joys.get(dev, 0)
            if new:
                button = (new & -new).bit_length()
                return {"kind": "joy", "dev": dev, "button": button, "label": f"Joy{dev + 1} B{button}",
                        "name": self.inputs.joy_name(dev)}
        # Let go of something: it may be pressed again as the binding.
        self.keys &= keys
        self.joys = {d: m & joys.get(d, 0) for d, m in self.joys.items()}
        return None


def same(a: dict | None, b: dict | None) -> bool:
    if not a or not b or a.get("kind") != b.get("kind"):
        return False
    if a.get("kind") == "key":
        return a.get("vk") == b.get("vk")
    if a.get("kind") == "joy":
        return a.get("dev") == b.get("dev") and a.get("button") == b.get("button")
    return False
