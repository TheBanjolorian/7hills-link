"""Press a key, a mouse button or a stick button and see what it does in the game (0.44.0).

"Press it" in My bindings under Assist, and the same in Cockpit, where the game stays in front while
you press. New binding listens for sticks only (manager.pressed_input).

Nothing is recorded: Link listens only after the member asks, for LISTEN_S at the most, and stops at
the first press. Only the input itself ("lalt+n", "mouse4") is kept, for the answer on screen.
"""

from __future__ import annotations

import sys
import threading
import time

from .. import edgekit

IS_WINDOWS = sys.platform == "win32"
LISTEN_S = 12.0
SHOW_S = 60.0

# Mouse buttons as the game names them. The left button is the tap on "Find" itself.
MOUSE = {0x02: "mouse2", 0x04: "mouse3", 0x05: "mouse4", 0x06: "mouse5"}
_GENERIC = {0x10, 0x11, 0x12}          # Shift, Ctrl, Alt without a side
_BY_SCAN = {v: k for k, v in edgekit._SCAN.items()}
_BY_EXT = {v: k for k, v in edgekit._EXT.items()}


def name_of(scan: int, ext: bool) -> str | None:
    """A scan code as Star Citizen names the key ("np_add", "ralt"), or None."""
    return (_BY_EXT if ext else _BY_SCAN).get(int(scan))


# Asked where these lie, Windows points at the number pad, which has them too.
_ARROWS = {0x21: "pgup", 0x22: "pgdn", 0x23: "end", 0x24: "home", 0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down",
           0x2D: "insert", 0x2E: "delete"}


def vk_name(vk: int) -> str | None:
    """One of Windows' numbers for a key or a mouse button, as Star Citizen names it: Link keeps its own talk keys by those."""
    vk = int(vk)
    if vk in MOUSE or vk in _ARROWS:
        return MOUSE.get(vk) or _ARROWS[vk]
    if IS_WINDOWS:
        import ctypes  # pragma: no cover - Windows only
        sc = ctypes.windll.user32.MapVirtualKeyW(vk, 4)
        return name_of(sc & 0xFF, (sc >> 8) == 0xE0)
    return chr(vk).lower() if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A else f"np_{vk - 0x60}" if 0x60 <= vk <= 0x69 else \
        f"f{vk - 0x6F}" if 0x70 <= vk <= 0x87 else {0x20: "space", 0xA0: "lshift", 0xA1: "rshift", 0xA2: "lctrl", 0xA3: "rctrl",
                                                    0xA4: "lalt", 0xA5: "ralt"}.get(vk)


def combo(held: list[str]) -> str | None:
    """Keys held together as one input: modifiers first, then the one key. Modifiers alone count as
    the last modifier pressed."""
    mods = [k for k in held if k in edgekit.MODIFIERS]
    keys = [k for k in held if k not in edgekit.MODIFIERS]
    if keys:
        return "+".join([*mods, keys[-1]])
    return mods[-1] if mods else None


class KeyFinder:
    """One listening at a time, in a thread of its own."""

    def __init__(self, read=None, stick=None, clock=time.time, sleep=time.sleep) -> None:
        self._read = read or _pressed           # () -> (key names held, mouse buttons held)
        self._stick = stick or (lambda since: None)   # (since) -> {"input": "js1_button4", ...} | None
        self._clock, self._sleep = clock, sleep
        self._lock = threading.Lock()
        self._run_id = 0
        self.state = "idle"                     # idle | listening | found | timeout
        self.found: dict | None = None
        self.until = 0.0

    def start(self) -> None:
        with self._lock:
            if self.state == "listening" and self._clock() < self.until:
                return
            self._run_id += 1
            self.state, self.found = "listening", None
            self.until = self._clock() + LISTEN_S
            run = self._run_id
        threading.Thread(target=self.listen, args=(run,), name="keyfind", daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            self._run_id += 1
            self.state, self.found = "idle", None

    def listen(self, run: int) -> None:
        since = self._clock()
        before = set(self._read()[0]) | set(self._read()[1])     # held already: not a new press
        held: list[str] = []
        while self._clock() < self.until:
            if run != self._run_id:
                return
            keys, mouse = self._read()
            now = set(keys) | set(mouse)
            before &= now
            for k in [*keys, *mouse]:
                if k not in before and k not in held:
                    held.append(k)
            if held and (any(k not in edgekit.MODIFIERS for k in held) or not set(held) & now):
                m = next((k for k in held if k.startswith("mouse")), None)
                self._done(run, {"input": "mo1_" + m if m else "kb1_" + str(combo(held)), "kind": "mouse" if m else "keyboard"})
                return
            hit = self._stick(since)
            if hit:
                self._done(run, {"kind": "stick", **hit})
                return
            self._sleep(0.01)
        with self._lock:
            if run == self._run_id:
                self.state = "timeout"

    def _done(self, run: int, found: dict) -> None:
        with self._lock:
            if run == self._run_id:
                self.state, self.found = "found", {**found, "at": self._clock()}


def _pressed() -> tuple[list[str], list[str]]:
    if not IS_WINDOWS:
        return [], []
    import ctypes  # pragma: no cover - Windows only
    u = ctypes.windll.user32
    keys, mouse = [], []
    for vk in range(2, 255):
        if vk in _GENERIC or not u.GetAsyncKeyState(vk) & 0x8000:
            continue
        if vk in MOUSE:
            mouse.append(MOUSE[vk])
            continue
        sc = u.MapVirtualKeyW(vk, 4)          # MAPVK_VK_TO_VSC_EX: E0 in the high byte
        name = name_of(sc & 0xFF, (sc >> 8) == 0xE0)
        if name:
            keys.append(name)
    return keys, mouse
