"""The member's bindings in the game: the joysticks drawn as they look, all that is set as a list, and a new one.

One page, ui/bindings.html, in two places: Assist › Bindings in Link's main window (0.50.0), and a window of
its own (0.48.0), opened with "Own window" there. The drawings are in ui/joysticks.js and ui/keyboard.js, the
search in ui/bindfind.js; what is on the buttons comes from game/layout.py, the lists from game/bindlist.py, the
words on the keys from game/keycaps.py. Link knows the joystick by its USB ids, so there is nothing to choose.

The window is an ordinary one: it takes the keyboard, stands in the taskbar and is where it was left the next
time. While the page shows, the sticks are read, so a press shows which button it is; closed, minimized or on
another tab, nothing is read and the page asks for nothing.

What is changed is the game's own file, through one check, backup and lock (game/editor.py, guard.py,
writer.py). Link's own buttons are Link's own setting and work at once.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from . import edgekit
from .game import bindlist, editor, keyfind, layout, ops, writer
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
    """What the page can call, from its own window (owner) or through Link's main one (app.JsApi.bind). Names
    with an underscore are not handed to it."""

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
        last = self._core.game.store.latest(channel.upper())
        return out | {"revision": self._revision(channel), "can_undo": bool(out["changes"]), "backup_at": (last or {}).get("created_at")}

    def _revision(self, channel: str) -> str:
        return layout.revision(self._core.game, channel, self._names())

    def beat(self, channel, since=0, kinds=None, dev=None):
        """Asked for a few times a second: has anything changed, and what was pressed since then? With kinds
        ("button", "hat", "axis") it is the first of those instead of the last: a new binding waits for one
        press, and a joystick that moves on its own afterwards changes nothing. dev: the joystick that is looked
        at, whose axes come along (axes())."""
        if self._owner is not None and self._owner.asleep:
            return {"asleep": True}
        ch, at = str(channel), float(since or 0)
        try:
            press = self._first(ch, at, [str(k) for k in kinds]) if kinds else layout.last_press(self._core.game, ch, at)
            return {"revision": self._revision(ch), "press": press} | ({"axes": self.axes(dev)} if dev is not None else {})
        except Exception as e:  # noqa: BLE001 - the next one is a moment away
            log.debug("bindings window: beat: %s", e)
            return {}

    def _first(self, channel: str, since: float, kinds: list[str]) -> dict | None:
        p = self._core.game.pressed_input(channel, since, kinds)
        if not p or p.get("unknown"):
            return p and {"unknown": True, "at": p["at"]}
        stick, _, inp = p["input"].partition("_")
        return {"stick": stick, "input": inp, "at": p["at"]}

    def axes(self, dev):
        """What the axes of one joystick give right now, and how far each has been. The page asks for it while one of them
        moves, so it is only what has been read already (joysticks.LiveSticks)."""
        if self._owner is not None and self._owner.asleep:
            return {}
        return self._core.game.live.axes_of(dev)

    def bound(self, channel):
        """My bindings: everything that is set in the game, on every device."""
        return _answer(bindlist.bound, self._core.game, str(channel), self._names())

    def choices(self, channel):
        """New binding: the game's own list to pick from."""
        return _answer(bindlist.choices, self._core.game, str(channel))

    def look(self, channel, actionmap, action, raw, kind=None):
        """New binding, before it is added: what is on that button or key, and what one press would then do."""
        return _answer(bindlist.look, self._core.game, str(channel), str(actionmap), str(action), str(raw), str(kind) if kind else None, self._names())

    def find(self, channel, do="look"):
        """Press a key, a mouse button or a joystick button and see what it does (game/keyfind.py): "start",
        "look" while it listens, "stop"."""
        g = self._core.game
        return _answer(g.find_again if do == "start" else lambda ch: g.find_press(ch, do != "stop"), str(channel))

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

    def undo_line(self, channel, actionmap, action, prefix):
        """One line that is not saved yet, as it was."""
        return self._one(self._undo_line, str(channel).upper(), (str(actionmap), str(action), str(prefix)))

    def _undo_line(self, channel: str, line: tuple) -> bool:
        """With the old lines that went away for it (game/moved.py): to the member that is one line."""
        g = self._core.game
        at = g.places(channel)
        now = list(g.pending.draft.get(channel) or [])
        g.pending.put_draft(channel, [c for c in now if at.line((c.actionmap, c.action, c.prefix)) != at.line(line)])
        self._before.pop(channel, None)         # the steps kept for Undo do not fit any more: one at a time from here
        return True

    def undo(self, channel):
        return self._one(self._undo, str(channel).upper())

    def _undo(self, channel: str) -> bool:
        """One step back. Changes that were not made here (in the other window, or before Link was restarted)
        go one at a time, the newest first."""
        g, trail = self._core.game, self._before.setdefault(channel, [])
        now = list(g.pending.draft.get(channel) or [])
        if trail and trail[-1][1] == [c.id for c in now]:
            g.pending.put_draft(channel, trail.pop()[0])
        elif now:
            self._undo_line(channel, (now[-1].actionmap, now[-1].action, now[-1].prefix))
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
        """LIVE can be written until Link closes, or until it is locked again."""
        return _answer(self._core.game.unlock_live, True) if yes is True else _answer(self._core.game.lock_live)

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

    def name(self, key, nick=None):
        return self._one(lambda: self._core.game.choices.set_nick(str(key), nick) or True)

    def order(self, order=None):
        """The order the joysticks are shown in, here and on the printed page (joysticks.clean_order). None: Link's own.
        Nothing changes in the game."""
        return self._one(lambda: self._core.game.choices.set_order(order) or True)

    def lock(self, key, js=None):
        """The number this joystick should have. When the game gives it another one, Link has the console
        command that swaps them back (joysticks.swap_commands). None: not locked."""
        return self._one(lambda: self._core.game.choices.set_lock(str(key), int(js) if js else None) or True)

    def lock_all(self, channel):
        return self._one(self._core.game.lock_all, str(channel))

    # ---- backup, and what is in Link's main window

    def backup_now(self):
        """Every channel whose game is closed. Which of them were saved: a channel the game has never run in has nothing."""
        return _answer(lambda: [x["channel"] for x in self._core.game.backup_now(None) if x["result"] == "saved"])

    def sheet(self, channel):
        """All bindings as a page to print and a CSV beside it (game/export.py), opened in the browser."""
        return _answer(lambda ch: bool(self._core.game.export_sheet(None, ch)), str(channel))

    def main(self, part="backup"):
        """A part of Assist that is only in Link's main window: "backup", "restore", "copy", "flight" or "bind" (the switch
        that turns bindings on)."""
        if self._owner is not None:
            self._owner.show_main(str(part))
        return {"ok": True}


class BindingsWindow:
    """Opens, closes and places the window. pywebview allows windows to be made after start()."""

    def __init__(self, core, on_main=None) -> None:
        self._core = core
        self._on_main = on_main             # (part) -> shows it in Link's main window
        self._window = None
        self._later: threading.Timer | None = None
        self.asleep = False                 # minimized: the sticks are let go and the page asks for nothing
        self.error: str | None = None

    @property
    def is_open(self) -> bool:
        return self._window is not None

    def show_main(self, part: str) -> None:
        if self._on_main:
            self._on_main(part)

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
        # Not on "shown": it can have passed before anybody listens, and then the window stands where Windows
        # put it. The build saw that once.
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
# The same question to the page under Assist, which is a frame in Link's main window.
_INSIDE = "(() => { try { return document.getElementById('bindFrame').contentWindow.eval(%s) } catch (e) { return '' } })()" % json.dumps(_SAYS)
# The axes under the drawing, and the keyboard: how many keys stand there, and what Windows says is printed on them (0.53.0).
_KEYS = """(() => { const axes = [...document.querySelectorAll('#cards .pv')].map(e => e.textContent); openPage('keys')
 const r = JSON.stringify({axes, keys: document.querySelectorAll('#keys .key').length, zoom: document.getElementById('kBody').style.zoom,
 signs: KEYB.signs(K.printed)}); openPage('one'); return r })()"""


def selftest(path) -> int:
    """`7HillsLink.exe --bindings-test`: Link's main window on Assist › Bindings and the window of its own beside it,
    the way the app does, with two joysticks made up here. Writes down what both pages say they drew, where the
    window stands and whether it lets go of the sticks while it is minimized. Exit code 0 both drawn, 1 not.
    Nothing is read or changed."""
    import os
    import sys
    from types import SimpleNamespace

    import webview

    from . import api
    from .app import JsApi
    from .game.manager import GameSettings

    def stick(n: int, name: str, vendor: int, product: int, buttons: int, axes: str) -> dict:
        return {"dev": f"{{TEST{n}}}", "name": name, "guid": f"{{{product:04X}{vendor:04X}-0000-0000-0000-504944564944}}", "vendor": vendor,
                "product": product, "buttons": buttons, "axes": axes.split(), "hats": 0, "via": "dinput"}
    game = GameSettings(token=lambda: None, installs=list, prefs=SimpleNamespace(get=lambda k: None), on_refused=lambda e: None,
                        owner=lambda: None, telemetry_ok=lambda ch: None, base="", user_agent="", api_module=api)
    heard: list = []
    game.live = SimpleNamespace(want=True, error=None, via="dinput", events=[], watch=lambda on, who: heard.append([who, on]),
                                axes_of=lambda dev: {"now": {"x": 0.25, "y": -0.5, "z": 0.0}, "reach": {"x": [-1.0, 1.0]}}, sticks=[
        stick(1, "RIGHT VPC Stick WarBRD", 0x3344, 0x40CC, 31, "x y z rotx roty slider1"), stick(2, "T.16000M", 0x044F, 0xB10A, 16, "x y rotz slider1")])
    core = SimpleNamespace(game=game, bindings=SimpleNamespace(items={}), voice=SimpleNamespace(own_keys=list, button_of=lambda k: None))

    class Main(JsApi):
        def status(self):       # the rest of Link is not running here
            return None

        def ai_open(self, on):
            return None

    out: dict = {"ok": False, "error": None}
    window = BindingsWindow(core)
    main = webview.create_window("7Hills Link", url=str(resource("ui", "index.html")), js_api=Main(core, False), width=929, height=874)

    def says(w, question: str) -> dict:
        try:
            return json.loads(w.evaluate_js(question) or "{}") if w and w.events.loaded.is_set() else {}
        except Exception as e:  # noqa: BLE001 - the page is not there yet
            out["said"] = str(e)[:200]
            return {}

    def run() -> None:
        try:
            t0 = time.time()
            while time.time() - t0 < 45 and not (out.get("inside") or {}).get("lit"):
                time.sleep(0.25)
                if main.events.loaded.is_set():
                    main.evaluate_js("if (VIEW !== 'assist') { asTab('bind'); showView('assist') }")
                    out["inside"] = says(main, _INSIDE)
            out["inside_ms"] = round((time.time() - t0) * 1000)
            t0 = time.time()
            window.open()
            out["error"] = window.error
            while window.is_open and time.time() - t0 < 45 and not out.get("lit"):
                time.sleep(0.25)
                out.update(says(window._window, _SAYS), ms=round((time.time() - t0) * 1000))
            out["ok"] = bool(out.get("lit") and out["inside"].get("lit"))
            if out.get("lit"):
                time.sleep(1.5)
                out.update(says(window._window, _KEYS))
                out["vk"] = [keyfind.vk_name(v) for v in (0x4E, 0x25, 0x2E, 0x6F, 0xA3, 0xA5)]     # N, ←, Delete, Num /, Right Ctrl, Right Alt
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
