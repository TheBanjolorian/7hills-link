"""A short banner over the game (0.44.0): the rock you scanned, an SOS, a refinery job that is done.

One window of our own, above the game: layered, click-through, never activated, not in Alt+Tab, and
kept out of screen capture like Cockpit. Nothing is drawn into the game or read from it.
It needs Star Citizen in Borderless (or Windowed): Windows lets nothing show over exclusive
Fullscreen. Off until the member switches it on (Settings → Cockpit → Banner over the game).

0.60.0: the big one, SPLASH and DESTROYED (killfeed.py), in the same window: BIG_S seconds, fading in and
out, with a switch of its own (Settings → Cockpit → Kills over the game).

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
BIG_W = 1000            # at 1080 lines of game
BIG_S = 2.5
FADE_S = 0.2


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


def _barlow(size: int, weight: int):
    """The app's own condensed letters; Windows' bold where they cannot be read."""
    from PIL import ImageFont
    from .paths import resource
    try:
        return ImageFont.truetype(str(resource(f"ui/fonts/barlow-condensed-latin-{weight}.woff2")), size)
    except (OSError, ImportError):
        return _font(size, True)


def clean_big(v) -> dict | None:
    """killfeed.view() as it is shown, or None."""
    if not isinstance(v, dict) or not str(v.get("word") or "").strip():
        return None

    def text(key, room):
        return " ".join(str(v.get(key) or "").split())[:room]
    tone = v.get("tone")
    return {"word": text("word", 14), "line": text("line", 70), "org": text("org", 14), "text": text("text", 110),
            "tone": tone if tone in TONES else "green"}


def big_picture(b: dict, scale: float = 1.0):
    """SPLASH: the word large in its colour, who under it with the org in gold, then the rest."""
    from PIL import Image, ImageDraw, ImageFilter
    k = max(0.6, min(2.5, scale))
    w, h = round(BIG_W * k), round(290 * k)
    tone = TONES[b["tone"]]
    # A dark band and a line over and under it, all fading out to the sides.
    side = Image.new("L", (w, 1))
    edge = w * 0.22
    side.putdata([round(255 * min(1.0, x / edge, (w - 1 - x) / edge)) for x in range(w)])
    img = Image.new("RGBA", (w, h), (13, 13, 13, 0))
    img.putalpha(side.point(lambda a: a * 214 // 255).resize((w, h)))
    line = max(2, round(3 * k))
    bar = Image.new("RGBA", (w, line), (*tone, 255))
    bar.putalpha(side.resize((w, line)))
    img.paste(bar, (0, 0))
    img.paste(bar, (0, h - line))

    d = ImageDraw.Draw(img)
    room = w * 0.92

    def fitted(text, size, weight):
        f = _barlow(round(size * k), weight)
        wide = d.textlength(text, font=f)
        return f if wide <= room else _barlow(max(8, int(size * k * room / wide)), weight)
    word = fitted(b["word"], 160, 700)
    at = (w / 2, 90 * k)
    glow = Image.new("RGBA", (w, h), (*tone, 0))
    ImageDraw.Draw(glow).text(at, b["word"], font=word, anchor="mm", fill=(*tone, 120))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(14 * k)))
    d.text(at, b["word"], font=word, anchor="mm", fill=(*tone, 255))
    org = f" [{b['org']}]" if b["org"] else ""
    who = fitted(b["line"] + org, 46, 700)
    x = (w - d.textlength(b["line"] + org, font=who)) / 2
    y = 200 * k
    d.text((x, y), b["line"], font=who, anchor="lm", fill=(255, 255, 255, 255))
    if org:
        d.text((x + d.textlength(b["line"], font=who), y), org, font=who, anchor="lm", fill=(*TONES["gold"], 255))
    if b["text"]:
        d.text((w / 2, 250 * k), b["text"], font=fitted(b["text"], 27, 500), anchor="mm", fill=(225, 225, 225, 255))
    return img


def fade(since: float, left: float) -> int:
    """How solid the big one is, 0 to 255, this long after it came and before it goes."""
    return max(0, min(255, round(255 * min(since / FADE_S, left / FADE_S, 1.0))))


class Banner:
    """show() and big() from any thread. One at a time; a newer one takes its place, but a small line
    waits until a big one has gone."""

    def __init__(self, enabled=lambda: False, big_enabled=lambda: False) -> None:
        self._enabled = enabled
        self._big_enabled = big_enabled
        self._q: queue.Queue = queue.Queue(maxsize=8)
        self._thread: threading.Thread | None = None
        self.last: dict | None = None
        self.error: str | None = None

    def show(self, title, text="", tone="gold", seconds=6.0) -> dict:
        b = clean(title, text, tone, seconds)
        if not b:
            return {"ok": False, "error": "Nothing to show"}
        if not self._enabled():
            return {"ok": False, "error": "The banner is off in 7Hills Link (Settings, Cockpit)"}
        self.last = {**b, "at": time.time()}
        return self._put(b)

    def big(self, key: str, v: dict, new: bool = True) -> dict:
        """SPLASH and DESTROYED. `new=False` redraws the one with this key while it is up (7Net named
        the org), and never brings it back."""
        b = clean_big(v)
        if not b:
            return {"ok": False, "error": "Nothing to show"}
        if not self._big_enabled():
            return {"ok": False, "error": "Kills over the game are off in 7Hills Link (Settings, Cockpit)"}
        self.last = {**b, "at": time.time()}
        return self._put({**b, "big": str(key), "new": bool(new), "seconds": BIG_S})

    def _put(self, b: dict) -> dict:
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
            show = Showing()
            while True:
                try:
                    show.add(self._q.get(timeout=0.03 if show.big else 0.1), time.time())
                    while not self._q.empty():
                        show.add(self._q.get_nowait(), time.time())
                except queue.Empty:
                    pass
                game = edgekit.game_window()           # only while Star Citizen is in front
                what, alpha = show.step(time.time(), game is not None)
                if what == "paint":
                    b = show.now
                    make = big_picture if b.get("big") else picture
                    win.paint(make(b, win.scale(game)), edgekit.window_rect(game), alpha, 0.10 if b.get("big") else 0.07)
                elif what == "fade":
                    win.fade(alpha)
                elif what == "hide":
                    win.hide()
                win.pump()
        except Exception as e:  # noqa: BLE001 - the banner must never take Link down
            self.error = str(e)[:160]
            log.warning("banner: %s", e)


def premultiplied(img) -> bytes:
    """BGRA with the colours multiplied by the alpha, by Pillow itself: the big one is a million pixels."""
    from PIL import Image, ImageChops
    red, green, blue, a = img.split()
    return Image.merge("RGBA", [ImageChops.multiply(x, a) for x in (blue, green, red)] + [a]).tobytes()


class Showing:
    """What is up now and what waits, without the window: add() what came, step() says what to do."""

    def __init__(self) -> None:
        self.now: dict | None = None
        self.next: dict | None = None
        self._from = self._until = 0.0
        self._draw = False
        self._alpha = -1

    @property
    def big(self) -> bool:
        return bool(self.now and self.now.get("big"))

    def add(self, b: dict, t: float) -> None:
        key = b.get("big")
        if key and not b.get("new"):
            for at, had in (("now", self.now), ("next", self.next)):
                if had and had.get("big") == key:
                    setattr(self, at, b if at == "now" else {**b, "new": True})
                    self._draw = self._draw or at == "now"
            return
        if self.big and t < self._until and not key:
            self.next = b                      # the small line waits for the big one
            return
        self._start(b, t)

    def _start(self, b: dict, t: float) -> None:
        self.now, self._from, self._until, self._draw, self._alpha = b, t, t + b["seconds"], True, -1

    def step(self, t: float, in_front: bool) -> tuple[str | None, int]:
        if self.now and (t >= self._until or not in_front):
            waiting, self.now, self.next = self.next if in_front else None, None, None
            if not waiting:
                return "hide", 0
            self._start(waiting, t)
        if not self.now:
            return None, 0
        a = fade(max(0.03, t - self._from), self._until - t) if self.big else 255
        if self._draw:
            self._draw, self._alpha = False, a
            return "paint", a
        if a != self._alpha:
            self._alpha = a
            return "fade", a
        return None, a


class _Window:  # pragma: no cover - Windows only
    """A layered, click-through, topmost window that never takes the focus."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes
        self.c, self.w = ctypes, wintypes
        self._last: tuple | None = None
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

    def paint(self, img, rect, alpha: int = 255, down: float = 0.07) -> None:
        iw, ih = img.size
        x = (rect[0] + rect[2] - iw) // 2 if rect else 100
        y = rect[1] + round((rect[3] - rect[1]) * down) if rect else 60
        # Windows wants BGRA with the colours already multiplied by the alpha.
        self._last = (premultiplied(img), iw, ih, x, y)
        self._put(*self._last, alpha)
        self.u.ShowWindow(self.h, 4)                                   # show, do not activate
        self.u.SetWindowPos(self.h, self.w.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def _put(self, px: bytes, iw: int, ih: int, x: int, y: int, alpha: int) -> None:
        c, w = self.c, self.w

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
        c.memmove(bits, px, len(px))
        pos, size, zero = w.POINT(x, y), w.SIZE(iw, ih), w.POINT(0, 0)
        blend = BLEND(0, 0, alpha, 1)
        self.u.UpdateLayeredWindow(self.h, screen, c.byref(pos), c.byref(size), mem, c.byref(zero), 0, c.byref(blend), 2)
        self.g.SelectObject(mem, old)
        self.g.DeleteObject(bmp)
        self.g.DeleteDC(mem)
        self.u.ReleaseDC(None, screen)

    def fade(self, alpha: int) -> None:
        """The same picture, more or less solid."""
        if self._last:
            self._put(*self._last, alpha)

    def hide(self) -> None:
        self.u.ShowWindow(self.h, 0)

    def pump(self) -> None:
        msg = self.w.MSG()
        while self.u.PeekMessageW(self.c.byref(msg), None, 0, 0, 1):
            self.u.TranslateMessage(self.c.byref(msg))
            self.u.DispatchMessageW(self.c.byref(msg))
