"""The Talk tab in Link's own window (0.65.0): 7Net's own Talk page, the very one Cockpit shows.

Costas decided 2027-01-02 that the two are always the same, so nothing of Talk is drawn in Link. 7Net's page lies as a
window of its own inside Link's, over the empty part of the tab: a frame in the page cannot hold it, for 7Net lets no
other site frame it. Both windows share one store, so what is done in one is seen in the other, and there is one voice.

The page (ui/index.html, talkFit) says where the empty part is, and None when it is not to be seen: another tab is open,
or something lies over it. Hidden it is kept, for the voice may be in it."""

import logging
import threading
import time

from . import edgekit, edgewin

log = logging.getLogger(__name__)

TITLE = "7Hills Link Talk"
PATH = edgewin.PATH + "?view=talk"
SMALLEST = 120                   # pixels: less than this is a page that has not been laid out yet


def good_place(rect) -> tuple[int, int, int, int] | None:
    """What the page said, as (x, y, width, height) in pixels from the top left of Link's own page."""
    try:
        x, y, w, h = (round(float(v)) for v in rect)
    except (TypeError, ValueError, OverflowError):
        return None
    return (x, y, w, h) if 0 <= x < 20000 and 0 <= y < 20000 and SMALLEST <= w < 20000 and SMALLEST <= h < 20000 else None


class TalkPane:
    def __init__(self, core, owner: "edgewin.EdgeWindow", parent, clock=time.monotonic):
        """owner: Cockpit's windows, whose bridge the page gets. parent: Link's own window."""
        self._core, self._owner, self._parent, self._clock = core, owner, parent, clock
        self._window = None
        self._making = threading.Lock()
        self._laying = threading.Lock()
        self._place: tuple | None = None             # where it lies now, None while it is hidden
        self._want: tuple | None = None              # where the page last said it should be
        self._hidden_at: float | None = None
        self._stop = False
        self.error: str | None = None
        owner.pane = self

    @staticmethod
    def possible() -> bool:
        """A window inside another one is Windows' doing."""
        return edgekit.IS_WINDOWS

    @property
    def window(self):
        return self._window

    def place(self, rect) -> dict:
        """From the page, as often as something has moved."""
        self._want = want = good_place(rect) if rect else None
        if self._stop or not self.possible():
            return self.status()
        if want and self._window is None and self._may():
            self._make()
        self._lie()
        return self.status()

    def status(self) -> dict:
        return {"open": self._window is not None, "error": self.error}

    def _may(self) -> bool:
        return bool(self._core.linked) and self._core.cockpit_open()

    def _make(self) -> None:
        if not self._making.acquire(blocking=False):
            return                       # on its way: the page asks again
        try:
            if self._window is not None or self._stop:
                return
            import webview
            holder: dict = {}
            bridge = edgewin.EdgeApi(self._core, lambda: holder["w"].get_current_url() if holder.get("w") else None, owner=self._owner, key=edgewin.PANE)
            home = edgewin.SITE + PATH
            # Made out of sight and without the focus, as Cockpit is, and then put inside Link's window.
            w = webview.create_window(TITLE, url=home, js_api=bridge, width=800, height=600, hidden=True, focus=False, frameless=True,
                                      easy_drag=False, shadow=False, background_color="#0D0D0D")
            holder["w"] = w

            def closed(*_):
                if self._window is w:
                    self._window = self._place = None
            w.events.closed += closed
            w.focus = True
            edgewin.stay_home(w, home)
            if not edgekit.put_inside(w, self._parent):
                self.error = "Talk could not be shown here. It is in Cockpit and on 7Net."
                w.destroy()
                return
            self.error = None
            self._window, self._place, self._hidden_at = w, None, self._clock()
            if self._stop:               # Link was ended meanwhile
                self.close()
                return
            log.info("talk: open in Link's window")
        except Exception as e:  # noqa: BLE001 - Link goes on without it
            self.error = str(e)[:200]
            log.warning("talk: could not open: %s", e)
        finally:
            self._making.release()

    def _lie(self) -> None:
        with self._laying:
            w, want = self._window, self._want
            if w is not None and want != self._place and edgekit.lay_inside(w, want):
                self._hidden_at = None if want else self._clock()
                self._place = want

    def tell(self, js: str) -> None:
        """The same word as Cockpit's windows get: any of them may have the voice."""
        w = self._window
        if w is not None and edgewin.from_site(w.get_current_url()):
            w.evaluate_js(js)

    def tidy(self, after_s: float) -> None:
        """Hidden that long it is closed, unless the member talks there. Closed too when Talk is no longer theirs."""
        if self._window is None:
            return
        if not self._may():
            self.close()
        elif self._hidden_at is not None and self._clock() - self._hidden_at >= after_s:
            if edgewin.has_voice(self._window):
                self._hidden_at = self._clock()          # looked at again after as long
                return
            log.info("talk: closed, it was hidden for %d s", round(after_s))
            self.close()

    def close(self) -> None:
        """Takes no lock: it may be asked from Windows' own thread, which the others wait for."""
        w, self._window, self._place = self._window, None, None
        if w is not None:
            try:
                w.destroy()
            except Exception as e:  # noqa: BLE001
                log.debug("talk: close: %s", e)

    def quit(self) -> None:
        """Before Link's own window goes: one that went with it would be counted as open for ever, and keep Link running."""
        self._stop = True
        self.close()

    def forget(self) -> None:
        """The PC was unlinked: what the page has kept of the sign-in goes too."""
        w = self._window
        if w is not None:
            try:
                w.clear_cookies()
            except Exception as e:  # noqa: BLE001
                log.debug("talk: cookies: %s", e)
        self.close()
