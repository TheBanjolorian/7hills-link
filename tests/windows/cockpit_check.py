"""Cockpit on a real Windows: the job "cockpit" in .github/workflows/build.yml.

    python tests/windows/cockpit_check.py window|clock|fill|talk <StarCitizen.exe> <folder for the pictures>

Link's own windows, page and menu by the clock, the real core without its loops, and nothing else that is
real: a small site here stands in for 7Net, and game.cs for the game. What is looked at is what Windows
itself says: where the windows are, which one lies on top, who has the focus. The mouse and the keyboard
are Windows' own.

  window   Link starts with its window: Cockpit comes up beside it and is signed in, is hidden with ✕ and
           brought back from the card, lies over the game without taking its focus, and goes back.
  clock    Link starts by the clock: Cockpit comes with the game, and goes back to waiting with it.
  fill     Cockpit fills a screen, as on an Edge screen (here the only one there is, picked by hand), is hidden
           and shown, floats and fills again, and leaves the game alone.
  talk     The Talk tab in Link's own window holds 7Net's page: where the tab is empty, signed in, clicked and
           typed in, away under another tab, a menu and Settings, and Link can be closed with it there.

Exit code 0 when all is well, 1 when something is not, 3 when it did not get through in time."""

import ctypes
import http.server
import logging
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOW, GAME, PICTURES = sys.argv[1], str(Path(sys.argv[2]).resolve()), Path(sys.argv[3])
PICTURES.mkdir(parents=True, exist_ok=True)
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="cockpit-")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from sevenhills_link import api, app, cockpit, core as core_mod, edgekit, edgewin, tray as tray_mod  # noqa: E402

u = ctypes.windll.user32
WM_CLOSE = 0x0010
logging.basicConfig(level=logging.INFO, format="     %(relativeCreated)6d %(name)s: %(message)s", stream=sys.stdout)


# ------------------------------------------------------------------ what stands in for 7Net

class Site(http.server.ThreadingHTTPServer):
    """/edge for whoever is signed in, else on to /login, and /auth/cockpit, which signs the window in with
    a code from Link, as 7Net's own page does (app/auth/cockpit there)."""

    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Page)
        self.codes, self.used, self.served, self.clicks, self.typed = set(), 0, 0, 0, ""
        self.talk = 0            # how often the Talk page was asked for
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def code(self, _token):
        self.codes.add(c := secrets.token_urlsafe(32))
        return {"code": c}


class Page(http.server.BaseHTTPRequestHandler):
    EDGE = """<!doctype html><title>edge</title><body style="margin:0;background:#101820">
<button id=b style="position:fixed;left:0;top:0;width:100%;height:50%;font:32px sans-serif">Cockpit's page</button>
<input id=t placeholder="type here" style="position:fixed;left:0;bottom:0;width:100%;height:50%;font:32px sans-serif;box-sizing:border-box">
<script>b.onclick = () => fetch('/click', {method: 'POST'}); t.oninput = () => fetch('/typed', {method: 'POST', body: t.value})
// As 7Net's pages do (components/edge/useTyping.ts): Link is told while a text box is written in.
let on = false
const set = v => { if (on !== v) { on = v; window.pywebview.api.edge_typing(v) } }
addEventListener('pointerdown', e => { if (e.target === t) setTimeout(() => { if (document.activeElement === t) set(true) }, 0) }, true)
addEventListener('click', e => { if (e.target === t) set(true) }, true)
addEventListener('focusout', () => setTimeout(() => { if (document.activeElement !== t || !document.hasFocus()) set(false) }, 250), true)</script>"""
    SIGN_IN = """<!doctype html><title>signing in</title><script>
let on = false
async function go() {
  if (on) return
  on = true
  for (;;) {
    const a = await window.pywebview.api.edge_sign_in()
    if (a && a.state === 'code' && (await fetch('/auth/cockpit/code', {method: 'POST', body: a.code})).ok)
      return location.replace(new URLSearchParams(location.search).get('next'))
    await new Promise(r => setTimeout(r, 200))
  }
}
addEventListener('pywebviewready', go); if (window.pywebview && window.pywebview.api && window.pywebview.api.edge_sign_in) go()</script>"""

    def answer(self, status, body="", **head):
        self.send_response(status)
        for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": len(body.encode()), "Cache-Control": "no-store", **head}.items():
            self.send_header(k.replace("_", "-"), str(v))
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/edge":
            if "sid=ok" not in (self.headers.get("Cookie") or ""):
                return self.answer(302, Location="/login?next=%2Fedge")
            self.server.served += 1
            self.server.talk += "view=talk" in self.path
            return self.answer(200, self.EDGE)
        self.answer(*{"/login": (200, "<!doctype html><title>login</title>who are you?"), "/auth/cockpit": (200, self.SIGN_IN)}.get(path, (404,)))

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        if self.path == "/click":
            self.server.clicks += 1
        elif self.path == "/typed":
            self.server.typed = body
        elif self.path == "/auth/cockpit/code":
            if body not in self.server.codes:
                return self.answer(403)
            self.server.codes.remove(body)
            self.server.used += 1
            return self.answer(200, Set_Cookie="sid=ok; Path=/; Max-Age=86400; HttpOnly; SameSite=Lax")
        self.answer(200)

    def log_message(self, *_):
        pass


# ------------------------------------------------------------------ looking, and touching

bad: list[str] = []


def ok(what, good, more=""):
    print(f"{'ok  ' if good else 'BAD '} {what}{'  ' + str(more) if more != '' else ''}", flush=True)
    if not good:
        bad.append(what)
    return good


def until(what, f, seconds=20.0, more=lambda: ""):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if f():
                return ok(what, True)
        except Exception as e:  # noqa: BLE001 - not there yet
            last = e
        time.sleep(0.1)
    return ok(what, False, more() or locals().get("last", ""))


def title(hwnd):
    b = ctypes.create_unicode_buffer(200)
    u.GetWindowTextW(hwnd, b, 200)
    return b.value


def front():
    return u.GetForegroundWindow()


class ThreadInfo(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("flags", ctypes.c_uint32), *((n, ctypes.c_void_p) for n in ("active", "focus", "capture", "menu", "moving", "caret")),
                ("rect", ctypes.c_long * 4)]


def typing_goes_to():
    """The window that has the keyboard: its class, which tells whether it is the page or the frame around it."""
    i = ThreadInfo()
    i.size = ctypes.sizeof(i)
    u.GetGUIThreadInfo(0, ctypes.byref(i))
    b = ctypes.create_unicode_buffer(200)
    u.GetClassNameW(ctypes.c_void_p(i.focus), b, 200)
    return b.value or "nothing"


def style(hwnd):
    return u.GetWindowLongPtrW(hwnd, edgekit.GWL_EXSTYLE) & 0xFFFFFFFF


def over(a, b):
    """Does window a lie over window b?"""
    h = u.GetTopWindow(None)
    while h:
        if h in (a, b):
            return h == a
        h = u.GetWindow(h, 2)
    return False


def click(x, y):
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.2)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.05)
    u.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.5)


def keys(text):
    for ch in text:
        vk = u.VkKeyScanW(ord(ch)) & 0xFF
        u.keybd_event(vk, 0, 0, 0)
        u.keybd_event(vk, 0, 2, 0)
        time.sleep(0.08)
    time.sleep(0.4)


def picture(name):
    import mss
    try:
        with mss.mss() as m:
            m.shot(mon=1, output=str(PICTURES / f"{HOW}-{name}.png"))
    except Exception as e:  # noqa: BLE001
        print("     no picture:", e, flush=True)


class Game:
    def __init__(self):
        self.log = Path(os.environ["LOCALAPPDATA"]) / f"game-{secrets.token_hex(3)}.txt"
        self.log.write_text("")
        self.proc = subprocess.Popen([GAME, str(self.log)])
        until("the game is there", self.hwnd)
        self.take_focus()

    def hwnd(self):
        f = edgekit.game_frame()
        return f["hwnd"] if f else None

    def take_focus(self):
        """The member clicks in the game, up to the left where nothing lies over it."""
        click(30, 30)
        until("the game has the focus", lambda: front() == self.hwnd(), 5, lambda: title(front()))

    def said(self, what):
        return self.log.read_text().split("\n").count(what)

    def close(self):
        self.proc.kill()
        self.proc.wait()


class Rig:
    """Link, started the way the app starts, and what can be asked of it from outside."""

    def __init__(self):
        site = self.site = Site()
        edgewin.SITE = site.url
        api.window_code = site.code

        def offline(*a, **k):
            raise api.ApiError(0, "this check has no 7Net")
        api._call = offline
        cockpit.GAME_GONE_S = 2.0
        core = self.core = core_mod.Core()
        core.run = lambda: None
        core.token, core.linked, core.member, core.cockpit = "check", True, {"id": "me", "name": "Check"}, {"open": True, "proved": True}
        core.signin.note(core.cockpit)
        core.prefs.set("edge_hide_capture", False)       # or the pictures would be without it
        core.prefs.set("guide_done", True)
        core.prefs.set("cockpit_settled", True)
        if HOW == "talk":
            core.prefs.set("edge_window", False)         # the pane signs in first, and Cockpit after it with the same sign-in
        app.Core = lambda: core
        if HOW == "fill":
            edgewin.save_choice(edgewin.monitor_id(next(m for m in edgekit.monitors() if m["main"])), "fill")
        rig = self

        class Seen(tray_mod.Tray):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                rig.tray = self
        tray_mod.Tray = Seen

        class Side(cockpit.Cockpit):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                rig.side = self
        cockpit.Cockpit = Side

    def item(self):
        """Cockpit in the menu by the clock."""
        return next(i for i in self.tray.icon.menu.items if i.text == "Cockpit")

    @property
    def link(self):
        return edgekit.find_window("7Hills Link")

    @property
    def cock(self):
        return edgekit.find_window(edgewin.TITLE)

    def seen(self):
        return edgekit.on_screen(self.cock)

    @staticmethod
    def page(js, name="7Hills Link"):
        import webview
        return next(w for w in webview.windows if w.title == name).evaluate_js(js)

    def card(self):
        return self.page("!document.getElementById('cockCard').classList.contains('hidden')")

    def tap(self):
        """The upper half of Cockpit's page is one button."""
        a, b, c, d = edgekit.window_rect(self.cock)
        click((a + c) // 2, b + 40 + (d - b - 40) // 4)


# ------------------------------------------------------------------ what is checked

def ordinary(rig, when):
    s = style(rig.cock)
    ok(f"{when}: an ordinary window", not s & edgekit.WS_EX_NOACTIVATE and s & edgekit.WS_EX_APPWINDOW and not s & edgekit.WS_EX_LAYERED
       and not edgekit.is_topmost(rig.cock), hex(s))


def over_the_game(rig, game, when):
    screen = next(m for m in edgekit.monitors() if m["main"])["rect"]
    until(f"{when}: over the game, down to the right", lambda: edgekit.window_rect(rig.cock) == edgekit.over_game(screen, edgekit.scale()), 10,
          lambda: (edgekit.window_rect(rig.cock), edgekit.over_game(screen, edgekit.scale())))
    until(f"{when}: it lies on top", lambda: edgekit.is_topmost(rig.cock) and over(rig.cock, game.hwnd()), 10)
    ok(f"{when}: it cannot take the focus", style(rig.cock) & edgekit.WS_EX_NOACTIVATE, hex(style(rig.cock)))
    ok(f"{when}: the game still has it", front() == game.hwnd(), title(front()))


def taps_leave_the_game_in_front(rig, game, when):
    lost, had = game.said("back"), rig.site.clicks
    for _ in range(3):
        rig.tap()
    until(f"{when}: three taps reach the page", lambda: rig.site.clicks == had + 3, 5, lambda: rig.site.clicks - had)
    ok(f"{when}: and the game never lost the focus", front() == game.hwnd() and game.said("back") == lost, f"{title(front())}, lost {game.said('back') - lost}")
    typed, went = game.said("key x"), rig.site.typed
    keys("x")
    ok(f"{when}: what is typed goes to the game", game.said("key x") == typed + 1 and rig.site.typed == went, repr(rig.site.typed))


def a_text_box_takes_the_keyboard(rig, game, when):
    """0.63.1: what is typed during the game goes into the box that was tapped, and after it to the game."""
    a, b, c, d = edgekit.window_rect(rig.cock)
    for n in (1, 2):
        typed, went = game.said("key y"), len(rig.site.typed)
        click((a + c) // 2, b + 40 + (d - b - 40) * 3 // 4)
        time.sleep(0.6)
        keys("yyy")
        until(f"{when}: a tapped text box can be typed in ({n})", lambda: len(rig.site.typed) == went + 3 and game.said("key y") == typed, 5,
              lambda: (rig.site.typed, game.said("key y") - typed, title(front()), typing_goes_to()))
        rig.tap()
        until(f"{when}: beside the box, and the game has the keyboard again ({n})", lambda: front() == game.hwnd(), 5, lambda: title(front()))
        ok(f"{when}: it cannot take the focus after it ({n})", style(rig.cock) & edgekit.WS_EX_NOACTIVATE, hex(style(rig.cock)))
    until(f"{when}: still on top after it", lambda: edgekit.is_topmost(rig.cock) and over(rig.cock, game.hwnd()), 5)


def window(rig):
    until("Link and Cockpit are on the screen", lambda: edgekit.on_screen(rig.link) and rig.seen(), 60)
    until("Cockpit is signed in by Link", lambda: rig.site.served and rig.site.used == 1, 40, lambda: (rig.site.served, rig.site.used))
    time.sleep(2)
    a, b = edgekit.window_rect(rig.link), edgekit.window_rect(rig.cock)
    work = next(m for m in edgekit.monitors() if m["main"])["work"]
    want = edgekit.beside(work, a, edgekit.scale())
    ok("they stand side by side, equally high", b == want[1] and a == want[0] and a[1] == b[1] and a[3] == b[3], (a, b, work))
    ordinary(rig, "beside Link")
    picture("1-beside")

    a, b, c, d = home = edgekit.window_rect(rig.cock)
    for n, text in enumerate(("hej", "hejhej"), 1):
        # One click in the text box has to do, also when the window was not the one in front.
        edgekit.give_focus(rig.link)
        click((a + c) // 2, b + 40 + (d - b - 40) * 3 // 4)
        has = rig.page("document.hasFocus() + ' ' + document.activeElement.tagName", edgewin.TITLE)
        keys("hej")
        # The page tells the site about every letter: the last one can still be on its way.
        until(f"without the game it can be typed in ({n})", lambda: rig.site.typed == text and front() == rig.cock, 5, lambda: (rig.site.typed, title(front()), typing_goes_to(), has))

    first = rig.cock
    u.PostMessageW(first, WM_CLOSE, 0, 0)
    until("the cross hides it", lambda: not rig.seen(), 5)
    ok("it is only hidden", u.IsWindow(first) and rig.core.prefs.get("edge_window") is False)
    until("Link's page has the card", rig.card, 6)
    until("the menu by the clock has no tick", lambda: rig.item().checked is False, 5)
    picture("2-card")
    rig.page("document.getElementById('cockBtn').click()")
    until("Show Cockpit brings it back", rig.seen, 6)
    ok("the same window, where it was", rig.cock == first and edgekit.window_rect(rig.cock) == home, edgekit.window_rect(rig.cock))
    until("and the card is gone", lambda: not rig.card(), 6)
    until("the tick is back", lambda: rig.item().checked is True, 5)

    game = Game()
    over_the_game(rig, game, "the game started")
    picture("3-game")
    taps_leave_the_game_in_front(rig, game, "over the game")
    a_text_box_takes_the_keyboard(rig, game, "over the game")
    taps_leave_the_game_in_front(rig, game, "after the text box")

    edgekit.give_focus(rig.link)
    until("Link in front: Cockpit does not lie over it", lambda: front() == rig.link and not edgekit.is_topmost(rig.cock) and over(rig.link, rig.cock), 5,
          lambda: (title(front()), edgekit.is_topmost(rig.cock)))
    game.take_focus()
    until("back in the game: over it again", lambda: edgekit.is_topmost(rig.cock) and over(rig.cock, game.hwnd()), 5)

    lost = game.said("back")
    rig.page("window.pywebview.api.edge_hide()", edgewin.TITLE)
    until("Hide Cockpit in its own menu", lambda: not rig.seen(), 5)
    ok("the game keeps the focus", front() == game.hwnd() and game.said("back") == lost, title(front()))
    rig.item()(rig.tray.icon)
    until("the menu by the clock shows it", rig.seen, 6)
    game.take_focus()
    over_the_game(rig, game, "shown again")

    cockpit.HIDDEN_S = 1.0
    rig.item()(rig.tray.icon)
    until("hidden for long, it is closed", lambda: not u.IsWindow(first), 10)
    cockpit.HIDDEN_S = 300.0
    game.take_focus()
    lost = game.said("back")
    rig.item()(rig.tray.icon)
    until("a new one comes up", rig.seen, 30)
    until("signed in since before", lambda: rig.site.served >= 2 and rig.site.used == 1, 20, lambda: (rig.site.served, rig.site.used))
    time.sleep(1)
    print(f"     the game lost the focus {game.said('back') - lost} times while the window was made", flush=True)
    over_the_game(rig, game, "made anew during the game")
    taps_leave_the_game_in_front(rig, game, "the new window")

    game.close()
    until("after the game it is back beside Link", lambda: edgekit.window_rect(rig.cock) == home, 12, lambda: edgekit.window_rect(rig.cock))
    time.sleep(1)
    ordinary(rig, "after the game")
    picture("4-after")

    u.PostMessageW(rig.link, WM_CLOSE, 0, 0)
    until("Link's cross puts it by the clock", lambda: not edgekit.is_visible(rig.link), 5)
    ok("and Cockpit stays", rig.seen())
    memory()


def clock(rig):
    time.sleep(12)
    ok("by the clock, neither window is seen", not edgekit.is_visible(rig.link) and not rig.seen(), rig.cock)
    game = Game()
    lost = game.said("back")
    until("Cockpit comes with the game", rig.seen, 40)
    until("and is signed in", lambda: rig.site.served, 40)
    time.sleep(2)
    print(f"     the game lost the focus {game.said('back') - lost} times while the window was made", flush=True)
    over_the_game(rig, game, "came with the game")
    taps_leave_the_game_in_front(rig, game, "came with the game")
    picture("1-game")
    game.close()
    until("it goes back to waiting", lambda: not rig.seen(), 12)
    ok("nobody hid it", rig.core.prefs.get("edge_window") is True)
    app.instance.signal_running()                       # Link is started once more
    until("with Link's window it is there again", lambda: edgekit.on_screen(rig.link) and rig.seen(), 15)
    picture("2-link")


def fill(rig):
    whole = next(m for m in edgekit.monitors() if m["main"])["rect"]
    fills = lambda: rig.seen() and edgekit.window_rect(rig.cock) == whole  # noqa: E731
    until("Cockpit fills the screen", fills, 60, lambda: edgekit.window_rect(rig.cock))
    until("and is signed in", lambda: rig.site.served and rig.site.used == 1, 40, lambda: (rig.site.served, rig.site.used))
    ordinary(rig, "filled, without the game")
    picture("1-filled")
    first = rig.cock
    rig.page("window.pywebview.api.edge_hide()", edgewin.TITLE)
    until("Hide Cockpit in its own menu", lambda: not rig.seen() and u.IsWindow(first), 5)
    until("Link's page has the card", rig.card, 6)
    rig.page("document.getElementById('cockBtn').click()")
    until("shown again it fills the screen", lambda: fills() and rig.cock == first, 6, lambda: edgekit.window_rect(rig.cock))

    rig.page("window.pywebview.api.edge_place('window')", edgewin.TITLE)
    floats = edgekit.shape_rect(next(m for m in edgekit.monitors() if m["main"])["work"], "standard")
    until("let to float it is a window on the same screen", lambda: rig.seen() and rig.cock != first and edgekit.window_rect(rig.cock) == floats, 30,
          lambda: (edgekit.window_rect(rig.cock), floats))
    until("signed in since before", lambda: rig.site.served >= 2 and rig.site.used == 1, 20, lambda: (rig.site.served, rig.site.used))
    picture("2-floating")
    second = rig.cock
    rig.page("window.pywebview.api.edge_place('fill')", edgewin.TITLE)
    until("and fills it again", lambda: fills() and rig.cock != second, 30, lambda: edgekit.window_rect(rig.cock))

    game = Game()
    time.sleep(2)
    ok("a game on the same screen is not covered", not edgekit.is_topmost(rig.cock) and over(game.hwnd(), rig.cock) and front() == game.hwnd(), title(front()))
    ok("and Cockpit cannot take its focus", style(rig.cock) & edgekit.WS_EX_NOACTIVATE, hex(style(rig.cock)))
    game.close()
    time.sleep(4)
    ok("after the game it still fills the screen", fills(), edgekit.window_rect(rig.cock))
    ordinary(rig, "after the game")


def talk(rig):
    until("Link is on the screen", lambda: edgekit.on_screen(rig.link), 60)
    until("it has the tab Talk", lambda: rig.page("!document.getElementById('tabTalk').classList.contains('hidden')"), 15)
    pane = rig.side.pane
    rig.page("showView('talk')")
    until("7Net's Talk page is made", lambda: pane.window is not None, 30, lambda: pane.error)
    hwnd = edgekit.handle_of(pane.window)
    until("and signed in by Link", lambda: rig.site.talk >= 1, 40, lambda: (rig.site.served, rig.site.used))

    def hole():
        """Where the tab is empty, on the screen."""
        x, y, w, h = rig.page("(() => { const b = document.getElementById('talkHole').getBoundingClientRect(), k = devicePixelRatio; return [b.left * k, b.top * k, b.width * k, b.height * k] })()")
        at = (ctypes.c_long * 2)(0, 0)
        u.ClientToScreen(rig.link, ctypes.byref(at))
        return tuple(round(n) for n in (at[0] + x, at[1] + y, at[0] + x + w, at[1] + y + h))

    def lies():
        a, b = window_rect(hwnd), hole()
        return edgekit.is_visible(hwnd) and all(abs(m - n) <= 2 for m, n in zip(a, b))

    def window_rect(h):
        r = (ctypes.c_long * 4)()
        u.GetWindowRect(h, ctypes.byref(r))
        return tuple(r)
    until("it lies where the tab is empty", lies, 10, lambda: (window_rect(hwnd), hole()))
    ok("it is a part of Link's window", u.IsChild(rig.link, hwnd), hex(u.GetWindowLongPtrW(hwnd, -16) & 0xFFFFFFFF))
    time.sleep(2)
    picture("1-talk")

    def drawn():
        """The page's own light button and text box, as they stand on the screen: the corners of each half."""
        import mss
        a, b, c, d = window_rect(hwnd)
        with mss.mss() as m:
            shot = m.grab({"left": a, "top": b, "width": c - a, "height": d - b})
        return [shot.pixel(x, y) for x in (20, c - a - 20) for y in (20, d - b - 20)]
    until("the page is drawn all over it", lambda: all(min(p) > 200 for p in drawn()), 8, drawn)

    def tap(part):
        a, b, c, d = window_rect(hwnd)
        click((a + c) // 2, b + (d - b) * part // 4)
    for n, text in enumerate(("hej", "hejhej"), 1):
        had = rig.site.clicks
        tap(1)
        until(f"a click reaches it ({n})", lambda: rig.site.clicks == had + 1, 5, lambda: rig.site.clicks - had)
        tap(3)
        keys("hej")
        until(f"it can be typed in ({n})", lambda: rig.site.typed == text, 5, lambda: (rig.site.typed, title(front()), typing_goes_to()))
        ok(f"and Link is the window in front ({n})", front() == rig.link, title(front()))

    a, b, c, d = edgekit.window_rect(rig.link)
    edgekit.move_window(rig.link, (a + 40, b + 20, c - 60, d - 50))
    until("it follows when Link is made smaller", lies, 8, lambda: (window_rect(hwnd), hole()))
    u.ShowWindow(rig.link, 3)
    until("and when Link fills the screen", lies, 8, lambda: (window_rect(hwnd), hole()))
    picture("2-large")
    u.ShowWindow(rig.link, 9)
    until("and back", lies, 8, lambda: (window_rect(hwnd), hole()))
    until("still drawn all over it", lambda: all(min(p) > 200 for p in drawn()), 8, drawn)

    gone = lambda: not edgekit.is_visible(hwnd)  # noqa: E731
    rig.page("togglePresenceMenu()")
    until("the status menu is not under it", gone, 5)
    picture("3-menu")
    rig.page("togglePresenceMenu()")
    until("the menu closed, it is back", lies, 5)
    rig.page("showView('home')")
    until("another tab takes it away", gone, 5)
    rig.page("showView('talk')")
    until("and Talk brings it back", lies, 5)
    rig.page("toggleSettings()")
    until("Settings takes it away", gone, 5)
    rig.page("toggleSettings()")
    until("and it comes back after them", lies, 5)
    until("drawn again after it was hidden", lambda: all(min(p) > 200 for p in drawn()), 8, drawn)
    ok("the same page all the time", edgekit.handle_of(pane.window) == hwnd and rig.site.talk == 1, rig.site.talk)

    rig.side.show()
    until("Cockpit beside it", rig.seen, 30)
    until("signed in with the same sign-in", lambda: rig.site.served >= 2 and rig.site.used == 1, 20, lambda: (rig.site.served, rig.site.used))
    time.sleep(2)
    picture("4-with-cockpit")

    u.PostMessageW(rig.link, WM_CLOSE, 0, 0)
    until("Link's cross puts it by the clock", lambda: not edgekit.is_visible(rig.link), 5)
    app.instance.signal_running()
    until("and with Link it is there again", lambda: edgekit.on_screen(rig.link) and lies(), 15)
    memory()


def memory():
    import psutil
    me = psutil.Process()
    kids = [(p.name(), p.memory_info().rss >> 20) for p in me.children(recursive=True)]
    print(f"     memory: Link {me.memory_info().rss >> 20} MB, and {len(kids)} WebView2 processes {sum(m for _, m in kids)} MB", flush=True)


def main():
    rig = Rig()

    def run():
        try:
            {"window": window, "clock": clock, "fill": fill, "talk": talk}[HOW](rig)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            bad.append(f"{type(e).__name__}: {e}")
        print("     quitting", flush=True)
        rig.tray.icon.menu.items[-1](rig.tray.icon)     # Quit, in the menu by the clock

    def too_long():
        print("BAD  it did not get through in time", flush=True)
        picture("stuck")
        os._exit(3)
    t = threading.Timer(280, too_long)
    t.daemon = True
    t.start()
    threading.Thread(target=run, daemon=True).start()
    app.run_window(None, autostart=HOW == "clock")
    ok("Quit ends Link, with both windows", True)
    print(f"\n{HOW}: {'all well' if not bad else str(len(bad)) + ' wrong: ' + '; '.join(bad)}", flush=True)
    os._exit(1 if bad else 0)


main()
