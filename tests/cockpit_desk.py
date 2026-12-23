"""A Windows desktop that is not there, for the tests of Cockpit (cockpit.py, edgewin.EdgeWindow):
screens, windows with a place, a style and an order, the game, and pywebview's create_window.

What it answers is what edgekit's Windows part answers there. On a real Windows the same things are
looked at by `--cockpit-test` in the build (cockpittest.py)."""

import itertools
import sys
from types import SimpleNamespace

from sevenhills_link import cockpit, edgekit, edgewin

EXE = edgekit.GAME_EXE
_ids = itertools.count(1000)


def screen(left, top, width, height, taskbar=48, main=False, mm=None):
    """One screen, as edgekit.monitors() tells it. The taskbar is on the main one."""
    rect = (left, top, left + width, top + height)
    return {"rect": rect, "work": (left, top, rect[2], rect[3] - (taskbar if main else 0)), "device": f"D{left},{top}", "main": main, "mm": mm}


FULL_HD = screen(0, 0, 1920, 1080, main=True, mm=527)
QHD = screen(0, 0, 2560, 1440, main=True, mm=597)
SIDE = screen(-1920, 0, 1920, 1080, mm=527)
EDGE = screen(0, 1440, 2560, 720, mm=355)
G9 = screen(2560, 0, 5120, 1440, mm=1193)          # a 32:9 monitor beside the main one


class Event:
    """pywebview's: `+=` adds a handler; "closing" is asked, the others are told."""

    def __init__(self):
        self.calls, self._set = [], False

    def __iadd__(self, f):
        self.calls.append(f)
        return self

    def is_set(self):
        return self._set

    def fire(self, *a):
        self._set = True
        return any([f(*a) is False for f in list(self.calls)])      # True: somebody said no


class Win:
    """A window: Link's own, one that pywebview made, the game's or somebody else's."""

    def __init__(self, desk, title, rect, exe="7hillslink.exe", **kw):
        self.desk, self.title, self.exe, self.kw = desk, title, exe, kw
        self.hwnd = next(_ids)
        self.rect = tuple(rect)
        self.visible, self.small, self.top, self.alive = not kw.get("hidden"), False, False, True
        self.playing = self.keyboard = None          # what it was dressed for (edgekit.dress)
        self.url = kw.get("url")
        self.cookies = True
        self.events = SimpleNamespace(**{n: Event() for n in ("closed", "closing", "shown", "loaded", "minimized", "restored", "maximized", "moved", "resized")})
        desk.windows.append(self)
        self.events.shown.fire()

    # ---- what pywebview's window can do

    def show(self):
        self.visible = True
        self.desk.raise_(self)
        self.desk.front = self                       # pywebview's own show() activates

    def restore(self):
        self.small = False

    def hide(self):
        self.visible = False
        if self.desk.front is self:
            self.desk.front = None

    def destroy(self):
        if self.alive and not self.events.closing.fire():
            self.gone()

    def gone(self):
        self.alive = self.visible = False
        self.desk.windows.remove(self)
        self.events.closed.fire()

    def load_url(self, url):
        self.url = url

    def get_current_url(self):
        return self.url

    def clear_cookies(self):
        self.cookies = False

    def evaluate_js(self, js):
        self.ran = js

    # ---- what the member does with it

    def cross(self):
        """Presses ✕."""
        self.destroy()

    def minimise(self):
        self.small = True
        self.events.minimized.fire()

    def arrive(self, url):
        """The page in it has become another one."""
        self.url = url
        self.events.loaded.fire()

    def drag(self, rect):
        self.rect = tuple(rect)
        self.events.moved.fire()


class Desk:
    def __init__(self, monkeypatch, tmp_path, *screens, scale=1.0):
        self.screens, self.k = list(screens or (QHD,)), scale
        self.windows: list[Win] = []                 # the last one lies on top
        self.front: Win | None = None
        self.game: Win | None = None
        self.tried: list[str] = []                   # addresses opened in the browser
        self.down = False                            # Windows is shutting down
        self.fail: Exception | None = None           # what create_window says instead
        monkeypatch.setattr("sevenhills_link.paths.data_dir", lambda: tmp_path)
        monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(create_window=self.create, screens=[self._plain(m) for m in self.screens]))
        for name in ("monitors", "screen_mm", "handle_of", "find_window", "window_rect", "client_width", "move_window", "dress", "show_quietly",
                     "set_topmost", "is_topmost", "is_visible", "on_screen", "is_minimised", "is_maximised", "game_frame", "in_front",
                     "shutting_down", "give_focus", "game_window"):
            monkeypatch.setattr(edgekit, name, getattr(self, name))
        monkeypatch.setattr(edgekit, "scale", lambda: self.k)
        monkeypatch.setattr(cockpit.Cockpit, "_game_now", lambda _self, now: self.game_frame())
        # Nothing waits, and nothing runs beside the test.
        monkeypatch.setattr(edgewin.time, "sleep", lambda s: None)
        monkeypatch.setattr(cockpit.threading, "Thread", Now)
        monkeypatch.setattr(cockpit.threading, "Timer", Later)
        Later.waiting.clear()

    @staticmethod
    def _plain(m):
        a, b, c, d = m["rect"]
        return SimpleNamespace(x=a, y=b, width=c - a, height=d - b)

    def plug(self, *screens):
        """These are the screens now. Windows on one that is gone are moved to the main one."""
        self.screens = list(screens)
        sys.modules["webview"].screens = [self._plain(m) for m in screens]
        for w in self.windows:
            if screens and not any(edgekit.overlap(w.rect, m["rect"]) for m in screens):
                a, b = screens[0]["work"][:2]
                w.rect = (a, b, a + w.rect[2] - w.rect[0], b + w.rect[3] - w.rect[1])

    # ---- pywebview

    def create(self, title, **kw):
        if self.fail:
            raise self.fail
        k = self.k
        w, h = kw.get("width", 800), kw.get("height", 600)
        x, y = kw.get("x", 100), kw.get("y", 100)
        win = Win(self, title, [round(v * k) for v in (x, y, x + w, y + h)], **kw)
        if win.visible and self.game_window() is None:
            self.front = win
        return win

    def raise_(self, win):
        self.windows.remove(win)
        self.windows.append(win)

    def win(self, title=edgewin.TITLE):
        return next((w for w in self.windows if w.title == title), None)

    # ---- the game

    def play(self, on=0, borderless=True, small=False):
        """The game starts, in front, on the screen with that number."""
        a, b, c, d = self.screens[on]["rect"]
        self.game = Win(self, "Star Citizen", (a, b, c, d) if borderless else (a + 200, b + 150, a + 1480, b + 870), exe=EXE)
        self.game.small = small
        self.front = self.game
        return self.game

    def stop_playing(self):
        self.game.gone()
        self.game = self.front = None

    # ---- edgekit

    def _at(self, hwnd):
        return next((w for w in self.windows if w.hwnd == hwnd), None) if hwnd else None

    def monitors(self):
        return self.screens

    def screen_mm(self, device):
        return next((m["mm"] for m in self.screens if m["device"] == device), None)

    def handle_of(self, window):
        return window.hwnd if window is not None and window.alive else None

    def find_window(self, title):
        w = self.win(title)
        return w.hwnd if w else None

    def window_rect(self, hwnd):
        w = self._at(hwnd)
        return (-32000, -32000, -31840, -31972) if w and w.small else w.rect if w else None

    def client_width(self, hwnd):
        w = self._at(hwnd)
        return w.rect[2] - w.rect[0] - 16 if w else None

    def move_window(self, hwnd, rect):
        w = self._at(hwnd)
        if w:
            w.rect = tuple(rect)
        return bool(w)

    def dress(self, hwnd, playing, keyboard=False):
        w = self._at(hwnd)
        if w:
            w.playing, w.keyboard = playing, keyboard
        return bool(w)

    def show_quietly(self, hwnd):
        w = self._at(hwnd)
        if w:
            w.visible, w.small = True, False
            self.raise_(w)
        return bool(w)

    def set_topmost(self, hwnd, on, under=None):
        w = self._at(hwnd)
        if w:
            w.top = on
            self.raise_(w)
            if not on and self._at(under):
                self.raise_(self._at(under))
        return bool(w)

    def is_topmost(self, hwnd):
        return bool(self._at(hwnd) and self._at(hwnd).top)

    def is_visible(self, hwnd):
        return bool(self._at(hwnd) and self._at(hwnd).visible)

    def is_minimised(self, hwnd):
        return bool(self._at(hwnd) and self._at(hwnd).small)

    def is_maximised(self, hwnd):
        return False

    def on_screen(self, hwnd):
        return self.is_visible(hwnd) and not self.is_minimised(hwnd)

    def game_frame(self):
        g = self.game
        return {"hwnd": g.hwnd, "pid": 77, "rect": None if g.small else g.rect} if g else None

    def in_front(self, pid):
        f = self.front
        return ("none", None) if f is None else ("game" if f is self.game else "other", f.hwnd)

    def shutting_down(self):
        return self.down

    def give_focus(self, hwnd):
        self.front = self._at(hwnd)
        return True

    def game_window(self):
        return self.game.hwnd if self.game and self.front is self.game else None


class Now:
    """A thread that has run when start() comes back. Loops that wait for the end are left out."""

    LOOPS = ("cockpit", "cockpit-door", "tray-lamp", "tray-title")

    def __init__(self, target=None, name="", args=(), kwargs=None, daemon=None):
        self._run, self.name = (lambda: target(*args, **(kwargs or {}))), name

    def start(self):
        if self.name not in self.LOOPS:
            self._run()

    def is_alive(self):
        return False


class Later:
    """A timer that waits for the test to say so: Later.run()."""

    waiting: list = []

    def __init__(self, seconds, target, args=(), kwargs=None):
        self._run, self.daemon = (lambda: target(*args, **(kwargs or {}))), True

    def start(self):
        self.waiting.append(self)

    def cancel(self):
        if self in self.waiting:
            self.waiting.remove(self)

    @classmethod
    def run(cls):
        waiting, cls.waiting[:] = list(cls.waiting), []
        for t in waiting:
            t._run()


class Prefs(dict):
    """prefs.Prefs without a file."""

    def set(self, key, value):
        self[key] = bool(value)

    def settle_cockpit(self, had_link, edge_screen):
        self["settled"] = (had_link, edge_screen)


class Core:
    def __init__(self, linked=True, member=True, **prefs):
        self.prefs = Prefs({"edge_window": True, "edge_on_top": True, "edge_focus_guard": True, "edge_hide_capture": True, **prefs})
        self.token = "tok" if linked else None
        self.linked, self.member, self.allowed = linked, {"id": "me"} if linked and member else None, True

    def cockpit_open(self):
        return self.allowed


class Rig:
    """Link with its two windows on such a desktop. `t` is the clock; `later(s)` lets time go by."""

    def __init__(self, desk, core=None, tray=False, link=(790, 306, 1770, 1086)):
        self.desk, self.core, self.t = desk, core or Core(), 1000.0
        self.told: list[tuple] = []
        self.own = Win(desk, "7Hills Link", link, hidden=tray)
        if not tray:
            desk.front = self.own
        self.second = edgewin.EdgeWindow(self.core)
        self.side = cockpit.Cockpit(self.core, self.second, cockpit.LinkWindow(self.own, away=lambda: not self.own.visible),
                                    notify=lambda *a: self.told.append(a), clock=lambda: self.t)
        self.second.keep_link(self.own)

    @property
    def win(self):
        return self.desk.win()

    def seen(self):
        """Is Cockpit on the screen?"""
        return bool(self.win and self.win.visible and not self.win.small)

    def later(self, seconds=0.5):
        end = self.t + seconds
        while self.t < end:
            self.t = min(end, self.t + 0.5)
            self.side.tick()
        return self

    def start(self, was_up=False):
        self.side.start(not self.own.visible, was_up)
        return self.later()

    def settle(self):
        """What was to happen in a moment has happened: a place kept after a move, a reopening."""
        Later.run()
        return self
