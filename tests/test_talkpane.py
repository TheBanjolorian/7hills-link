"""Talk in Link's own window (0.65.0, talkpane.py): 7Net's own page, never a copy of it. What Windows does with it is
looked at in tests/windows/cockpit_check.py, talk."""
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from sevenhills_link import edgekit, edgewin, talkpane
from sevenhills_link.app import JsApi
from sevenhills_link.cockpit import Cockpit

UI = (Path(__file__).resolve().parents[1] / "src" / "sevenhills_link" / "ui" / "index.html").read_text(encoding="utf-8")
HOLE = [0, 52, 964, 694]


class Event(list):
    def __iadd__(self, f):
        self.append(f)
        return self


class Window:
    def __init__(self, title, **kw):
        self.title, self.kw, self.url, self.said, self.voice, self.cleared = title, kw, kw["url"], [], False, False
        self.events = SimpleNamespace(closed=Event(), loaded=Event())

    def get_current_url(self):
        return self.url

    def load_url(self, url):
        self.url = url

    def evaluate_js(self, js):
        self.said.append(js)
        return self.voice if "data-vc" in js else None

    def clear_cookies(self):
        self.cleared = True

    def destroy(self):
        for f in self.events.closed:
            f()


@pytest.fixture
def rig(monkeypatch):
    made, laid, now = [], [], [100.0]

    def create(title, **kw):
        made.append(Window(title, **kw))
        return made[-1]
    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(create_window=create, screens=[]))
    monkeypatch.setattr(talkpane.TalkPane, "possible", staticmethod(lambda: True))
    monkeypatch.setattr(edgekit, "put_inside", lambda w, parent: True)
    monkeypatch.setattr(edgekit, "lay_inside", lambda w, place: laid.append(place) or True)
    core = SimpleNamespace(linked=True, cockpit_open=lambda: True, prefs=SimpleNamespace(get=lambda k: None, set=lambda k, v: None), status=lambda: {})
    owner = edgewin.EdgeWindow(core)
    pane = talkpane.TalkPane(core, owner, object(), clock=lambda: now[0])
    return SimpleNamespace(core=core, owner=owner, pane=pane, made=made, laid=laid, now=now)


def test_it_is_7nets_own_page_made_when_the_tab_opens(rig):
    assert rig.pane.place(None) == {"open": False, "error": None} and rig.made == []
    assert rig.pane.place(HOLE)["open"]
    w, = rig.made
    assert w.url == "https://www.7hills.space/edge?view=talk"
    assert w.kw["hidden"] and w.kw["frameless"] and not w.kw["focus"] and not w.kw["easy_drag"]
    rig.pane.place(HOLE), rig.pane.place([0, 52, 800, 500]), rig.pane.place(None), rig.pane.place(HOLE)
    assert len(rig.made) == 1 and rig.laid == [(0, 52, 964, 694), (0, 52, 800, 500), None, (0, 52, 964, 694)]


def test_only_for_who_has_cockpit_and_only_where_it_can_be(rig, monkeypatch):
    rig.core.cockpit_open = lambda: False
    assert not rig.pane.place(HOLE)["open"]
    rig.core.cockpit_open = lambda: True
    monkeypatch.setattr(talkpane.TalkPane, "possible", staticmethod(lambda: False))
    assert not rig.pane.place(HOLE)["open"] and rig.made == []


@pytest.mark.parametrize("rect", [[0, 0, 10, 10], [0, 0, "x", 5], [-5, 0, 500, 500], [0, 0, float("nan"), 500], [0, 0, float("inf"), 500], [1, 2, 3], "no"])
def test_a_place_that_cannot_be_is_none(rect):
    assert talkpane.good_place(rect) is None


def test_hidden_for_long_it_is_closed_but_never_with_the_voice_in_it(rig):
    rig.pane.place(HOLE), rig.pane.place(None)
    w, = rig.made
    w.voice = True
    rig.now[0] += 400
    rig.pane.tidy(300)
    assert rig.pane.window is w
    w.voice = False
    rig.now[0] += 200
    rig.pane.tidy(300)
    assert rig.pane.window is w          # looked at again after as long
    rig.now[0] += 200
    rig.pane.tidy(300)
    assert rig.pane.window is None
    assert rig.pane.place(HOLE)["open"] and len(rig.made) == 2
    rig.now[0] += 4000
    rig.pane.tidy(300)
    assert rig.pane.window is rig.made[1]                # it is being looked at
    rig.core.linked = False
    rig.pane.tidy(300)
    assert rig.pane.window is None


def test_hidden_cockpit_is_not_closed_with_the_voice_in_it_either(rig):
    w = rig.owner._window = Window("Cockpit", url="https://www.7hills.space/edge")
    w.voice, rig.owner._hidden_at = True, time.monotonic() - 400
    rig.owner.tidy(300)
    assert rig.owner._window is w
    w.voice, rig.owner._hidden_at = False, time.monotonic() - 400
    rig.owner.tidy(300)
    assert rig.owner._window is None


def test_a_pressed_vc_channel_opens_in_the_tab_and_nowhere_else(rig):
    side = SimpleNamespace(pane=rig.pane, window=rig.owner, show=lambda: pytest.fail("Cockpit was opened"), status=lambda: {})
    js = JsApi.__new__(JsApi)
    js._cockpit, js.status = side, lambda: {}
    js.voice_room("room:own:1")
    assert rig.owner.take_vc() is None and rig.owner.take_vc(edgewin.PANE) == "room:own:1" and rig.owner.take_vc(edgewin.PANE) is None


def test_it_hears_the_talk_key_and_has_no_place_of_its_own(rig):
    rig.pane.place(HOLE)
    rig.owner.tell_vc({"down": True})
    end = time.time() + 2
    while time.time() < end and not rig.made[0].said:
        time.sleep(0.01)
    assert "7net-link-vc" in rig.made[0].said[0]
    rig.owner._game = (0, 0, 1920, 1080)
    rig.owner.type_in(edgewin.PANE, True)
    assert rig.owner.typing == ""


def test_it_goes_before_links_own_window_and_with_the_link(rig):
    rig.pane.place(HOLE)
    rig.pane.forget()
    assert rig.made[0].cleared and rig.pane.window is None
    rig.pane.place(HOLE)
    side = Cockpit(rig.core, rig.owner, SimpleNamespace(seen=lambda g: True))
    side.pane = rig.pane
    assert side.status()["talk"] == {"open": True, "error": None}
    side.quit()
    assert rig.pane.window is None and not rig.pane.place(HOLE)["open"]


def test_nothing_of_talk_is_drawn_in_link():
    """Decided 2027-01-02: the Talk tab is always the same as Cockpit's. It is 7Net's page, so the tab itself is empty."""
    view = re.search(r'<div class="view hidden" id="talkView".*?\n  </div>\n', UI, re.S).group(0)
    assert re.findall(r'id="(\w+)"', view) == ["talkView", "talkHole", "talkNote"]
    assert not re.search(r"<(button|input|nav|section|svg|ul|form)", view)
