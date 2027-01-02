"""When Cockpit shows, and where (0.48.0, decided 2026-12-23).

Cockpit is Link's second window (edgewin.py): www.7hills.space/edge, signed in with this PC's own key
(cockpitlogin.py). Until 0.47.0 it was the Edge window, which a member had to find, open and sign in
to. Now it is a part of Link:

- It comes up by itself when the PC has been linked, when Link's own window opens and when the game
  starts. Started with Windows and waiting by the clock, Link leaves it for one of those; on an Edge
  screen it is there at once.
- Hidden is hidden, also after a restart, until the member asks for it: the card at the top of Link's
  front page (there only while the window is closed), the menu by the clock, or Settings.
- On the desktop it stands beside Link, as an ordinary window. While the game runs it has a place of
  its own over the game, never takes the focus, and lies over the game only while that is in front.
- A Corsair Xeneon Edge is filled as soon as there is one, also when it is plugged in later. Moved
  away from it by hand, the window stays where it was put until that screen is plugged in anew.
- What came up with the game while Link was by the clock goes back to waiting when the game closes.

The member's wish is one switch, prefs "edge_window". Nothing but the member turns it off.
"""

from __future__ import annotations

import logging
import threading
import time

from . import edgekit, edgewin

log = logging.getLogger(__name__)

TICK_S = 0.5
HIDDEN_S = 300.0         # hidden this long, the window is closed for real
STEADY_S = 3.0           # screens blink when they wake: a change must have lasted this long
GAME_GONE_S = 5.0        # the game's first small picture goes before its window comes
BOOT_S = 120.0           # just after Windows has started an Edge screen may come up late: not "plugged in"
COMING_S = 15.0          # "it is on its way" for the front page, no longer than this

HIDDEN_TITLE = "Cockpit is hidden"
HIDDEN_TEXT = "Show it again at the top of Link's front page, or from the 7 by the clock."


class LinkWindow:
    """Link's own window, as far as Cockpit needs it."""

    def __init__(self, window, away=lambda: False):
        self._window, self._away = window, away       # away(): it is down by the clock

    def hwnd(self):
        return edgekit.handle_of(self._window)

    def away(self) -> bool:
        """Is it down by the clock? Windows knows best: a window that starts there says "shown" as well."""
        h = self.hwnd()
        return bool(self._away()) if h is None else not edgekit.is_visible(h)

    def ready(self) -> bool:
        """Has it been made? Cockpit stands beside it, so it comes first."""
        try:
            return bool(self._window.events.shown.is_set())
        except Exception:  # noqa: BLE001
            return True

    def rect(self) -> tuple | None:
        """Where it is, None while it cannot be seen or fills the screen."""
        h = self.hwnd()
        return edgekit.window_rect(h) if edgekit.on_screen(h) and not edgekit.is_maximised(h) else None

    def move(self, rect: tuple) -> bool:
        return edgekit.move_window(self.hwnd(), rect)

    def seen(self, game: tuple | None) -> bool:
        """Can the member see it now: not down by the clock, not minimised and not behind the game?"""
        h = self.hwnd()
        if h is None:
            return not self.away()
        return edgekit.on_screen(h) and not edgekit.overlap(edgekit.window_rect(h), game)


def link_frame(kept: tuple | None, screens: list[dict], k: float = 1.0) -> dict:
    """Where Link's own window opens, in Windows' own units (96 to the inch): where it was left, else
    in the middle of the main screen, 980 by 780 but never higher than the screen's free area."""
    if kept and edgekit.still_seen(kept, [m["work"] for m in screens]):
        left, top, right, bottom = kept
        return {"x": round(left / k), "y": round(top / k), "width": round((right - left) / k), "height": round((bottom - top) / k)}
    main = next((m for m in screens if m.get("main")), screens[0] if screens else None)
    room = int((main["work"][3] - main["work"][1]) / k) - 8 if main else 720
    return {"width": 980, "height": max(560, min(780, room))}


class Cockpit:
    def __init__(self, core, window: "edgewin.EdgeWindow", link: LinkWindow, notify=None, clock=time.monotonic):
        self.core, self.window, self.link = core, window, link
        self._notify, self._clock = notify, clock
        self._stop = threading.Event()
        self._born = clock()
        self._due_at: float | None = None            # it is to come up, as soon as it can
        self._game: dict | None = None               # the game's window (edgekit.game_frame)
        self._game_seen = 0.0
        self._game_screen: tuple | None = None
        self._with_game = False                      # it came up because the game did
        self._screens: tuple | None = None           # every screen there is right now
        self._screens_at = 0.0                       # when that last changed
        self._steady: tuple | None = None            # the screens there were when they last stood still
        self._edge: tuple | None = None              # the Edge screen among them, by its place
        self._unplugged = True                       # when it goes: was it unplugged, or are the screens asleep?
        self.pane = None                             # Talk in Link's own window (talkpane.TalkPane), set by app.py
        window.link, window.on_hide = link, self._hidden_from_the_window

    # ---------------------------------------------------------------- what happens to Link

    def start(self, in_tray: bool, was_up: bool = False) -> None:
        """Link has started. was_up: it showed until a moment ago, when Link updated itself."""
        screens, mm = edgewin.screens_now()
        self.core.prefs.settle_cockpit(bool(self.core.token), edgewin.pick_screen(screens, mm) is not None)
        if not in_tray or was_up or self.window.fills_next():
            self._come()
        threading.Thread(target=self._run, name="cockpit", daemon=True).start()

    def linked(self) -> None:
        """The PC has just been linked."""
        self._come()

    def unlinked(self) -> None:
        """The key is gone, and with it the window's sign-in."""
        self._due_at = None
        # From a thread of its own: whoever unlinks does not wait for a window.
        def forget():
            if self.pane:
                self.pane.forget()
            self.window.forget()
        threading.Thread(target=forget, name="cockpit-forget", daemon=True).start()

    def link_shown(self) -> None:
        """Link's own window opened: the two belong together."""
        self._with_game = False
        if not self.window.is_open:
            self._come()

    def quit(self) -> None:
        self._stop.set()
        if self.pane:
            self.pane.quit()
        self.window.close()

    def before_update(self) -> None:
        """Link is about to be replaced by a newer one: that one brings the window back."""
        self._stop.set()
        edgewin._keep("cockpit_up.json", {"at": time.time()} if self.window.is_open else {})

    @staticmethod
    def was_up() -> bool:
        at = edgewin._json("cockpit_up.json").get("at")
        edgewin._keep("cockpit_up.json", {})
        return isinstance(at, (int, float)) and 0 <= time.time() - at < 600

    # ---------------------------------------------------------------- what the member asks for

    @property
    def wanted(self) -> bool:
        return bool(self.core.prefs.get("edge_window"))

    def show(self) -> None:
        """Show Cockpit, on the card, in the menu by the clock or in Settings."""
        if not self.core.linked or not self.core.cockpit_open():
            return
        self.core.prefs.set("edge_window", True)
        self._due_at, self._with_game = None, False
        self.window.open()

    def hide(self, how: str = "link") -> None:
        """Hidden until the member asks again. how: "cross" or "menu" from the window itself, "link"
        from Link's own window or the menu by the clock. Hidden from the window while Link is out of
        sight, a notice says how to get it back."""
        self.core.prefs.set("edge_window", False)
        self._due_at, self._with_game = None, False
        tell = how != "link" and not self.link.seen(self._game_screen)
        self.window.hide()
        log.info("cockpit: hidden (%s)", how)
        if tell and self._notify:
            self._notify(HIDDEN_TITLE, HIDDEN_TEXT)

    def toggle(self) -> None:
        self.hide() if self.window.is_open else self.show()

    def _hidden_from_the_window(self, how: str) -> None:
        # Windows closes every window when it shuts down; that is not the member's word.
        if not self._stop.is_set() and not edgekit.shutting_down():
            self.hide(how)

    def status(self) -> dict:
        """For Link's page. card: the front page shows the card that brings it back."""
        st = self.window.status()
        may = bool(self.core.linked) and self.core.cockpit_open()
        coming = may and self.wanted and self._due_at is not None and self._clock() - self._due_at < COMING_S
        # talk: Link's own window has the tab Talk, and how the pane in it is doing (0.65.0).
        talk = self.pane.status() if may and self.pane and self.pane.possible() else None
        return {**st, "may": may, "coming": coming, "card": may and not st["open"] and not coming, "talk": talk}

    # ---------------------------------------------------------------- by itself

    def _come(self) -> None:
        self._due_at = self._clock()

    def _can_come(self) -> bool:
        """Wanted, linked, and 7Net has answered: a window with nothing in it helps nobody."""
        return self.wanted and bool(self.core.linked) and self.core.member is not None and self.core.cockpit_open() and self.link.ready()

    def _run(self) -> None:
        said = 0.0
        while not self._stop.wait(TICK_S):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the next look may go well
                if time.monotonic() - said > 60:
                    said = time.monotonic()
                    log.exception("cockpit")

    def tick(self) -> None:
        now = self._clock()
        self._follow_game(now)
        self._follow_screens(now)
        if self.window.is_open and not (self.core.linked and self.core.cockpit_open()):
            log.info("cockpit: closed, it is not open to this member")
            self.window.close()
        elif self._due_at is not None and self._can_come():
            self._due_at = None
            if not self.window.is_open:
                self.window.open()
        self.window.tidy(HIDDEN_S)
        if self.pane:
            self.pane.tidy(HIDDEN_S)

    # ---- the game

    def _follow_game(self, now: float) -> None:
        frame = self._game_now(now)
        if frame:
            started = self._game is None
            self._game, self._game_seen = frame, now
            if frame["rect"]:
                m = edgekit.monitor_of(frame["rect"], edgekit.monitors())
                self._game_screen = m["rect"] if m else frame["rect"]
            if self._game_screen:
                self.window.follow_game(self._game_screen)
            if started:
                self._game_started()
            if self.window.is_open:
                self.window.lie(*edgekit.in_front(frame["pid"]))
        elif self._game and now - self._game_seen >= GAME_GONE_S:
            self._game = self._game_screen = None
            self._game_closed()

    def _game_now(self, now: float) -> dict | None:
        if edgekit.IS_WINDOWS:
            return edgekit.game_frame()
        # Elsewhere there is no window to lie over, only a start to come up with. The process list is
        # read every few seconds.
        if now - getattr(self, "_listed_at", -60.0) >= 5.0:
            from . import detect
            self._listed_at = now
            self._listed = {"hwnd": None, "pid": None, "rect": None} if detect.recent_game_folders() else None
        return self._listed

    def _game_started(self) -> None:
        if not self.wanted:
            return
        if not self.window.is_open:
            self._with_game = not self.link.seen(None)
            self._come()
        elif self.window.minimised():
            self.window.open()

    def _game_closed(self) -> None:
        if self._with_game and not self.link.seen(None):
            self._due_at = None
            if self.window.is_open and not self.window.fills:
                self.window.hide()      # not the member's word: it waits for the next game, or for Link
        self._with_game = False
        self.window.follow_game(None)

    # ---- the screens

    def _follow_screens(self, now: float) -> None:
        screens = tuple(sorted(m["rect"] for m in edgekit.monitors()))
        if screens != self._screens:
            self._screens, self._screens_at = screens, now
            if self._steady is None:             # the first look: nothing has been plugged in
                self._steady, self._edge = screens, self._edge_screen()
        elif screens and screens != self._steady and now - self._screens_at >= STEADY_S:
            self._screens_changed(now)

    def _edge_screen(self) -> tuple | None:
        s = edgewin.pick_screen(*edgewin.screens_now())
        return (s.x, s.y, s.x + s.width, s.y + s.height) if s is not None else None

    def _screens_changed(self, now: float) -> None:
        before, self._steady = self._steady or (), self._screens
        had, self._edge = self._edge, self._edge_screen()
        if had and not self._edge:
            # Asleep, the screens go together. If another one stayed, this one was unplugged.
            self._unplugged = any(s in self._screens for s in before if s != had)
        if self._edge and not had:
            log.info("cockpit: an Edge screen at %s", self._edge)
            if self._unplugged and now - self._born > BOOT_S:
                edgewin.save_choice("auto", "fill")       # it was plugged in: that is where Cockpit goes
            if not self.window.is_open:
                self._come()
        if self.window.is_open and self.window.misplaced():
            self.window.reopen()
