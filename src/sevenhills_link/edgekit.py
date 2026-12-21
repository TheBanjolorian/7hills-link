"""Edge v2 helpers for the Edge window (edgewin.py), decided 2026-12-14.

Pure parts, tested on any OS:
- key_inputs(token): a Star Citizen keyboard input ("lalt+n", "np_add") as scan codes
- keyboard_bind(...): the keyboard key an action is bound to (the player's own bind, else the default)
- fence_rect(virtual, edge): where the mouse may go while the cockpit lock is on
- diag_checks(facts): why there is (no) game data, in plain words
- shape_rect(work, shape), still_seen(rect, screens): where a window of a shape goes, and whether a
  kept place is still on a screen (0.45.0: the Edge window on any screen, in any shape)

Windows parts (ctypes, each a no-op elsewhere and never raising):
- press_keys(): one press of a key, by scan code, with SendInput
- game_in_front(): whether Star Citizen is the window in front
- no_activate_tree(): WS_EX_NOACTIVATE on a window and every child it has now (WebView2 makes its
  own child windows, in its own process; a click on those took the game out of focus)
- set_capture_hidden(): keep the window out of screen capture (OBS, screen sharing)
- FocusGuard: gives the focus back to the game when a tap on the Edge window took it anyway
- Fence: ClipCursor to fence_rect while the lock is on, and only when nothing else holds the cursor
"""

from __future__ import annotations

import logging
import sys
import threading
import time

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

# ------------------------------------------------------------------ keys

# Set 1 scan codes by Star Citizen's key names (the game names keys by their place on a US
# keyboard, as the scan code does, so the same press works with any layout).
_SCAN = {
    "escape": 0x01, "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06, "6": 0x07, "7": 0x08, "8": 0x09,
    "9": 0x0A, "0": 0x0B, "minus": 0x0C, "equals": 0x0D, "backspace": 0x0E, "tab": 0x0F,
    "q": 0x10, "w": 0x11, "e": 0x12, "r": 0x13, "t": 0x14, "y": 0x15, "u": 0x16, "i": 0x17, "o": 0x18,
    "p": 0x19, "lbracket": 0x1A, "rbracket": 0x1B, "enter": 0x1C, "lctrl": 0x1D, "a": 0x1E, "s": 0x1F,
    "d": 0x20, "f": 0x21, "g": 0x22, "h": 0x23, "j": 0x24, "k": 0x25, "l": 0x26, "semicolon": 0x27,
    "apostrophe": 0x28, "grave": 0x29, "lshift": 0x2A, "backslash": 0x2B, "z": 0x2C, "x": 0x2D,
    "c": 0x2E, "v": 0x2F, "b": 0x30, "n": 0x31, "m": 0x32, "comma": 0x33, "period": 0x34, "slash": 0x35,
    "rshift": 0x36, "np_multiply": 0x37, "lalt": 0x38, "space": 0x39, "capslock": 0x3A,
    "f1": 0x3B, "f2": 0x3C, "f3": 0x3D, "f4": 0x3E, "f5": 0x3F, "f6": 0x40, "f7": 0x41, "f8": 0x42,
    "f9": 0x43, "f10": 0x44, "numlock": 0x45, "scrolllock": 0x46, "np_7": 0x47, "np_8": 0x48, "np_9": 0x49,
    "np_subtract": 0x4A, "np_4": 0x4B, "np_5": 0x4C, "np_6": 0x4D, "np_add": 0x4E, "np_1": 0x4F,
    "np_2": 0x50, "np_3": 0x51, "np_0": 0x52, "np_period": 0x53, "f11": 0x57, "f12": 0x58,
    "f13": 0x64, "f14": 0x65, "f15": 0x66, "f16": 0x67, "f17": 0x68, "f18": 0x69, "f19": 0x6A,
    "f20": 0x6B, "f21": 0x6C, "f22": 0x6D, "f23": 0x6E, "f24": 0x76,
}
# Keys that need the E0 prefix (KEYEVENTF_EXTENDEDKEY).
_EXT = {
    "np_enter": 0x1C, "rctrl": 0x1D, "np_divide": 0x35, "ralt": 0x38, "home": 0x47, "up": 0x48,
    "pgup": 0x49, "left": 0x4B, "right": 0x4D, "end": 0x4F, "down": 0x50, "pgdn": 0x51,
    "insert": 0x52, "delete": 0x53,
}
_ALIAS = {"esc": "escape", "return": "enter", "ctrl": "lctrl", "alt": "lalt", "shift": "lshift",
          "pageup": "pgup", "pagedown": "pgdn", "del": "delete", "ins": "insert", "np_decimal": "np_period"}
MODIFIERS = {"lalt", "ralt", "lctrl", "rctrl", "lshift", "rshift"}


def key_inputs(token: str | None) -> list[tuple[int, bool]] | None:
    """A Star Citizen keyboard input ("n", "lalt+n", "np_add") as [(scan, extended), ...] in press
    order, modifiers first. None for an empty input or a key name not known here."""
    t = str(token or "").strip().lower()
    if not t:
        return None
    out: list[tuple[int, bool]] = []
    parts = [_ALIAS.get(p, p) for p in t.split("+") if p]
    if not parts:
        return None
    # Modifiers first, the key last, as a player presses them.
    parts = [p for p in parts if p in MODIFIERS] + [p for p in parts if p not in MODIFIERS]
    for p in parts:
        if p in _SCAN:
            out.append((_SCAN[p], False))
        elif p in _EXT:
            out.append((_EXT[p], True))
        else:
            return None
    return out


def keyboard_bind(bindings, default: str | None) -> tuple[str | None, str | None]:
    """The keyboard key an action presses: (key, why not). `bindings` are the player's own
    actionmaps.Binding rows for the action (the file only holds what they changed), `default` the
    game's default keyboard input from the catalogue. A key removed by the player is no key."""
    kb = [b for b in (bindings or []) if getattr(b, "kind", None) == "keyboard"]
    if kb:
        live = [b for b in kb if not b.removed and b.key]
        if not live:
            return None, "No keyboard key bound in the game"
        b = live[0]
        if b.press in ("double_tap", "hold"):
            return None, "Bound as " + b.press.replace("_", " ") + ": only a single press can be sent"
        return b.key, None
    d = (default or "").strip()
    if not d:
        return None, "No keyboard key bound in the game"
    return d, None


# ------------------------------------------------------------------ the mouse fence


def fence_rect(virtual: tuple[int, int, int, int], edge: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    """Where the mouse may go while the cockpit lock is on: every screen but the Edge one, as one
    rectangle (ClipCursor takes one). Rectangles are (left, top, right, bottom). That works when the
    Edge screen lies along one side of the desktop (under the main screen, as it usually is); for
    any other layout there is no single rectangle, and None means no fence."""
    vl, vt, vr, vb = virtual
    el, et, er, eb = edge
    if er <= el or eb <= et or vr <= vl or vb <= vt:
        return None
    spans_x = el <= vl and er >= vr
    spans_y = et <= vt and eb >= vb
    if spans_x and eb >= vb and et > vt:     # along the bottom
        return (vl, vt, vr, et)
    if spans_x and et <= vt and eb < vb:     # along the top
        return (vl, eb, vr, vb)
    if spans_y and er >= vr and el > vl:     # along the right
        return (vl, vt, el, vb)
    if spans_y and el <= vl and er < vr:     # along the left
        return (er, vt, vr, vb)
    return None


# ------------------------------------------------------------------ why there is no data


def diag_checks(f: dict) -> tuple[list[dict], str | None]:
    """The status panel's checks, from what Link knows:
    game_found, channel, running, version, cfg_ok, cfg_missing (list), cfg_changed_after_start,
    read_lines (True / False / None: unknown), connected, port, ports, frames, stream_error,
    needs_restart, place_only. Returns (checks, the one thing to do now or None)."""
    checks: list[dict] = []
    fix: str | None = None

    def add(cid, ok, text, detail=None):
        checks.append({"id": cid, "ok": ok, "text": text, "detail": detail})

    ch = f.get("channel") or "the game"
    if not f.get("game_found"):
        add("game", False, "Star Citizen not found on this PC", "Set the game folder in 7Hills Link › Settings › Game.")
        return checks, "Set the game folder in 7Hills Link › Settings › Game."
    add("game", True if f.get("running") else None,
        "Star Citizen is running" if f.get("running") else "Star Citizen is not running",
        (ch + (" " + f["version"] if f.get("version") else "")) if f.get("running") else ch + " · start the game")
    if not f.get("cfg_ok"):
        miss = ", ".join(f.get("cfg_missing") or [])
        add("cfg", False, "USER.cfg lacks the telemetry lines", miss or None)
        fix = fix or "Switch on Telemetry in 7Hills Link › Settings, then restart the game."
    else:
        add("cfg", True, "USER.cfg has the telemetry lines", "Added by 7Hills Link")
    if f.get("running") and f.get("cfg_ok"):
        if f.get("cfg_changed_after_start"):
            add("read", False, "The game started before USER.cfg changed", "Restart Star Citizen and the data comes.")
            fix = fix or "Restart Star Citizen: USER.cfg changed after the game started."
        elif f.get("read_lines") is False:
            add("read", False, "The game did not read the telemetry lines", "Restart Star Citizen. If it stays, the build may not send telemetry.")
            fix = fix or "Restart Star Citizen."
        elif f.get("read_lines") is True:
            add("read", True, "The game read the telemetry lines")
    if f.get("connected"):
        add("stream", True, "Telemetry is coming", "Port " + str(f.get("port")) + (" · " + str(f["frames"]) + " a second" if f.get("frames") else ""))
    elif f.get("running"):
        ports = " or ".join(str(p) for p in (f.get("ports") or [])) or str(f.get("port") or "")
        add("stream", False, "No answer on port " + ports, f.get("stream_error") or None)
        if f.get("place_only"):
            add("place", True, "Place and blueprints still come from Game.log", "This build sends no telemetry, or it is off in the game")
        if not fix and f.get("needs_restart"):
            fix = "Restart Star Citizen: 7Hills Link changed its settings."
        elif not fix and f.get("read_lines") is True:
            fix = "The game read the lines but sends nothing: this build may not send telemetry (often PTU)."
    return checks, fix


# ------------------------------------------------------------------ Windows

if IS_WINDOWS:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    _u32 = ctypes.windll.user32
    _k32 = ctypes.windll.kernel32

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
GAME_EXE = "starcitizen.exe"


def _key_input(scan: int, ext: bool, up: bool):  # pragma: no cover - Windows only
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if ext else 0) | (KEYEVENTF_KEYUP if up else 0)
    i = _INPUT()
    i.type = 1  # INPUT_KEYBOARD
    i.u.ki = _KEYBDINPUT(0, scan, flags, 0, 0)
    return i


def press_keys(seq: list[tuple[int, bool]], hold_s: float = 0.05) -> bool:
    """One press of a key and its modifiers: all down in order, a short hold, all up in reverse."""
    if not IS_WINDOWS or not seq:
        return False
    try:  # pragma: no cover - Windows only
        size = ctypes.sizeof(_INPUT)
        downs = (_INPUT * len(seq))(*[_key_input(s, e, False) for s, e in seq])
        if _u32.SendInput(len(seq), downs, size) != len(seq):
            return False
        time.sleep(hold_s)
        ups = (_INPUT * len(seq))(*[_key_input(s, e, True) for s, e in reversed(seq)])
        _u32.SendInput(len(seq), ups, size)
        return True
    except Exception as e:  # pragma: no cover
        log.warning("edge key press failed: %s", e)
        return False


def _process_name(hwnd) -> str:  # pragma: no cover - Windows only
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    try:
        import psutil
        return (psutil.Process(pid.value).name() or "").lower()
    except Exception:
        return ""


def game_window():
    """The game's window when it is the one in front, else None."""
    if not IS_WINDOWS:
        return None
    try:  # pragma: no cover - Windows only
        h = _u32.GetForegroundWindow()
        return h if h and _process_name(h) == GAME_EXE else None
    except Exception:
        return None


def game_in_front() -> bool:
    return game_window() is not None


GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000


def _set_noactivate(hwnd) -> None:  # pragma: no cover - Windows only
    get = getattr(_u32, "GetWindowLongPtrW", _u32.GetWindowLongW)
    put = getattr(_u32, "SetWindowLongPtrW", _u32.SetWindowLongW)
    style = get(hwnd, GWL_EXSTYLE)
    if not style & WS_EX_NOACTIVATE:
        put(hwnd, GWL_EXSTYLE, (style | WS_EX_NOACTIVATE) & 0xFFFFFFFF)


def no_activate_tree(hwnd) -> int:
    """WS_EX_NOACTIVATE on the window and every child window it has now. Returns how many children."""
    if not IS_WINDOWS or not hwnd:
        return 0
    n = [0]
    try:  # pragma: no cover - Windows only
        _set_noactivate(hwnd)
        proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def each(child, _):
            try:
                _set_noactivate(child)
                n[0] += 1
            except Exception:
                pass
            return True
        _u32.EnumChildWindows(hwnd, proc(each), 0)
    except Exception as e:
        log.debug("no-activate on children failed: %s", e)
    return n[0]


WDA_NONE = 0x0
WDA_MONITOR = 0x1
WDA_EXCLUDEFROMCAPTURE = 0x11


def set_capture_hidden(hwnd, hidden: bool) -> bool:
    """Keep the window out of screen capture (Windows 10 2004 and later; older ones show it black)."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:  # pragma: no cover - Windows only
        if not hidden:
            return bool(_u32.SetWindowDisplayAffinity(hwnd, WDA_NONE))
        return bool(_u32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)) or bool(_u32.SetWindowDisplayAffinity(hwnd, WDA_MONITOR))
    except Exception as e:
        log.debug("display affinity failed: %s", e)
        return False


# ------------------------------------------------------------------ a panel over the game (0.44.0)

WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
LWA_ALPHA = 0x2
MIN_OPACITY = 0.25


def look_of(opts) -> dict:
    """How a panel's own window lies over the game: always on top, how solid it is, and whether the
    mouse goes through it. Anything odd falls back to a normal window."""
    o = opts if isinstance(opts, dict) else {}
    try:
        op = float(o.get("opacity", 1.0))
    except (TypeError, ValueError):
        op = 1.0
    if op != op:
        op = 1.0
    return {"pin": o.get("pin") is True, "opacity": round(min(1.0, max(MIN_OPACITY, op)), 2), "through": o.get("through") is True}


def look_style(style: int, look: dict) -> int:
    """The window's extended style for a look: layered when see-through or click-through."""
    s = int(style) & 0xFFFFFFFF
    layered = look["opacity"] < 1.0 or look["through"]
    s = (s | WS_EX_LAYERED) if layered else (s & ~WS_EX_LAYERED)
    s = (s | WS_EX_TRANSPARENT) if look["through"] else (s & ~WS_EX_TRANSPARENT)
    return s & 0xFFFFFFFF


def apply_look(hwnd, look: dict) -> bool:
    if not IS_WINDOWS or not hwnd:
        return False
    try:  # pragma: no cover - Windows only
        get = getattr(_u32, "GetWindowLongPtrW", _u32.GetWindowLongW)
        put = getattr(_u32, "SetWindowLongPtrW", _u32.SetWindowLongW)
        put(hwnd, GWL_EXSTYLE, look_style(get(hwnd, GWL_EXSTYLE), look))
        if look["opacity"] < 1.0 or look["through"]:
            _u32.SetLayeredWindowAttributes(hwnd, 0, int(round(look["opacity"] * 255)), LWA_ALPHA)
        # HWND_TOPMOST / HWND_NOTOPMOST; no move, no size, no activation.
        _u32.SetWindowPos(hwnd, wintypes.HWND(-1 if look["pin"] else -2), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        return True
    except Exception as e:
        log.debug("panel look failed: %s", e)
        return False


def find_window(title: str):
    if not IS_WINDOWS:
        return None
    try:  # pragma: no cover - Windows only
        return _u32.FindWindowW(None, title) or None
    except Exception:
        return None


def _root(hwnd):  # pragma: no cover - Windows only
    return _u32.GetAncestor(hwnd, 2)  # GA_ROOT


class FocusGuard:
    """Gives the focus back to the game when a tap on an Edge window took it anyway.

    Watches the window in front ten times a second. When it turns from the game to one of our Edge
    windows (or a WebView2 window inside one), the game is brought back in front at once. Only
    then: a window the player picks some other way (Alt+Tab, the taskbar) is left alone."""

    def __init__(self, titles) -> None:
        self._titles = titles          # callable -> list of window titles to guard
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.bounced = 0

    def start(self) -> None:
        if not IS_WINDOWS or (self._thread and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="edge-focus", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _ours(self, hwnd) -> bool:  # pragma: no cover - Windows only
        roots = {find_window(t) for t in self._titles()}
        roots.discard(None)
        return bool(hwnd) and (hwnd in roots or _root(hwnd) in roots)

    def _run(self) -> None:  # pragma: no cover - Windows only
        last_game = None
        while not self._stop.wait(0.1):
            try:
                h = _u32.GetForegroundWindow()
                if h and _process_name(h) == GAME_EXE:
                    last_game = h
                    continue
                if last_game and self._ours(h) and _u32.IsWindow(last_game):
                    self._give_back(last_game)
            except Exception:
                pass

    def _give_back(self, game) -> None:  # pragma: no cover - Windows only
        # SetForegroundWindow is allowed for the process that has the input now; attach to its
        # thread for the call so the switch is not refused.
        me = _k32.GetCurrentThreadId()
        fg = _u32.GetWindowThreadProcessId(_u32.GetForegroundWindow(), None)
        attached = bool(fg and fg != me and _u32.AttachThreadInput(me, fg, True))
        try:
            if _u32.SetForegroundWindow(game):
                self.bounced += 1
        finally:
            if attached:
                _u32.AttachThreadInput(me, fg, False)


class Fence:
    """The cockpit lock's mouse fence: ClipCursor to every screen but the Edge one, kept while the
    lock is on. Only when nothing else holds the cursor (a game in full screen fences it itself),
    and the fence is let go when the lock goes off or something else takes the cursor over."""

    def __init__(self) -> None:
        self.on = False
        self.rect: tuple[int, int, int, int] | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def set(self, on: bool, edge_rect: tuple[int, int, int, int] | None) -> bool:
        self.on = bool(on)
        if not IS_WINDOWS:
            return False
        if not on:
            self._stop.set()
            self._release()
            return False
        virtual = _virtual_rect()
        self.rect = fence_rect(virtual, edge_rect) if virtual and edge_rect else None
        if not self.rect:
            return False
        self._stop.clear()
        if not (self._thread and self._thread.is_alive()):
            self._thread = threading.Thread(target=self._run, name="edge-fence", daemon=True)
            self._thread.start()
        return True

    def _run(self) -> None:  # pragma: no cover - Windows only
        while not self._stop.wait(0.5):
            try:
                cur = _clip_rect()
                virt = _virtual_rect()
                if self.rect and cur and virt and cur == virt:
                    _clip(self.rect)
            except Exception:
                pass

    def _release(self) -> None:  # pragma: no cover - Windows only
        try:
            if self.rect and _clip_rect() == self.rect:
                _u32.ClipCursor(None)
        except Exception:
            pass
        self.rect = None


def _virtual_rect():  # pragma: no cover - Windows only
    try:
        x, y = _u32.GetSystemMetrics(76), _u32.GetSystemMetrics(77)
        w, h = _u32.GetSystemMetrics(78), _u32.GetSystemMetrics(79)
        return (x, y, x + w, y + h)
    except Exception:
        return None


def _clip_rect():  # pragma: no cover - Windows only
    r = wintypes.RECT()
    if not _u32.GetClipCursor(ctypes.byref(r)):
        return None
    return (r.left, r.top, r.right, r.bottom)


def _clip(rect) -> None:  # pragma: no cover - Windows only
    r = wintypes.RECT(*rect)
    _u32.ClipCursor(ctypes.byref(r))


# ------------------------------------------------------------------ any screen, any shape (0.45.0)

# How wide each is for its height. "wide" is the Xeneon Edge's own 32:9, "upright" a phone's.
SHAPES = {"wide": 32 / 9, "standard": 16 / 9, "upright": 9 / 16}
MIN_W, MIN_H = 420, 260


def shape_rect(work: tuple[int, int, int, int], shape: str) -> tuple[int, int, int, int]:
    """A window of this shape in the middle of a screen's free area: as (left, top, right, bottom).
    It takes 85 % of the side it meets first, or 60 % of the width for the standard shape, so there
    is something left of the screen to put beside it."""
    left, top, right, bottom = work
    w, h, ratio = right - left, bottom - top, SHAPES.get(shape, SHAPES["standard"])
    ww = min(w * (0.6 if shape == "standard" else 0.85), h * 0.85 * ratio)
    ww = min(w, max(MIN_W, int(ww)))
    hh = min(h, max(MIN_H, int(ww / ratio)))
    x, y = left + (w - ww) // 2, top + (h - hh) // 2
    return (x, y, x + ww, y + hh)


def good_rect(r) -> tuple[int, int, int, int] | None:
    """A kept place read back from a file, or None when it is not one."""
    if not isinstance(r, (list, tuple)) or len(r) != 4 or not all(isinstance(v, int) and not isinstance(v, bool) for v in r):
        return None
    left, top, right, bottom = r
    if right - left < 160 or bottom - top < 120 or max(abs(v) for v in r) > 60000:
        return None
    return (left, top, right, bottom)


def still_seen(rect: tuple[int, int, int, int], screens: list) -> bool:
    """Is enough of the window's top edge on a screen to take hold of it? screens: free areas."""
    left, top, right, _ = rect
    for a, b, c, d in screens:
        if min(right, c) - max(left, a) >= 120 and b - 8 <= top <= d - 40:
            return True
    return False


def monitors() -> list[dict]:
    """Every screen: {"rect", "work"} as (left, top, right, bottom); work leaves out the taskbar."""
    if not IS_WINDOWS:
        return []
    out: list[dict] = []
    try:  # pragma: no cover - Windows only
        class INFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
        four = lambda r: (r.left, r.top, r.right, r.bottom)  # noqa: E731
        kind = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

        def each(hmon, _dc, _rect, _data):
            i = INFO()
            i.cbSize = ctypes.sizeof(INFO)
            if _u32.GetMonitorInfoW(wintypes.HANDLE(hmon), ctypes.byref(i)):
                out.append({"rect": four(i.rcMonitor), "work": four(i.rcWork)})
            return 1
        _u32.EnumDisplayMonitors(None, None, kind(each), 0)
    except Exception as e:
        log.debug("monitors: %s", e)
    return out


def monitor_of(rect, screens: list[dict]) -> dict | None:
    """The screen a window is on: the one that holds most of it, else the nearest."""
    if not rect or not screens:
        return None
    left, top, right, bottom = rect

    def rank(m):
        a, b, c, d = m["rect"]
        over = max(0, min(right, c) - max(left, a)) * max(0, min(bottom, d) - max(top, b))
        dx, dy = (left + right) / 2 - (a + c) / 2, (top + bottom) / 2 - (b + d) / 2
        return (over, -(dx * dx + dy * dy))
    return max(screens, key=rank)


def client_width(hwnd) -> int | None:
    """How many screen pixels wide the window is inside its frame: the page's own width."""
    if not IS_WINDOWS or not hwnd:
        return None
    try:  # pragma: no cover - Windows only
        r = wintypes.RECT()
        return int(r.right - r.left) if _u32.GetClientRect(hwnd, ctypes.byref(r)) else None
    except Exception:
        return None


def move_window(hwnd, rect) -> bool:
    """Puts a window there without taking the focus from the game."""
    if not IS_WINDOWS or not hwnd or not rect:
        return False
    try:  # pragma: no cover - Windows only
        left, top, right, bottom = (int(v) for v in rect)
        # SWP_NOZORDER | SWP_NOACTIVATE
        return bool(_u32.SetWindowPos(hwnd, None, left, top, right - left, bottom - top, 0x0004 | 0x0010))
    except Exception as e:
        log.debug("move window: %s", e)
        return False


def window_rect(hwnd):
    if not IS_WINDOWS or not hwnd:
        return None
    try:  # pragma: no cover - Windows only
        r = wintypes.RECT()
        if not _u32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        return (r.left, r.top, r.right, r.bottom)
    except Exception:
        return None


def process_started(channel_folder) -> float | None:
    """When the running StarCitizen.exe started (epoch seconds), None when it is not running."""
    try:
        import psutil
        for p in psutil.process_iter(["name", "create_time"]):
            if (p.info.get("name") or "").lower() == GAME_EXE:
                return float(p.info.get("create_time") or 0) or None
    except Exception:
        return None
    return None


def read_lines_in_log(log_path, max_bytes: int = 4 << 20) -> bool | None:
    """Whether the game's Game.log says it read the telemetry lines from USER.cfg ("[User CFG]
    ... grpc.client.server" or "server.game.telemetry"). None when there is no log."""
    try:
        with open(log_path, "rb") as fh:
            data = fh.read(max_bytes)
    except OSError:
        return None
    text = data.decode("utf-8", "replace").lower()
    if "user cfg" not in text:
        return False
    for line in text.splitlines():
        if "user cfg" in line and ("grpc.client.server" in line or "server.game.telemetry" in line):
            return True
    return False
