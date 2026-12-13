"""The Edge window: www.7hills.space/edge full-screen on a low, wide touch screen beside the game.

Built for the Corsair Xeneon Edge (2560 x 720, 32:9). 7Hills Link opens the page in a window of its
own on that screen and hands it a small bridge (window.pywebview.api) with three calls:

- edge_status(): whether the game is connected and whether the ship buttons may be pressed now
- edge_frame():  the game's newest telemetry frame, straight from this PC (the page reads it about
                 ten times a second; 7Net's copy arrives about once a second)
- edge_action(name, hold_ms): one of the nine ship buttons, sent to the game (TriggerGameAction)

Every call first checks that the window shows a page on www.7hills.space: the window can follow a
link elsewhere (the sign-in goes through Discord), and no other site may read the game or press a
button. Only the nine actions below are ever sent, only with Ship actions on (Settings -> Stream
Deck, which also writes the line the game needs in user.cfg) and only from a seat that may fly
the ship (Core.ship_actions_ok, the same rule as the Stream Deck plugin). The aUEC balance never
leaves the PC, here as in the upload.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

SITE = "https://www.7hills.space"
PATH = "/edge"

# The nine buttons on /edge's Flight tab (7Net lib/edge-bridge.ts, SHIP_ACTIONS). Nothing else is sent.
ALLOWED_ACTIONS = frozenset({
    "v_toggle_landing_system", "v_vtol_toggle", "v_lights", "v_master_mode_cycle",
    "v_toggle_qdrive_engagement", "v_flightready", "v_power_toggle", "v_atc_request", "v_emergency_exit",
})
# A press repeated faster than this is a double tap, not two presses.
MIN_GAP_S = 0.25


def from_site(url: str | None) -> bool:
    """Is this a page on www.7hills.space (not a look-alike such as www.7hills.space.example.com)?"""
    u = str(url or "")
    return u == SITE or u.startswith(SITE + "/") or u.startswith(SITE + "?") or u.startswith(SITE + "#")


# Pages the Edge window may show besides /edge: the sign-in and what it passes through.
SIGN_IN_PATHS = ("/login", "/auth", "/api/auth", "/verify", "/no-access", "/blocked")
# Where the sign-in lands afterwards: the window goes straight back to /edge.
LANDING_PATHS = ("/", "/dashboard", "/start")


def where_to(url: str | None) -> str | None:
    """What the Edge window does with a page it has loaded (decided 2026-12-07: the window stays
    on /edge, so a link can never leave it with no way back):
    None      stay (an /edge page, the sign-in, or a page off the site such as Discord's sign-in)
    "back"    go back to /edge (where the sign-in lands)
    "browser" open it in the normal browser, then go back to /edge (any other page on the site)"""
    u = str(url or "")
    if not from_site(u):
        return None
    path = u[len(SITE):].split("#", 1)[0].split("?", 1)[0] or "/"
    if path == PATH or path.startswith(PATH + "/"):
        return None
    if any(path == p or path.startswith(p + "/") for p in SIGN_IN_PATHS):
        return None
    if path in LANDING_PATHS:
        return "back"
    return "browser"


TITLE = "7Hills Link Edge"
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000


def no_activate_style(style: int) -> int:
    """The window's extended style with WS_EX_NOACTIVATE: a click or a touch does not make it the
    active window, so the game keeps keyboard, mouse and focus (decided 2026-12-08)."""
    return (int(style) | WS_EX_NOACTIVATE) & 0xFFFFFFFF


def keep_game_in_front(title: str = TITLE, tries: int = 20) -> bool:
    """Windows only: mark the Edge window not to activate on click. Waits up to ~2 s for it to
    exist. Typing into the page then needs the on-screen keyboard; touch and mouse work."""
    import sys
    if sys.platform != "win32":
        return False
    import ctypes
    u = ctypes.windll.user32
    get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
    put = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
    for _ in range(tries):
        hwnd = u.FindWindowW(None, title)
        if hwnd:
            put(hwnd, GWL_EXSTYLE, no_activate_style(get(hwnd, GWL_EXSTYLE)))
            log.info("edge window: clicks leave the game in front")
            return True
        time.sleep(0.1)
    log.warning("edge window: could not find the window to keep the game in front")
    return False


def pick_screen(screens: list) -> object | None:
    """The Edge screen: the widest one for its height, if it is at least 3:1 (32:9 is 3.56).
    None when there is no such screen; the window then opens as a normal window."""
    best, best_ratio = None, 0.0
    for s in screens or []:
        w, h = getattr(s, "width", 0) or 0, getattr(s, "height", 0) or 0
        if h <= 0:
            continue
        r = w / h
        if r >= 3.0 and r > best_ratio:
            best, best_ratio = s, r
    return best


class EdgeApi:
    """What /edge may call. Only these three methods are public: pywebview hands every public
    attribute of this object to the page, so everything else starts with an underscore."""

    def __init__(self, core, get_url):
        self._core = core
        self._get_url = get_url
        self._last_press = 0.0

    def _ok_page(self) -> bool:
        try:
            return from_site(self._get_url())
        except Exception:
            return False

    def _seat_ok(self) -> tuple[bool, str | None]:
        c = self._core
        if not c.prefs.get("ship_actions"):
            return False, "Turn on Ship actions in 7Hills Link (Settings → Stream Deck)"
        if not c.may("ship_actions"):
            return False, "Not available for your rank"
        if not c.ship_actions_ok():
            return False, "Not from this seat: pilot or engineer only"
        return True, None

    def edge_status(self):
        if not self._ok_page():
            return None
        from . import __version__
        stream = getattr(self._core, "stream", None)
        ok, reason = self._seat_ok()
        try:
            pills = self._core.pills()
        except Exception:
            pills = None
        return {
            "version": __version__,
            # The same pills as the main window (pills.py). None: the page keeps its own dots.
            "pills": pills,
            "game": bool(stream and stream.connected),
            "actions": bool(self._core.prefs.get("ship_actions")) and bool(stream and stream.can_trigger()),
            "seat_ok": ok,
            "reason": reason,
        }

    def edge_frame(self):
        if not self._ok_page():
            return None
        from .core import without_uec
        stream = getattr(self._core, "stream", None)
        if not stream or not stream.connected:
            return {"frame": None, "age": None}
        frame, at, _ = stream.peek_with_time()
        return {"frame": without_uec(frame), "age": round(time.time() - at, 2) if at else None}

    def edge_voice(self):
        """The voice nets for the Edge page: one touch talk button per net, as the Stream Deck gets."""
        if not self._ok_page():
            return None
        voice = getattr(self._core, "voice", None)
        return voice.deck_payload() if voice else {"on": False, "deaf": False, "nets": []}

    def edge_ptt(self, net_id, down):
        """A touch talk button held (down) or let go on the Edge page."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may talk"}
        voice = getattr(self._core, "voice", None)
        if not voice:
            return {"ok": False, "error": "Voice is not running"}
        voice.ptt(str(net_id or ""), bool(down))
        return {"ok": True}

    def edge_comms(self, what):
        """Mute comms and Comms - / + on the Edge page (0.30.0): "toggle", "down" or "up". The page
        shows the result from edge_voice() ("deaf", "voices") and draws its red frame from it."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may change comms"}
        voice = getattr(self._core, "voice", None)
        if not voice:
            return {"ok": False, "error": "Voice is not running"}
        w = str(what or "")
        if w == "toggle":
            voice.toggle_mute("Edge")
        elif w in ("down", "up"):
            voice.step_voices(-1 if w == "down" else 1, "Edge")
        else:
            return {"ok": False, "error": "Unknown"}
        return {"ok": True, "deaf": voice.deaf, "voices": voice.p["voices"]}

    def edge_action(self, name, hold_ms=0):
        if not self._ok_page():
            return {"ok": False, "status": "REFUSED", "error": "Only www.7hills.space may send ship actions"}
        action = str(name or "")
        if action not in ALLOWED_ACTIONS:
            return {"ok": False, "status": "REFUSED", "error": "Not one of the Edge buttons"}
        ok, reason = self._seat_ok()
        if not ok:
            return {"ok": False, "status": "REFUSED", "error": reason}
        now = time.time()
        if now - self._last_press < MIN_GAP_S:
            return {"ok": False, "status": "REFUSED", "error": "Too fast"}
        self._last_press = now
        stream = getattr(self._core, "stream", None)
        if not stream:
            return {"ok": False, "status": "NOT_CONNECTED", "error": "The game is not running"}
        try:
            hold = max(0, min(int(hold_ms or 0), 5000))
        except (TypeError, ValueError):
            hold = 0
        result = stream.trigger(action, hold)
        log.info("edge action %s: %s", action, result.get("status"))
        return result


class EdgeWindow:
    """Opens and closes the Edge window. pywebview allows windows to be made after start()."""

    def __init__(self, core):
        self._core = core
        self._window = None
        self.error: str | None = None
        self.screen_found: bool | None = None

    @property
    def is_open(self) -> bool:
        return self._window is not None

    def open(self) -> None:
        if self._window is not None:
            try:
                self._window.show()
            except Exception:
                pass
            return
        import webview
        try:
            screen = pick_screen(list(webview.screens))
        except Exception:
            screen = None
        self.screen_found = screen is not None
        holder: dict = {}
        api = EdgeApi(self._core, lambda: holder["w"].get_current_url() if holder.get("w") else None)
        kw = dict(url=SITE + PATH, js_api=api, background_color="#0D0D0D")
        if screen is not None:
            kw.update(screen=screen, x=screen.x, y=screen.y, width=screen.width, height=screen.height, fullscreen=True)
        else:
            kw.update(width=1280, height=400, min_size=(800, 300))
        try:
            w = webview.create_window(TITLE, **kw)
        except Exception as e:
            self.error = str(e)[:200]
            log.warning("could not open the Edge window: %s", e)
            return
        holder["w"] = w
        self._window = w
        self.error = None

        def closed(*_):
            self._window = None
        w.events.closed += closed

        # The window stays on /edge: any other page on the site opens in the normal browser.
        def loaded(*_):
            try:
                url = w.get_current_url()
                what = where_to(url)
                if what is None:
                    return
                if what == "browser":
                    import webbrowser
                    log.info("edge window: opening %s in the browser", url)
                    webbrowser.open(url)
                w.load_url(SITE + PATH)
            except Exception as e:
                log.debug("edge window: page check failed: %s", e)
        try:
            w.events.loaded += loaded
        except Exception:
            pass

        # Clicking the Edge screen must not take the game out of focus.
        def shown(*_):
            import threading
            threading.Thread(target=keep_game_in_front, name="edge-noactivate", daemon=True).start()
        try:
            w.events.shown += shown
        except Exception:
            pass

    def close(self) -> None:
        w, self._window = self._window, None
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass

    def status(self) -> dict:
        return {"open": self.is_open, "screen_found": self.screen_found, "error": self.error}
