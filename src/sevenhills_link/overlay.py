"""A short banner over the game (0.44.0): the rock you scanned, an SOS, a refinery job that is done.

One window of our own, above the game: layered, click-through, never activated, not in Alt+Tab, and
kept out of screen capture like the Edge windows. Nothing is drawn into the game or read from it.
It needs Star Citizen in Borderless (or Windowed): Windows lets nothing show over exclusive
Fullscreen. Off until the member switches it on (Settings → Edge screen → Banner over the game).

The picture is made with Pillow and handed to Windows as it is (UpdateLayeredWindow), so there is no
web view above the game. `picture()` is plain Python and tested everywhere; the window is Windows only.
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
TITLE = "7Hills Link banner"
TONES = {"gold": (240, 180, 67), "red": (232, 86, 74), "green": (74, 222, 128), "blue": (125, 211, 252)}
MAX_S = 20.0
WIDTH = 520


def clean(title, text="", tone="gold", seconds=6.0) -> dict | None:
    """A banner as it is shown, or None when it says nothing."""
    t = " ".join(str(title or "").split())[:60]
    if not t:
        return None
    try:
        s = float(seconds)
    except (TypeError, ValueError):
        s = 6.0
    return {"title": t, "text": " ".join(str(text or "").split())[:110], "tone": tone if tone in TONES else "gold",
            "seconds": min(MAX_S, max(2.0, s))}


def _font(size: int, bold: bool):
    from PIL import ImageFont
    names = ("seguisb.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf") if bold else ("segoeui.ttf", "DejaVuSans.ttf")
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


def picture(b: dict, scale: float = 1.0):
    """The banner as an RGBA picture."""
    from PIL import Image, ImageDraw
    k = max(0.75, min(2.5, scale))
    big, small = _font(round(24 * k), True), _font(round(15 * k), False)
    w, h = round(WIDTH * k), round((78 if b["text"] else 52) * k)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    tone = TONES[b["tone"]]
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=round(8 * k), fill=(13, 13, 13, 214), outline=(*tone, 235), width=max(1, round(1.6 * k)))
    d.rectangle((round(10 * k), round(12 * k), round(14 * k), h - round(12 * k)), fill=(*tone, 255))

    def fit(text, font, room):
        while text and d.textlength(text, font=font) > room:
            text = text[:-2].rstrip() + "…" if len(text) > 2 else ""
        return text
    room = w - round(42 * k)
    d.text((round(26 * k), round(10 * k)), fit(b["title"], big, room), font=big, fill=(255, 255, 255, 255))
    if b["text"]:
        d.text((round(26 * k), round(46 * k)), fit(b["text"], small, room), font=small, fill=(222, 222, 222, 255))
    return img


class Banner:
    """show() from any thread. One banner at a time; a newer one takes its place."""

    def __init__(self, enabled=lambda: False) -> None:
        self._enabled = enabled
        self._q: queue.Queue = queue.Queue(maxsize=8)
        self._thread: threading.Thread | None = None
        self.last: dict | None = None
        self.error: str | None = None

    def show(self, title, text="", tone="gold", seconds=6.0) -> dict:
        b = clean(title, text, tone, seconds)
        if not b:
            return {"ok": False, "error": "Nothing to show"}
        if not self._enabled():
            return {"ok": False, "error": "The banner is off in 7Hills Link (Settings, Edge screen)"}
        self.last = {**b, "at": time.time()}
        if not IS_WINDOWS:
            return {"ok": False, "error": "Windows only"}
        try:
            self._q.put_nowait(b)
        except queue.Full:
            pass
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="overlay", daemon=True)
            self._thread.start()
        return {"ok": True}

    # ------------------------------------------------------------ the window

    def _run(self) -> None:  # pragma: no cover - Windows only
        try:
            from . import edgekit
            win = _Window()
            shown_until = 0.0
            while True:
                try:
                    b = self._q.get(timeout=0.1)
                    while not self._q.empty():
                        b = self._q.get_nowait()
                    game = edgekit.game_window()
                    if game is None:
                        continue               # only while Star Citizen is in front
                    win.paint(picture(b, win.scale(game)), edgekit.window_rect(game))
                    shown_until = time.time() + b["seconds"]
                except queue.Empty:
                    pass
                win.pump()
                if shown_until and (time.time() > shown_until or edgekit.game_window() is None):
                    win.hide()
                    shown_until = 0.0
        except Exception as e:  # noqa: BLE001 - the banner must never take Link down
            self.error = str(e)[:160]
            log.warning("banner: %s", e)


class _Window:  # pragma: no cover - Windows only
    """A layered, click-through, topmost window that never takes the focus."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes
        self.c, self.w = ctypes, wintypes
        self.u, self.g = ctypes.windll.user32, ctypes.windll.gdi32
        for f, res, args in (
            (self.u.CreateWindowExW, wintypes.HWND, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                                     ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]),
            (self.u.GetDC, wintypes.HDC, [wintypes.HWND]), (self.u.ReleaseDC, ctypes.c_int, [wintypes.HWND, wintypes.HDC]),
            (self.g.CreateCompatibleDC, wintypes.HDC, [wintypes.HDC]), (self.g.SelectObject, wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]),
            (self.g.DeleteObject, wintypes.BOOL, [wintypes.HGDIOBJ]), (self.g.DeleteDC, wintypes.BOOL, [wintypes.HDC]),
            (self.g.CreateDIBSection, wintypes.HBITMAP, [wintypes.HDC, wintypes.LPVOID, wintypes.UINT, ctypes.POINTER(wintypes.LPVOID), wintypes.HANDLE, wintypes.DWORD]),
        ):
            f.restype, f.argtypes = res, args
        # LAYERED | TRANSPARENT | TOPMOST | NOACTIVATE | TOOLWINDOW, on Windows' own "Static" class.
        ex = 0x00080000 | 0x00000020 | 0x00000008 | 0x08000000 | 0x00000080
        self.h = self.u.CreateWindowExW(ex, "Static", TITLE, 0x80000000, 0, 0, 10, 10, None, None, None, None)
        if not self.h:
            raise OSError("no window")
        from . import edgekit
        edgekit.set_capture_hidden(self.h, True)

    def scale(self, game) -> float:
        from . import edgekit
        r = edgekit.window_rect(game)
        return (r[3] - r[1]) / 1080 if r else 1.0

    def paint(self, img, rect) -> None:
        c, w = self.c, self.w
        iw, ih = img.size
        # Windows wants BGRA with the colours already multiplied by the alpha.
        px = bytearray(img.tobytes("raw", "BGRA"))
        for i in range(0, len(px), 4):
            a = px[i + 3]
            if a != 255:
                px[i] = px[i] * a // 255
                px[i + 1] = px[i + 1] * a // 255
                px[i + 2] = px[i + 2] * a // 255

        class BMI(c.Structure):
            _fields_ = [("size", w.DWORD), ("w", w.LONG), ("h", w.LONG), ("planes", w.WORD), ("bits", w.WORD), ("comp", w.DWORD),
                        ("img", w.DWORD), ("xp", w.LONG), ("yp", w.LONG), ("used", w.DWORD), ("imp", w.DWORD)]

        class BLEND(c.Structure):
            _fields_ = [("op", c.c_byte), ("flags", c.c_byte), ("alpha", c.c_ubyte), ("fmt", c.c_byte)]
        screen = self.u.GetDC(None)
        mem = self.g.CreateCompatibleDC(screen)
        bits = w.LPVOID()
        bmi = BMI(c.sizeof(BMI), iw, -ih, 1, 32, 0, 0, 0, 0, 0, 0)
        bmp = self.g.CreateDIBSection(mem, c.byref(bmi), 0, c.byref(bits), None, 0)
        old = self.g.SelectObject(mem, bmp)
        c.memmove(bits, bytes(px), len(px))
        x = (rect[0] + rect[2] - iw) // 2 if rect else 100
        y = rect[1] + round((rect[3] - rect[1]) * 0.07) if rect else 60
        pos, size, zero = w.POINT(x, y), w.SIZE(iw, ih), w.POINT(0, 0)
        blend = BLEND(0, 0, 255, 1)
        self.u.UpdateLayeredWindow(self.h, screen, c.byref(pos), c.byref(size), mem, c.byref(zero), 0, c.byref(blend), 2)
        self.u.ShowWindow(self.h, 4)                                   # show, do not activate
        self.u.SetWindowPos(self.h, w.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        self.g.SelectObject(mem, old)
        self.g.DeleteObject(bmp)
        self.g.DeleteDC(mem)
        self.u.ReleaseDC(None, screen)

    def hide(self) -> None:
        self.u.ShowWindow(self.h, 0)

    def pump(self) -> None:
        msg = self.w.MSG()
        while self.u.PeekMessageW(self.c.byref(msg), None, 0, 0, 1):
            self.u.TranslateMessage(self.c.byref(msg))
            self.u.DispatchMessageW(self.c.byref(msg))
