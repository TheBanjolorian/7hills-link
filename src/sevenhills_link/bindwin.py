"""The bindings window (0.48.0): your joysticks drawn as they look, with what every button does in the game.

A window of its own beside Link's, opened with "Joysticks and bindings" on the Assist and Game tabs. The
page is ui/bindings.html with the drawings in ui/joysticks.js; what is on the buttons comes from
game/layout.py. Link knows the joystick by its USB ids, so there is nothing to choose.

It is an ordinary window: it takes the keyboard, stands in the taskbar and is where it was left the next
time. While it is open the sticks are read, so a press shows which button it is; closed or minimized,
nothing is read and the page asks for nothing.

Changes to the game's bindings go the same way as in the editor on the Game tab, through the same check,
backup and lock (game/editor.py, guard.py, writer.py). Link's own buttons are Link's own setting and work at
once.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from . import edgekit
from .game import editor, layout, ops, writer
from .paths import data_dir, resource

log = logging.getLogger("sevenhills")
TITLE = "7Hills Link · Bindings"
SIZE, SMALLEST = (1440, 920), (1080, 640)      # the smallest has room on a 1920 x 1080 laptop at 150 %
WHO = "bindings"            # this window's name among those who read the sticks (joysticks.LiveSticks.watch)
UNDO_STEPS = 50


def _answer(fn, *a) -> dict:
    """{"ok": ...} or {"error": words for the page}: never an exception in the bridge."""
    try:
        return {"ok": fn(*a)}
    except (ops.OpError, writer.Refused, editor.EditError, KeyError, ValueError, TypeError, OSError) as e:
        return {"error": str(e)[:300]}
    except Exception as e:  # noqa: BLE001
        log.warning("bindings window: %s: %s", getattr(fn, "__name__", "call"), e)
        return {"error": str(e)[:300]}


def fit(rect: tuple[int, int, int, int], work: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """The window inside a screen's free area: no larger than it, and moved in if it sticks out."""
    left, top, right, bottom = rect
    a, b, c, d = work
    w, h = min(right - left, c - a), min(bottom - top, d - b)
    x, y = min(max(left, a), c - w), min(max(top, b), d - h)
    return (x, y, x + w, y + h)


def home_screen(rect: tuple[int, int, int, int], screens: list[dict]) -> tuple[int, int, int, int] | None:
    """The free area of the screen most of the window is on."""
    def on(m: dict) -> int:
        a, b, c, d = m["rect"]
        return max(0, min(rect[2], c) - max(rect[0], a)) * max(0, min(rect[3], d) - max(rect[1], b))
    best = max(screens, key=on, default=None)
    return best["work"] if best else None


class BindApi:
    """What the page can call. Names with an underscore are not handed to it."""

    def __init__(self, core, owner=None) -> None:
        self._core, self._owner = core, owner
        # channel -> (the unsaved changes before a step made here, the ids of those after it), oldest first
        self._before: dict[str, list[tuple[list, list[str]]]] = {}
        self._own_was: dict[str, dict | None] = {}   # Link's own buttons before the last one set here
        self._turn = threading.Lock()                # every call from a page comes on a thread of its own

    def _one(self, fn, *a) -> dict:
        """For what changes something: one at a time, in the order asked."""
        with self._turn:
            return _answer(fn, *a)

    # ---- reading

    def _names(self) -> dict[str, str]:
        """Better names for Link's own buttons than the voice side has: the member's own ones under Assist."""
        items = getattr(self._core.bindings, "items", None) or {}
        return {"game:" + bid: b.get("name") or "One of your own" for bid, b in items.items()}

    def start(self) -> dict:
        g = self._core.game
        have = [c["channel"] for c in g.channel_cards()]
        return {"channel": g.view_channel if g.view_channel in have or not have else have[0]}

    def layout(self, channel):
        return _answer(self._layout, str(channel))

    def _layout(self, channel: str) -> dict:
        out = layout.layout(self._core.game, channel, self._names())
        return out | {"revision": self._revision(channel), "can_undo": bool(out["changes"])}

    def _revision(self, channel: str) -> str:
        return layout.revision(self._core.game, channel, self._names())

    def beat(self, channel, since=0):
        """Asked for a few times a second: has anything changed, and what was pressed since then?"""
        if self._owner is not None and self._owner.asleep:
            return {"asleep": True}
        try:
            return {"revision": self._revision(str(channel)), "press": layout.last_press(self._core.game, str(channel), float(since or 0))}
        except Exception as e:  # noqa: BLE001 - the next one is a moment away
            log.debug("bindings window: beat: %s", e)
            return {}

    def actions(self, channel):
        return _answer(layout.actions, self._core.game, str(channel))

    def refresh(self, channel):
        """The game's own list of actions again from 7Net."""
        ok = self._core.game.catalogue.refresh(str(channel), force=True)
        return {"ok": True} if ok else {"error": self._core.game.catalogue.error or "7Net did not answer"}

    # ---- changing the game's bindings

    def change(self, channel, steps, typed=None):
        return self._one(self._change, str(channel).upper(), list(steps or []), dict(typed or {}))

    def _change(self, channel: str, steps: list, typed: dict) -> dict:
        g = self._core.game
        was = list(g.pending.draft.get(channel) or [])
        r = layout.change(g, channel, steps, typed)
        if r.get("done"):
            trail = self._before.setdefault(channel, [])
            trail.append((was, [c.id for c in g.pending.draft.get(channel) or []]))
            del trail[:-UNDO_STEPS]
        return r

    def undo(self, channel):
        return self._one(self._undo, str(channel).upper())

    def _undo(self, channel: str) -> bool:
        """One step back. Changes this window did not make (in the editor on the Game tab, or before Link was
        restarted) go one at a time, the newest first."""
        g, trail = self._core.game, self._before.setdefault(channel, [])
        now = list(g.pending.draft.get(channel) or [])
        if trail and trail[-1][1] == [c.id for c in now]:
            g.pending.put_draft(channel, trail.pop()[0])
        elif now:
            trail.clear()
            g.pending.put_draft(channel, now[:-1])
        return True

    def check(self, channel):
        return _answer(self._core.game.check, str(channel))

    def save(self, channel, acks=None):
        return self._one(self._save, str(channel).upper(), [str(a) for a in acks or []])

    def _save(self, channel: str, acks: list[str]) -> dict:
        r = self._core.game.save(channel, acks)
        self._before.pop(channel, None)
        if self._core.game.pending.edit_error:
            raise editor.EditError(self._core.game.pending.edit_error)
        return {"written": r["written"], "waiting": r["waiting"]}

    def unlock(self, yes):
        return _answer(self._core.game.unlock_live, yes is True)

    def drop_waiting(self, channel):
        return self._one(lambda c: bool(self._core.game.drop_waiting(c)), str(channel))

    def undo_write(self, write_id):
        return self._one(self._core.game.undo_write, str(write_id))

    # ---- 7Hills Link's own buttons

    def own(self):
        """The ones that can be put on a stick, with what they are on now."""
        names = self._names()
        return _answer(lambda: self._core.voice.own_keys()
                       + [{"key": k, "name": n, "button": (self._core.voice.button_of(k) or {}).get("label")} for k, n in names.items()])

    def own_set(self, channel, stick, button, key, take=False, instead=None):
        """instead: the one it takes the place of on the same button, which then has none."""
        return self._one(self._own_set, str(channel).upper(), str(stick), int(button), str(key), take is True, str(instead) if instead else None)

    def _own_set(self, channel: str, stick: str, button: int, key: str, take: bool, instead: str | None) -> dict:
        voice = self._core.voice
        b = layout.own_binding(self._core.game, channel, stick, button)
        if b is None:
            raise editor.EditError("Plug the joystick in first: Link reads its own buttons from the joystick itself")
        was = {key: voice.button_of(key)}
        if instead and instead != key:
            was[instead] = voice.button_of(instead)
            voice.unbind(instead)
        r = voice.set_button(key, b)
        if r.get("taken") and take:
            was[r["taken"]] = voice.button_of(r["taken"])
            r = voice.set_button(key, b, True)
        if r.get("ok"):
            self._own_was = was
            return {"done": True}
        if instead and instead != key:
            voice.put_buttons({instead: was[instead]})
        if r.get("taken"):
            # Two of Link's own on one button cannot both work: the page asks, and calls again with take.
            return {"taken": self._names().get(r["taken"]) or r["name"], "key": r["taken"]}
        raise editor.EditError(r.get("error") or "That did not work")

    def own_off(self, key):
        def off(k: str) -> dict:
            self._own_was = {k: self._core.voice.button_of(k)}
            self._core.voice.unbind(k)
            return {"done": True}
        return self._one(off, str(key))

    def own_undo(self):
        was, self._own_was = self._own_was, {}
        return self._one(lambda: self._core.voice.put_buttons(was) or True)

    # ---- the joystick itself

    def numbers(self, key, value=None):
        """The wrong button lit up: how this stick's buttons are numbered (joysticks.clean_numbers)."""
        return self._one(lambda: self._core.game.choices.set_numbers(str(key), value) or True)

    def backups(self):
        """Game › Backup in Link's main window."""
        if self._owner is not None:
            self._owner.show_backups()
        return {"ok": True}


class BindingsWindow:
    """Opens, closes and places the window. pywebview allows windows to be made after start()."""

    def __init__(self, core, on_backups=None) -> None:
        self._core = core
        self._on_backups = on_backups
        self._window = None
        self._later: threading.Timer | None = None
        self.asleep = False                 # minimized: the sticks are let go and the page asks for nothing
        self.error: str | None = None

    @property
    def is_open(self) -> bool:
        return self._window is not None

    def show_backups(self) -> None:
        if self._on_backups:
            self._on_backups()

    def _listen(self, on: bool) -> None:
        self.asleep = not on
        self._core.game.watch_sticks(on, WHO)

    def open(self) -> None:
        if self._window is not None:
            try:
                self._window.restore()
                self._window.show()
            except Exception:  # noqa: BLE001
                pass
            return
        import webview
        kept = self._place()        # read before the window is there: the moves of a new window are kept too
        try:
            w = webview.create_window(TITLE, url=str(resource("ui", "bindings.html")), js_api=BindApi(self._core, self),
                                      width=SIZE[0], height=SIZE[1], min_size=SMALLEST, background_color="#0D0D0D", text_select=False)
        except Exception as e:  # noqa: BLE001
            self.error = str(e)[:200]
            log.warning("could not open the bindings window: %s", e)
            return
        self._window, self.error = w, None
        self._listen(True)
        for name, fn in (("closed", self._gone), ("minimized", lambda *_: self._listen(False)),
                         ("restored", lambda *_: self._listen(True)), ("maximized", lambda *_: self._listen(True)),
                         ("moved", self._moved), ("resized", self._moved)):
            try:
                event = getattr(w.events, name)
                event += fn
            except Exception:  # noqa: BLE001 - an event this version of pywebview does not have
                pass
        # Not on "shown": the window can be up before create_window returns, and then nobody hears it.
        threading.Thread(target=self._put, args=(kept,), name="bindings-place", daemon=True).start()

    def close(self) -> None:
        w = self._window
        if w is not None:
            self._gone()
            try:
                w.destroy()
            except Exception:  # noqa: BLE001
                pass

    def _gone(self, *_) -> None:
        self._window = None
        if self._later:
            self._later.cancel()
        self._listen(False)

    # ---- where it is

    @staticmethod
    def _file():
        return data_dir() / "bindings_window.json"

    def _place(self) -> tuple[int, int, int, int] | None:
        try:
            return edgekit.good_rect(json.loads(self._file().read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None

    def _put(self, kept: tuple[int, int, int, int] | None) -> None:
        """Where it was left, when that is still on a screen; else as large as the screen has room for."""
        screens, now = edgekit.monitors(), None
        for _ in range(50 if screens else 0):
            hwnd = edgekit.find_window(TITLE)
            now = edgekit.window_rect(hwnd)
            if now:
                break
            time.sleep(0.1)
        if not now:
            return
        want = kept if kept and edgekit.still_seen(kept, [m["work"] for m in screens]) else now
        work = home_screen(want, screens)
        want = fit(want, work) if work else want
        if want != now:
            edgekit.move_window(hwnd, want)

    def _moved(self, *_) -> None:
        if self._later:
            self._later.cancel()
        self._later = threading.Timer(0.8, self._keep)
        self._later.daemon = True
        self._later.start()

    def _keep(self) -> None:
        rect = edgekit.good_rect(edgekit.window_rect(edgekit.find_window(TITLE)))
        if rect and rect[0] > -30000 and self._window is not None:       # a minimized window stands far outside
            try:
                self._file().write_text(json.dumps(list(rect)), encoding="utf-8")
            except OSError:
                pass


# ------------------------------------------------------------------ for the build

_SAYS = """JSON.stringify({url: location.pathname, sticks: L ? L.sticks.map(s => s.name) : [], title: document.querySelector('#title').textContent,
 lit: document.querySelectorAll('#stage .hit').length, size: innerWidth + 'x' + innerHeight, font: document.fonts.check('13px Barlow')})"""


def selftest(path) -> int:
    """`7HillsLink.exe --bindings-test`: open this window beside Link's own, the way the app does, with two
    joysticks made up here, and write down what the page says it drew, where the window stands and whether it
    lets go of the sticks while it is minimized. Exit code 0 drawn, 1 not. Nothing is read or changed."""
    import os
    import sys
    from types import SimpleNamespace

    import webview

    from . import api
    from .game.manager import GameSettings

    def stick(n: int, name: str, vendor: int, product: int, buttons: int, axes: str) -> dict:
        return {"dev": f"{{TEST{n}}}", "name": name, "guid": f"{{{product:04X}{vendor:04X}-0000-0000-0000-504944564944}}", "vendor": vendor,
                "product": product, "buttons": buttons, "axes": axes.split(), "hats": 0, "via": "dinput"}
    game = GameSettings(token=lambda: None, installs=list, prefs=SimpleNamespace(get=lambda k: None), on_refused=lambda e: None,
                        owner=lambda: None, telemetry_ok=lambda ch: None, base="", user_agent="", api_module=api)
    heard: list[bool] = []
    game.live = SimpleNamespace(want=True, error=None, via="dinput", events=[], watch=lambda on, who: heard.append(on), sticks=[
        stick(1, "RIGHT VPC Stick WarBRD", 0x3344, 0x40CC, 31, "x y z rotx roty slider1"), stick(2, "T.16000M", 0x044F, 0xB10A, 16, "x y rotz slider1")])
    core = SimpleNamespace(game=game, bindings=SimpleNamespace(items={}), voice=SimpleNamespace(own_keys=list, button_of=lambda k: None))
    out: dict = {"ok": False, "error": None}
    window = BindingsWindow(core)
    webview.create_window("7Hills Link", url=str(resource("ui", "index.html")), hidden=True)

    def run() -> None:
        try:
            t0 = time.time()
            window.open()
            out["error"] = window.error
            while window.is_open and time.time() - t0 < 45 and not out["ok"]:
                time.sleep(0.25)
                w = window._window
                got = json.loads(w.evaluate_js(_SAYS) or "{}") if w and w.events.loaded.is_set() else {}
                out.update(got, ok=bool(got.get("lit")), ms=round((time.time() - t0) * 1000))
            if out["ok"]:
                time.sleep(1.5)
                at, screens = edgekit.window_rect(edgekit.find_window(TITLE)), edgekit.monitors()
                work = home_screen(at, screens) if at else None
                out["stands"], out["screens"] = at, [m["work"] for m in screens]
                out["placed"] = bool(work) and at[0] >= work[0] and at[1] >= work[1] and at[3] <= work[3]
                window._window.minimize()
                time.sleep(1.5)
                out["minimized"] = window.asleep
                window._window.restore()
                time.sleep(1.5)
                out["restored"] = not window.asleep
                window.close()
                out["listened"] = heard
                # Is "shown" heard by one who asks for it after create_window, as edgewin.py does? Only told here.
                late: list[bool] = []
                probe = webview.create_window("7Hills Link test", html="<p>test</p>")
                probe.events.shown += lambda: late.append(True)
                time.sleep(2)
                out["shown_heard"] = bool(late)
        except Exception as e:  # noqa: BLE001
            out["error"] = f"{type(e).__name__}: {e}"
        try:
            path.write_text(json.dumps(out, indent=1), encoding="utf-8")
        except OSError:
            pass
        print(json.dumps(out, indent=1), flush=True)
        os._exit(0 if out["ok"] else 1)

    # Two windows cannot share one store in Qt, which is what this runs on outside Windows.
    webview.start(run, http_server=True, private_mode=sys.platform != "win32", storage_path=str(data_dir() / "webview"))
    return 1
