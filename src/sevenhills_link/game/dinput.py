"""Game controllers read through DirectInput 8, shared (0.35.0).

Star Citizen reads joysticks through DirectInput: the GUID in actionmaps.xml is DirectInput's
product GUID, and the game's axis names (x, y, z, rotx, roty, rotz, slider1, slider2) are the
fields of DirectInput's joystick state. Reading the same API gives Link the game's own names and
numbers: a panel with two sliders has slider1 and slider2 here as in the game (SDL, used before,
called them its first and second axis, "x" and "y").

Every device is opened non-exclusively and in the background. Link only looks, and never stands
in the way of the game, Joystick Gremlin or anything else. SDL took each device exclusively.

The COM calls are made from one thread, the reader's. Elsewhere than Windows, or when DirectInput
cannot be created, Reader() raises and the caller falls back to SDL.

The parts that do not touch Windows (normalizing, hats, what counts as a deliberate move) are
plain functions and classes, tested on any platform.
"""

from __future__ import annotations

import ctypes
import sys
import time

IS_WINDOWS = sys.platform == "win32"

# The game's names for the eight axes of DirectInput's joystick state, in that order.
AXES = ["x", "y", "z", "rotx", "roty", "rotz", "slider1", "slider2"]
POVS = 4
BUTTONS = 128
RANGE = 65535                 # every axis is set to 0 .. 65535
MOVE = 0.4                    # of the full travel: a deliberate move on a card, not noise
SWEEP = 0.6                   # of the full travel: the editor takes an axis that moved this far


def norm(raw: int) -> float:
    """0 .. 65535 -> -1.0 .. 1.0"""
    return max(-1.0, min(1.0, (int(raw) - RANGE / 2) / (RANGE / 2)))


def pov_dir(value: int) -> str | None:
    """A hat's angle in hundredths of a degree -> the game's word for it; None when centred.
    A diagonal counts as the direction clockwise from it (45 degrees is right)."""
    v = int(value) & 0xFFFFFFFF
    if (v & 0xFFFF) == 0xFFFF or v >= 36000:
        return None
    if v >= 31500 or v < 4500:
        return "up"
    if v < 13500:
        return "right"
    if v < 22500:
        return "down"
    return "left"


class Tracker:
    """Turns one device's successive states into events: a button or hat pressed, an axis moved
    well away from where it rested. The first state only sets the starting point."""

    def __init__(self) -> None:
        self.buttons: list[bool] | None = None
        self.hats: list[str | None] | None = None
        self.rest: list[float | None] | None = None
        self.axes: list[float | None] = [None] * len(AXES)

    def feed(self, axes: list[float | None], hats: list[str | None], buttons: list[bool]) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        self.axes = list(axes)
        if self.buttons is None:
            self.buttons, self.hats, self.rest = list(buttons), list(hats), list(axes)
            return out
        for i, (was, now) in enumerate(zip(self.buttons, buttons)):
            if now and not was:
                out.append(("button", f"button{i + 1}"))
        for i, (was, now) in enumerate(zip(self.hats or [], hats)):
            if now and now != was:
                out.append(("hat", f"hat{i + 1}_{now}"))
        rest = self.rest or [None] * len(AXES)
        for i, v in enumerate(axes):
            if v is None:
                continue
            r = rest[i] if i < len(rest) else None
            if r is None:
                rest[i] = v
            elif abs(v - r) * 0.5 >= MOVE:       # values are -1 .. 1: half the difference is the travel
                out.append(("axis", AXES[i]))
                rest[i] = v
        self.buttons, self.hats, self.rest = list(buttons), list(hats), rest
        return out


class Rescan:
    """When to ask DirectInput for the list of devices again (0.36.1).

    Until 0.36.0 the readers enumerated every 2 seconds. IDirectInput8::EnumDevices asks
    every attached device over USB, takes longer the more devices there are, and is a known
    source of hitches in a running game. Now the list is asked again only when it can have
    changed:
      - Windows' own list of input devices is not what it was (a stick came or went),
      - an open device stopped answering (then after RETRY_S, and twice as long each time
        it still does not answer),
      - or SAFETY_S have passed, for whatever the two above miss.
    When Windows' list cannot be read (signature None) it is every RETRY_S, as before.

    `signature` is a callable giving something comparable, or None. Plain logic, no Windows."""

    RETRY_S = 2.0
    CHECK_S = 1.0
    SAFETY_S = 60.0

    def __init__(self, signature=None) -> None:
        self._signature = signature or (lambda: None)
        self._sig = None
        self._scan_at: float | None = None
        self._check_at = 0.0
        self._lost = False
        self._streak = 0               # looks in a row made for a device that did not answer
        self.scans = 0

    def lost(self) -> None:
        """An open device did not answer."""
        self._lost = True

    def due(self, now: float | None = None) -> bool:
        """True when the caller should enumerate now; it is then counted as done."""
        now = time.monotonic() if now is None else now
        if self._scan_at is None:
            return self._done(now, self._read())
        since = now - self._scan_at
        if now - self._check_at >= self.CHECK_S:
            self._check_at = now
            sig = self._read()
            if sig is None:
                if since >= self.RETRY_S:
                    return self._done(now, None)
            elif sig != self._sig:
                return self._done(now, sig)
        if self._lost and since >= min(self.RETRY_S * 2 ** self._streak, self.SAFETY_S):
            return self._done(now, self._read(), for_lost=True)
        if since >= self.SAFETY_S:
            return self._done(now, self._read())
        return False

    def _read(self):
        try:
            return self._signature()
        except Exception:  # noqa: BLE001 - not knowing is an answer: the old timer then
            return None

    def _done(self, now: float, sig, for_lost: bool = False) -> bool:
        self._scan_at = self._check_at = now
        self._sig = sig
        self._lost = False
        self._streak = self._streak + 1 if for_lost else 0
        self.scans += 1
        return True


def hid_signature():
    """Windows' list of input devices as something to compare, None when it cannot be read.
    GetRawInputDeviceList reads a list the system already keeps: no device is asked anything."""
    if not IS_WINDOWS:
        return None
    try:  # pragma: no cover - needs Windows
        from ctypes import wintypes

        class RAWINPUTDEVICELIST(ctypes.Structure):
            _fields_ = [("hDevice", wintypes.HANDLE), ("dwType", wintypes.DWORD)]

        fn = ctypes.windll.user32.GetRawInputDeviceList
        fn.restype = wintypes.UINT
        fn.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.UINT), wintypes.UINT)
        size = ctypes.sizeof(RAWINPUTDEVICELIST)
        n = wintypes.UINT(0)
        if fn(None, ctypes.byref(n), size) == 0xFFFFFFFF:
            return None
        if n.value == 0:
            return ()
        n.value += 8                          # room for one that arrives between the two calls
        arr = (RAWINPUTDEVICELIST * n.value)()
        got = fn(arr, ctypes.byref(n), size)
        if got == 0xFFFFFFFF:
            return None
        return tuple(sorted((int(arr[i].hDevice or 0), int(arr[i].dwType)) for i in range(got)))
    except Exception:  # noqa: BLE001
        return None


def product_ids(product_guid: str) -> tuple[int, int] | None:
    """(vendor, product) from a DirectInput product GUID: {PPPPVVVV-0000-0000-0000-504944564944}."""
    s = (product_guid or "").strip("{}")
    if len(s) < 8 or not s.upper().endswith("504944564944"):
        return None
    try:
        v = int(s[:8], 16)
    except ValueError:
        return None
    return v & 0xFFFF, (v >> 16) & 0xFFFF


# ------------------------------------------------------------------------- Windows: the COM layer

if IS_WINDOWS:  # pragma: no cover - needs Windows and DirectInput
    from ctypes import POINTER, Structure, WINFUNCTYPE, byref, c_long, c_ubyte, c_ulong, c_ushort, c_void_p, c_wchar, sizeof
    from ctypes import wintypes

    class GUID(Structure):
        _fields_ = [("Data1", c_ulong), ("Data2", c_ushort), ("Data3", c_ushort), ("Data4", c_ubyte * 8)]

    def _guid(s: str) -> GUID:
        h = s.strip("{}").replace("-", "")
        g = GUID()
        g.Data1, g.Data2, g.Data3 = int(h[0:8], 16), int(h[8:12], 16), int(h[12:16], 16)
        for i in range(8):
            g.Data4[i] = int(h[16 + 2 * i:18 + 2 * i], 16)
        return g

    def guid_str(g: GUID) -> str:
        d4 = bytes(g.Data4)
        return "{%08X-%04X-%04X-%s-%s}" % (g.Data1, g.Data2, g.Data3, d4[:2].hex().upper(), d4[2:].hex().upper())

    IID_IDirectInput8W = _guid("{BF798031-483A-4DA2-AA99-5D64ED369700}")
    _AXIS_GUIDS = [_guid("{A36D02E0-C9F3-11CF-BFC7-444553540000}"),   # X
                   _guid("{A36D02E1-C9F3-11CF-BFC7-444553540000}"),   # Y
                   _guid("{A36D02E2-C9F3-11CF-BFC7-444553540000}"),   # Z
                   _guid("{A36D02F4-C9F3-11CF-BFC7-444553540000}"),   # Rx
                   _guid("{A36D02F5-C9F3-11CF-BFC7-444553540000}"),   # Ry
                   _guid("{A36D02E3-C9F3-11CF-BFC7-444553540000}"),   # Rz
                   _guid("{A36D02E4-C9F3-11CF-BFC7-444553540000}"),   # Slider
                   _guid("{A36D02E4-C9F3-11CF-BFC7-444553540000}")]   # Slider
    _GUID_POV = _guid("{A36D02F2-C9F3-11CF-BFC7-444553540000}")

    DIRECTINPUT_VERSION = 0x0800
    DI8DEVCLASS_GAMECTRL = 4
    DIEDFL_ATTACHEDONLY = 0x1
    DISCL_NONEXCLUSIVE = 0x2
    DISCL_BACKGROUND = 0x8
    DIDFT_AXIS = 0x3
    DIDFT_BUTTON = 0xC
    DIDFT_POV = 0x10
    DIDFT_ANYINSTANCE = 0x00FFFF00
    DIDFT_OPTIONAL = 0x80000000
    DIDF_ABSAXIS = 0x1
    DIPH_DEVICE = 0
    DIPH_BYOFFSET = 1
    DIPROP_RANGE = 4
    DIPROP_GUIDANDPATH = 12
    HWND_MESSAGE = -3
    _AXIS_OFS = [4 * i for i in range(8)]
    _POV_OFS = [32 + 4 * i for i in range(POVS)]
    _BUTTON_OFS = 48

    class DIDEVICEINSTANCEW(Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("guidInstance", GUID), ("guidProduct", GUID),
                    ("dwDevType", wintypes.DWORD), ("tszInstanceName", c_wchar * 260),
                    ("tszProductName", c_wchar * 260), ("guidFFDriver", GUID),
                    ("wUsagePage", wintypes.WORD), ("wUsage", wintypes.WORD)]

    class DIOBJECTDATAFORMAT(Structure):
        _fields_ = [("pguid", POINTER(GUID)), ("dwOfs", wintypes.DWORD), ("dwType", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD)]

    class DIDATAFORMAT(Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("dwObjSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("dwDataSize", wintypes.DWORD), ("dwNumObjs", wintypes.DWORD),
                    ("rgodf", POINTER(DIOBJECTDATAFORMAT))]

    class STATE(Structure):
        _fields_ = [("axes", c_long * 8), ("pov", wintypes.DWORD * POVS), ("buttons", c_ubyte * BUTTONS)]

    class DIPROPHEADER(Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("dwHeaderSize", wintypes.DWORD), ("dwObj", wintypes.DWORD),
                    ("dwHow", wintypes.DWORD)]

    class DIPROPRANGE(Structure):
        _fields_ = [("diph", DIPROPHEADER), ("lMin", c_long), ("lMax", c_long)]

    class DIPROPGUIDANDPATH(Structure):
        _fields_ = [("diph", DIPROPHEADER), ("guidClass", GUID), ("wszPath", c_wchar * 260)]

    class DIDEVCAPS(Structure):
        _fields_ = [(n, wintypes.DWORD) for n in ("dwSize", "dwFlags", "dwDevType", "dwAxes", "dwButtons", "dwPOVs",
                                                  "dwFFSamplePeriod", "dwFFMinTimeResolution", "dwFirmwareRevision",
                                                  "dwHardwareRevision", "dwFFDriverVersion")]

    class DIDEVICEOBJECTINSTANCEW(Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("guidType", GUID), ("dwOfs", wintypes.DWORD),
                    ("dwType", wintypes.DWORD), ("dwFlags", wintypes.DWORD), ("tszName", c_wchar * 260),
                    ("dwFFMaxForce", wintypes.DWORD), ("dwFFForceResolution", wintypes.DWORD),
                    ("wCollectionNumber", wintypes.WORD), ("wDesignatorIndex", wintypes.WORD),
                    ("wUsagePage", wintypes.WORD), ("wUsage", wintypes.WORD), ("dwDimension", wintypes.DWORD),
                    ("wExponent", wintypes.WORD), ("wReportId", wintypes.WORD)]

    _ENUM_CB = WINFUNCTYPE(wintypes.BOOL, POINTER(DIDEVICEINSTANCEW), c_void_p)

    def _call(obj: c_void_p, index: int, *args, argtypes=()):
        """Calls method `index` of a COM object's vtable; returns the HRESULT as an unsigned int."""
        vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0]
        fn = WINFUNCTYPE(c_long, c_void_p, *argtypes)(vtbl[index])
        return fn(obj, *args) & 0xFFFFFFFF

    # IDirectInput8W
    _DI_RELEASE, _DI_CREATEDEVICE, _DI_ENUMDEVICES = 2, 3, 4
    # IDirectInputDevice8W
    _D_RELEASE, _D_GETCAPS, _D_GETPROPERTY, _D_SETPROPERTY = 2, 3, 5, 6
    _D_ACQUIRE, _D_UNACQUIRE, _D_GETSTATE, _D_SETFORMAT, _D_SETCOOP, _D_GETOBJECTINFO, _D_POLL = 7, 8, 9, 11, 13, 14, 25

    def _format():
        objs = []
        keep = []
        for g, ofs in zip(_AXIS_GUIDS, _AXIS_OFS):
            gp = ctypes.pointer(GUID.from_buffer_copy(g))
            keep.append(gp)
            objs.append((gp, ofs, DIDFT_AXIS | DIDFT_ANYINSTANCE | DIDFT_OPTIONAL))
        for ofs in _POV_OFS:
            gp = ctypes.pointer(GUID.from_buffer_copy(_GUID_POV))
            keep.append(gp)
            objs.append((gp, ofs, DIDFT_POV | DIDFT_ANYINSTANCE | DIDFT_OPTIONAL))
        for i in range(BUTTONS):
            objs.append((None, _BUTTON_OFS + i, DIDFT_BUTTON | DIDFT_ANYINSTANCE | DIDFT_OPTIONAL))
        arr = (DIOBJECTDATAFORMAT * len(objs))()
        for i, (gp, ofs, typ) in enumerate(objs):
            arr[i].pguid = gp if gp is not None else POINTER(GUID)()
            arr[i].dwOfs, arr[i].dwType, arr[i].dwFlags = ofs, typ, 0
        fmt = DIDATAFORMAT(sizeof(DIDATAFORMAT), sizeof(DIOBJECTDATAFORMAT), DIDF_ABSAXIS, sizeof(STATE), len(objs),
                           ctypes.cast(arr, POINTER(DIOBJECTDATAFORMAT)))
        return fmt, (arr, keep)

    class Device:
        def __init__(self, reader: "Reader", inst: "DIDEVICEINSTANCEW") -> None:
            self.instance = guid_str(inst.guidInstance)
            self.product_guid = guid_str(inst.guidProduct)
            self.name = (inst.tszProductName or inst.tszInstanceName or "Controller").strip()
            ids = product_ids(self.product_guid)
            self.vendor, self.product = ids if ids else (None, None)
            self.ptr = c_void_p()
            g = GUID.from_buffer_copy(inst.guidInstance)
            hr = _call(reader.di, _DI_CREATEDEVICE, byref(g), byref(self.ptr), None,
                       argtypes=(POINTER(GUID), POINTER(c_void_p), c_void_p))
            if hr != 0 or not self.ptr:
                raise OSError(f"CreateDevice {hr:#x}")
            try:
                hr = _call(self.ptr, _D_SETFORMAT, byref(reader.fmt), argtypes=(POINTER(DIDATAFORMAT),))
                if hr != 0:
                    raise OSError(f"SetDataFormat {hr:#x}")
                hr = _call(self.ptr, _D_SETCOOP, reader.hwnd, DISCL_NONEXCLUSIVE | DISCL_BACKGROUND,
                           argtypes=(wintypes.HWND, wintypes.DWORD))
                if hr != 0:
                    raise OSError(f"SetCooperativeLevel {hr:#x}")
                self.axes = []
                for name, ofs in zip(AXES, _AXIS_OFS):
                    if self._has(ofs):
                        self.axes.append(name)
                        rng = DIPROPRANGE()
                        rng.diph.dwSize, rng.diph.dwHeaderSize = sizeof(DIPROPRANGE), sizeof(DIPROPHEADER)
                        rng.diph.dwObj, rng.diph.dwHow = ofs, DIPH_BYOFFSET
                        rng.lMin, rng.lMax = 0, RANGE
                        _call(self.ptr, _D_SETPROPERTY, c_void_p(DIPROP_RANGE), byref(rng.diph),
                              argtypes=(c_void_p, POINTER(DIPROPHEADER)))
                self.hats = sum(1 for ofs in _POV_OFS if self._has(ofs))
                caps = DIDEVCAPS()
                caps.dwSize = sizeof(DIDEVCAPS)
                self.buttons = 0
                if _call(self.ptr, _D_GETCAPS, byref(caps), argtypes=(POINTER(DIDEVCAPS),)) == 0:
                    self.buttons = min(BUTTONS, int(caps.dwButtons))
                self.xinput = "IG_" in self._path().upper()
                _call(self.ptr, _D_ACQUIRE)
            except Exception:
                self.close()
                raise
            self.state = STATE()
            self.tracker = Tracker()

        def _has(self, ofs: int) -> bool:
            doi = DIDEVICEOBJECTINSTANCEW()
            doi.dwSize = sizeof(DIDEVICEOBJECTINSTANCEW)
            return _call(self.ptr, _D_GETOBJECTINFO, byref(doi), ofs, DIPH_BYOFFSET,
                         argtypes=(POINTER(DIDEVICEOBJECTINSTANCEW), wintypes.DWORD, wintypes.DWORD)) == 0

        def _path(self) -> str:
            p = DIPROPGUIDANDPATH()
            p.diph.dwSize, p.diph.dwHeaderSize = sizeof(DIPROPGUIDANDPATH), sizeof(DIPROPHEADER)
            p.diph.dwObj, p.diph.dwHow = 0, DIPH_DEVICE
            hr = _call(self.ptr, _D_GETPROPERTY, c_void_p(DIPROP_GUIDANDPATH), byref(p.diph),
                       argtypes=(c_void_p, POINTER(DIPROPHEADER)))
            return p.wszPath if hr == 0 else ""

        def read(self) -> tuple[list[float | None], list[str | None], list[bool]] | None:
            """The device's state now; None when it is gone."""
            for _ in range(2):
                _call(self.ptr, _D_POLL)
                hr = _call(self.ptr, _D_GETSTATE, sizeof(STATE), byref(self.state),
                           argtypes=(wintypes.DWORD, c_void_p))
                if hr == 0:
                    break
                if _call(self.ptr, _D_ACQUIRE) != 0:
                    return None
            else:
                return None
            st = self.state
            axes = [norm(st.axes[i]) if AXES[i] in self.axes else None for i in range(len(AXES))]
            hats = [pov_dir(st.pov[i]) for i in range(self.hats)]
            buttons = [bool(st.buttons[i] & 0x80) for i in range(self.buttons)]
            return axes, hats, buttons

        def close(self) -> None:
            if self.ptr:
                try:
                    _call(self.ptr, _D_UNACQUIRE)
                    _call(self.ptr, _D_RELEASE)
                except Exception:  # noqa: BLE001
                    pass
                self.ptr = c_void_p()

    class Reader:
        """DirectInput 8 with a message-only window for the cooperative level. One thread."""

        def __init__(self) -> None:
            kernel32, user32 = ctypes.windll.kernel32, ctypes.windll.user32
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            self.hinst = kernel32.GetModuleHandleW(None)
            user32.PeekMessageW.argtypes = (POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT)
            user32.TranslateMessage.argtypes = (POINTER(wintypes.MSG),)
            user32.DispatchMessageW.argtypes = (POINTER(wintypes.MSG),)
            user32.DestroyWindow.argtypes = (wintypes.HWND,)
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                               ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                               wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
            self.hwnd = user32.CreateWindowExW(0, "STATIC", "7HillsLinkSticks", 0, 0, 0, 0, 0,
                                               wintypes.HWND(HWND_MESSAGE), None, self.hinst, None)
            if not self.hwnd:
                raise OSError("no window for DirectInput")
            dinput8 = ctypes.windll.dinput8
            create = dinput8.DirectInput8Create
            create.restype = c_long
            create.argtypes = (wintypes.HINSTANCE, wintypes.DWORD, POINTER(GUID), POINTER(c_void_p), c_void_p)
            self.di = c_void_p()
            iid = GUID.from_buffer_copy(IID_IDirectInput8W)
            hr = create(self.hinst, DIRECTINPUT_VERSION, byref(iid), byref(self.di), None) & 0xFFFFFFFF
            if hr != 0 or not self.di:
                user32.DestroyWindow(self.hwnd)
                raise OSError(f"DirectInput8Create {hr:#x}")
            self.fmt, self._fmt_keep = _format()
            self.devices: dict[str, Device] = {}
            self.errors: dict[str, str] = {}
            self.rescan = Rescan(hid_signature)

        def enumerate(self) -> list[DIDEVICEINSTANCEW]:
            found: list[DIDEVICEINSTANCEW] = []

            def cb(pinst, _ref):
                try:
                    found.append(DIDEVICEINSTANCEW.from_buffer_copy(pinst.contents))
                except Exception:  # noqa: BLE001
                    pass
                return 1

            callback = _ENUM_CB(cb)
            _call(self.di, _DI_ENUMDEVICES, DI8DEVCLASS_GAMECTRL, callback, None, DIEDFL_ATTACHEDONLY,
                  argtypes=(wintypes.DWORD, _ENUM_CB, c_void_p, wintypes.DWORD))
            return found

        def scan(self) -> list[str]:
            """Opens new devices, drops gone ones; the instance GUIDs in DirectInput's order."""
            order = []
            seen = set()
            for inst in self.enumerate():
                key = guid_str(inst.guidInstance)
                seen.add(key)
                order.append(key)
                if key in self.devices or key in self.errors:
                    continue
                try:
                    self.devices[key] = Device(self, inst)
                except Exception as e:  # noqa: BLE001 - one odd device does not stop the others
                    self.errors[key] = str(e)[:120]
            for key in [k for k in self.devices if k not in seen]:
                self.devices.pop(key).close()
            for key in [k for k in self.errors if k not in seen]:
                self.errors.pop(key, None)
            self.order = [k for k in order if k in self.devices]
            return self.order

        def pump(self) -> None:
            user32 = ctypes.windll.user32
            msg = wintypes.MSG()
            while user32.PeekMessageW(byref(msg), self.hwnd, 0, 0, 1):
                user32.TranslateMessage(byref(msg))
                user32.DispatchMessageW(byref(msg))

        def close(self) -> None:
            for d in self.devices.values():
                d.close()
            self.devices = {}
            if self.di:
                try:
                    _call(self.di, _DI_RELEASE)
                except Exception:  # noqa: BLE001
                    pass
                self.di = c_void_p()
            if self.hwnd:
                ctypes.windll.user32.DestroyWindow(self.hwnd)
                self.hwnd = None
else:
    class Reader:  # type: ignore[no-redef]
        def __init__(self) -> None:
            raise OSError("DirectInput is only on Windows")


def describe(dev) -> dict:
    """A device as the rest of Link sees it (LiveSticks.sticks)."""
    return {"dev": dev.instance, "name": dev.name, "guid": dev.product_guid, "vendor": dev.vendor,
            "product": dev.product, "buttons": dev.buttons, "axes": list(dev.axes), "hats": dev.hats,
            "xinput": bool(getattr(dev, "xinput", False)), "via": "dinput"}


def selftest(path) -> int:
    """`7HillsLink.exe --sticks-test`: open DirectInput, list the game controllers with their axes,
    and for a few seconds what is pressed or moved. Written to sticks-test.json. Nothing is sent."""
    import json
    out: dict = {"ok": False, "devices": [], "events": [], "error": None}
    seconds = 8.0
    try:
        r = Reader()
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
        _write(path, out)
        return 1
    try:
        r.scan()
        out["devices"] = [describe(r.devices[k]) for k in r.order]
        out["open_errors"] = dict(r.errors)
        t0 = time.time()
        while time.time() - t0 < seconds:
            r.pump()
            for k in r.order:
                d = r.devices.get(k)
                st = d.read() if d else None
                if st is None:
                    continue
                for kind, inp in d.tracker.feed(*st):
                    out["events"].append({"t": round(time.time() - t0, 2), "device": d.name, "kind": kind, "input": inp})
            time.sleep(0.02)
        out["axes_now"] = {r.devices[k].name: {a: round(v, 3) for a, v in zip(AXES, r.devices[k].tracker.axes) if v is not None}
                           for k in r.order}
        out["ok"] = True
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
    finally:
        r.close()
    _write(path, out)
    return 0 if out["ok"] else 1


def _write(path, data) -> None:
    import json
    from pathlib import Path
    try:
        Path(path).write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError:
        pass
    print(json.dumps(data, indent=1))
