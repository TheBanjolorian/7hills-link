"""Cockpit (cockpit.py, edgewin.EdgeWindow, 0.48.0): when it shows, where, and how it is hidden.

Decided 2026-12-23: it comes up by itself beside Link, can be hidden and shown again, lies over the
game while that is in front, and moves into an Edge screen when there is one. The desktop is
cockpit_desk.py's."""

import json
import sys
from unittest.mock import MagicMock

import pytest

from cockpit_desk import EDGE, G9, QHD, SIDE, Core, Desk, Rig, Win, screen
from sevenhills_link import app, cockpit, edgekit, edgewin
from sevenhills_link import prefs as prefs_mod

SITE = edgewin.SITE


@pytest.fixture
def desk(monkeypatch, tmp_path):
    return lambda *screens, **k: Desk(monkeypatch, tmp_path, *screens, **k)


def inside(rect, area):
    return area[0] <= rect[0] < rect[2] <= area[2] and area[1] <= rect[1] < rect[3] <= area[3]


# ------------------------------------------------------------------ the places, worked out

@pytest.mark.parametrize("work, k", [((0, 0, 2560, 1392), 1.0), ((0, 0, 1920, 1032), 1.0), ((0, 0, 3840, 2088), 1.5), ((-1920, 0, 0, 1040), 1.0)])
def test_beside_link_they_are_a_pair_of_the_same_height(work, k):
    a, b = work[0] + round(100 * k), work[1] + round(60 * k)
    link, other = edgekit.beside(work, (a, b, a + round(980 * k), b + round(780 * k)), k)
    assert inside(link, work) and inside(other, work) and not edgekit.overlap(link, other)
    assert (link[1], link[3]) == (other[1], other[3]) and other[0] - link[2] == round(8 * k)
    assert link[2] - link[0] == round(980 * k)                                     # Link keeps its size
    assert abs((link[0] - work[0]) - (work[2] - other[2])) <= 1                       # in the middle, as one


def test_on_a_small_screen_it_stands_upright_and_else_lies_over_link():
    link, other = edgekit.beside((0, 0, 1600, 852), (300, 40, 1280, 820))
    assert not edgekit.overlap(link, other) and other[3] - other[1] > other[2] - other[0]
    link, other = edgekit.beside((0, 0, 1366, 720), (193, 0, 1173, 712))
    assert link == (193, 0, 1173, 712) and edgekit.overlap(link, other)                # no room: Link stays
    assert inside(other, (0, 0, 1366, 720)) and other[0] > link[0]


@pytest.mark.parametrize("rect, k", [((0, 0, 2560, 1440), 1.0), ((0, 0, 1920, 1080), 1.0), ((0, 0, 3840, 2160), 1.5), ((0, 0, 5120, 1440), 1.0),
                                     ((1920, -200, 3360, 700), 1.0)])
def test_over_the_game_the_middle_stays_free(rect, k):
    x = edgekit.over_game(rect, k)
    assert inside(x, rect)
    mid = ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
    assert x[0] > mid[0] and x[1] > mid[1]                      # right of the crosshair and below it
    assert (x[2] - x[0]) < (rect[2] - rect[0]) / 2 and rect[2] - x[2] == rect[3] - x[3] == round(12 * k)


def test_alone_it_stands_in_the_middle():
    assert edgekit.alone((0, 0, 2560, 1392)) == (640, 316, 1920, 1076)
    assert inside(edgekit.alone((0, 0, 1366, 720)), (0, 0, 1366, 720))


def test_without_the_game_it_is_an_ordinary_window_and_with_it_it_never_takes_the_focus():
    noact, tool, app = edgekit.WS_EX_NOACTIVATE, edgekit.WS_EX_TOOLWINDOW, edgekit.WS_EX_APPWINDOW
    calm = edgekit.dressed(noact | tool | edgekit.WS_EX_LAYERED | 0x100, playing=False)
    assert calm == 0x100 | app
    game = edgekit.dressed(calm, playing=True)
    assert game & noact and game & tool and not game & app and game & 0x100
    typed = edgekit.dressed(calm, playing=True, keyboard=True)       # a sign-in form: it must be typed in
    assert not typed & noact and typed & tool


def test_a_wide_monitor_is_not_an_edge_screen():
    assert edgekit.desk_strip(2560, 720, 355)            # the Xeneon Edge
    assert edgekit.desk_strip(1920, 515, 220)            # smaller ones like it
    assert not edgekit.desk_strip(5120, 1440, 1193)      # a 49" monitor
    assert not edgekit.desk_strip(3840, 1080, 1196)
    assert not edgekit.desk_strip(3440, 1440, 800)
    # A screen that has not told Windows how large it is: Windows answers as if it had 96 dots to the inch.
    assert edgekit.desk_strip(2560, 720, 677) and not edgekit.desk_strip(5120, 1440, 1355)
    assert edgekit.desk_strip(2560, 720) and not edgekit.desk_strip(5120, 1440) and not edgekit.desk_strip(100, 0)


# ------------------------------------------------------------------ it comes up by itself

def test_it_comes_up_beside_link_when_link_starts(desk):
    r = Rig(desk(QHD)).start()
    assert r.seen() and not edgekit.overlap(r.win.rect, r.own.rect)
    assert inside(r.win.rect, QHD["work"]) and inside(r.own.rect, QHD["work"])
    assert r.win.url == SITE + "/edge" and r.win.playing is False          # an ordinary window
    assert r.desk.front is not r.win or not r.desk.game                    # and nothing was in front of the game
    assert r.side.status()["card"] is False


def test_by_the_clock_link_waits_with_it_until_its_own_window_opens(desk):
    r = Rig(desk(QHD), tray=True).start().later(30)
    assert r.win is None and r.side.status()["card"] is True
    r.own.show()
    r.side.link_shown()
    assert r.side.status()["coming"] is True and r.side.status()["card"] is False      # no card that blinks past
    assert r.later().seen()


def test_on_an_edge_screen_it_is_there_at_once_and_fills_it(desk):
    r = Rig(desk(QHD, EDGE), tray=True).start()
    assert r.seen() and r.win.kw["fullscreen"] is True and r.win.rect == EDGE["rect"]
    assert r.side.status()["mode"] == "fill"


def test_it_waits_for_the_link_and_comes_with_it(desk):
    r = Rig(desk(QHD), Core(linked=False)).start().later(20)
    assert r.win is None and r.side.status()["card"] is False            # the page says "Link this PC" instead
    r.side.show()
    assert r.win is None
    r.core.token, r.core.linked, r.core.member = "tok", True, {"id": "me"}
    r.side.linked()
    assert r.later().seen()


def test_it_waits_for_7net_to_answer(desk):
    r = Rig(desk(QHD), Core(member=False)).start().later(10)
    assert r.win is None and r.side.status()["coming"]
    r.later(10)
    assert r.side.status()["card"] is True                               # it has taken long: the way in is shown
    r.core.member = {"id": "me"}
    assert r.later().seen()


def test_a_member_who_may_not_open_it_never_sees_it(desk):
    core = Core()
    core.allowed = False
    r = Rig(desk(QHD), core).start().later(5)
    assert r.win is None and r.side.status() | {"card": False, "may": False} == r.side.status()
    r.side.show()
    assert r.win is None
    core.allowed = True
    r.side.show()
    assert r.seen()
    core.allowed = False                                                  # taken away while it is up
    assert r.later().win is None and core.prefs["edge_window"] is True     # not the member's own word


def test_it_says_why_it_could_not_open(desk):
    d = desk(QHD)
    d.fail = RuntimeError("WebView2 is missing")
    r = Rig(d).start()
    st = r.side.status()
    assert st["error"] == "WebView2 is missing" and st["card"] is True and st["open"] is False
    d.fail = None
    r.side.show()
    assert r.seen() and r.side.status()["error"] is None


# ------------------------------------------------------------------ hidden, and shown again

def test_the_cross_hides_it_and_the_card_brings_the_same_window_back(desk):
    r = Rig(desk(QHD)).start()
    w = r.win
    w.drag((1300, 200, 2300, 900))
    r.settle()
    w.cross()
    assert w.alive and not r.seen()
    assert r.core.prefs["edge_window"] is False and r.side.status()["card"] is True
    assert r.told == []                                   # Link's page with the card on is right there
    assert not r.later(60).seen()                         # hidden is hidden
    r.side.show()
    assert r.win is w and r.seen() and w.rect == (1300, 200, 2300, 900) and r.core.prefs["edge_window"] is True
    assert r.side.status()["card"] is False


def test_hidden_from_where_link_cannot_be_seen_it_says_where_it_went(desk):
    r = Rig(desk(QHD)).start()
    r.own.hide()
    r.win.cross()
    assert r.told == [(cockpit.HIDDEN_TITLE, cockpit.HIDDEN_TEXT)]
    r.side.show()
    r.side.hide()                                         # from Link's own page or the menu by the clock
    assert len(r.told) == 1
    # Link's window is there, but the game covers it.
    r.own.show()
    r.side.show()
    r.desk.play()
    r.later()
    r.second.asked_to_hide("menu")
    assert len(r.told) == 2


def test_hidden_stays_hidden_when_link_and_the_game_start_again(desk):
    d = desk(QHD)
    r = Rig(d, Core(edge_window=False)).start().later(10)
    d.play()
    r.later(10)
    r.side.link_shown()
    assert r.later(5).win is None and r.side.status()["card"] is True


def test_hidden_for_five_minutes_it_is_closed_and_opens_where_it_was(desk):
    r = Rig(desk(QHD)).start()
    r.win.drag((1300, 200, 2300, 900))
    r.settle()
    first = r.win
    r.side.hide()
    r.second._hidden_at -= cockpit.HIDDEN_S - 5
    assert r.later().win is first
    r.second._hidden_at -= 10
    assert r.later().win is None and not first.alive
    r.side.show()
    assert r.seen() and r.win is not first and r.win.rect == (1300, 200, 2300, 900)


def test_windows_shutting_down_is_not_the_member_closing_it(desk):
    r = Rig(desk(QHD)).start()
    r.desk.down = True
    r.win.cross()
    assert r.win is None and r.core.prefs["edge_window"] is True


def test_quitting_link_closes_it_and_keeps_the_members_word(desk):
    r = Rig(desk(QHD)).start()
    w = r.win
    r.side.quit()
    assert not w.alive and r.core.prefs["edge_window"] is True


def test_the_menu_by_the_clock_turns_it_on_and_off(desk):
    r = Rig(desk(QHD)).start()
    r.side.toggle()
    assert not r.seen()
    r.side.toggle()
    assert r.seen()


def test_hide_cockpit_in_the_windows_own_menu(desk):
    r = Rig(desk(QHD, EDGE)).start()
    api = edgewin.EdgeApi(r.core, lambda: SITE + "/edge", owner=r.second)
    assert api.edge_hide() == {"ok": True} and r.seen()       # it answers before the window goes
    r.settle()
    assert not r.seen() and r.core.prefs["edge_window"] is False
    r.side.show()
    assert r.seen() and r.win.rect == EDGE["rect"]
    for other in (edgewin.EdgeApi(r.core, lambda: "https://evil.example/edge", owner=r.second),
                  edgewin.EdgeApi(r.core, lambda: SITE + "/edge", owner=r.second, key="map")):
        assert other.edge_hide() == {"ok": False}
    assert r.settle().seen()


def test_unlinked_it_closes_and_forgets_who_was_signed_in(desk):
    r = Rig(desk(QHD)).start()
    w = r.win
    r.core.token, r.core.linked, r.core.member = None, False, None
    r.side.unlinked()
    assert not w.alive and w.cookies is False
    assert r.core.prefs["edge_window"] is True and r.later(5).win is None      # linked again, it comes again


# ------------------------------------------------------------------ while the game runs

def test_over_the_game_and_back_to_the_desktop(desk):
    r = Rig(desk(QHD)).start()
    home = r.win.rect
    game = r.desk.play()
    r.later()
    assert r.win.rect == edgekit.over_game(QHD["rect"]) and r.win.playing is True and r.win.top is True
    assert r.desk.windows[-1] is r.win and r.desk.front is game           # over it, and the game has the focus
    r.win.drag((40, 900, 900, 1400))
    r.settle()
    r.desk.stop_playing()
    r.later(4)
    assert r.win.playing is True                                          # the game's first picture goes before its window comes
    r.later(3)
    assert r.win.rect == home and r.win.playing is False and r.win.top is False and r.seen()
    r.desk.play()
    assert r.later().win.rect == (40, 900, 900, 1400)                     # its own place over the game, kept


def test_only_over_the_game_never_over_what_else_you_turn_to(desk):
    r = Rig(desk(QHD)).start()
    r.desk.play()
    r.later()
    browser = Win(r.desk, "Browser", (300, 100, 2000, 1300), exe="chrome.exe")
    r.desk.front = browser
    r.later()
    assert r.win.top is False and r.desk.windows.index(r.win) < r.desk.windows.index(browser)
    r.desk.front = r.desk.game
    assert r.later().win.top is True


def test_switched_off_it_stays_behind_the_game(desk):
    r = Rig(desk(QHD), Core(edge_on_top=False)).start()
    r.desk.play()
    r.later(3)
    assert r.win.top is False and r.win.playing is True


def test_on_another_screen_than_the_game_it_stays_where_it_is(desk):
    r = Rig(desk(QHD, SIDE)).start()
    r.win.drag((-1800, 100, -800, 700))
    r.settle()
    r.desk.play()
    r.later()
    assert r.win.rect == (-1800, 100, -800, 700) and r.win.top is False and r.win.playing is True
    # Over the game by hand: there it is while the game runs, and back on its own screen after.
    r.win.drag((200, 800, 1000, 1300))
    r.settle()
    assert r.later().win.top is True
    r.desk.stop_playing()
    assert r.later(6).win.rect == (-1800, 100, -800, 700)


def test_the_game_on_another_screen_leaves_it_beside_link(desk):
    r = Rig(desk(QHD, SIDE)).start()                                      # never moved by hand
    home = r.win.rect
    r.desk.play(on=1)
    assert r.later().win.rect == home and r.win.top is False
    r.desk.stop_playing()
    assert r.later(6).win.rect == home
    # Shown for the first time while the game runs, with Link on the other screen.
    r = Rig(r.desk, Core(edge_window=False)).start()
    r.second._places.clear()
    r.desk.play(on=1)
    r.later()
    r.side.show()
    assert edgekit.overlap(r.win.rect, QHD["rect"]) and not edgekit.overlap(r.win.rect, r.own.rect)


def test_after_a_game_it_is_back_beside_where_link_was(desk):
    r = Rig(desk(QHD)).start()
    home = r.win.rect
    r.own.hide()                                                          # down by the clock
    r.desk.play()
    assert r.later().win.rect != home
    r.desk.stop_playing()
    assert r.later(6).win.rect == home


def test_its_place_on_a_screen_that_is_off_is_there_when_that_is_on_again(desk):
    r = Rig(desk(QHD, SIDE)).start()
    r.win.drag((-1800, 100, -800, 700))
    r.settle()
    r.side.quit()
    r.desk.plug(QHD)
    r = Rig(r.desk).start()
    assert inside(r.win.rect, QHD["work"])
    r.win.events.moved.fire()                                             # Windows tells about the move Link made
    r.settle()
    r.side.quit()
    r.desk.plug(QHD, SIDE)
    assert Rig(r.desk).start().win.rect == (-1800, 100, -800, 700)


def test_moved_to_another_screen_during_the_game_it_is_left_there(desk):
    r = Rig(desk(QHD, SIDE)).start()
    r.desk.play()
    r.later()
    r.win.drag((-1800, 100, -800, 700))
    r.settle()
    r.desk.stop_playing()
    assert r.later(6).win.rect == (-1800, 100, -800, 700)


def test_it_comes_with_the_game_when_link_waits_by_the_clock(desk):
    r = Rig(desk(QHD), tray=True).start()
    game = r.desk.play()
    r.later()
    assert r.seen() and r.desk.front is game and r.win.kw["focus"] is False
    r.desk.stop_playing()
    r.later(6)
    assert not r.seen() and r.core.prefs["edge_window"] is True           # it waits again: nobody hid it
    r.desk.play()
    assert r.later().seen()
    r.side.show()                                                         # asked for: it stays after the game too
    r.desk.stop_playing()
    assert r.later(6).seen()


def test_a_minimised_game_and_the_games_first_picture(desk):
    r = Rig(desk(QHD, SIDE)).start()
    g = r.desk.play(on=1, borderless=False, small=True)
    r.later()
    assert r.win.playing is False                                         # where is it? not known yet
    g.small = False
    r.later()
    assert r.win.playing is True and r.win.top is False                   # on the other screen than Cockpit


def test_minimised_while_the_game_runs_it_is_hidden(desk):
    r = Rig(desk(QHD)).start()
    r.win.minimise()
    assert r.second.is_open and r.core.prefs["edge_window"] is True       # on the desktop it is on the taskbar
    r.desk.play()
    r.later()
    assert r.seen() and not r.win.small                                   # the game started: it is needed now
    r.win.minimise()
    assert not r.second.is_open and r.core.prefs["edge_window"] is False and len(r.told) == 1
    r.side.show()
    assert r.seen()


def test_shown_during_the_game_it_is_seen_before_the_member_is_back_in_it(desk):
    r = Rig(desk(QHD)).start()
    r.desk.play()
    r.later()
    r.side.hide()
    r.desk.front = r.own
    r.side.show()
    r.later(2)
    assert r.seen() and r.desk.windows.index(r.win) > r.desk.windows.index(r.desk.game)     # not put behind Link's own window
    r.desk.front = r.desk.game
    assert r.later().win.top is True


def test_a_sign_in_form_may_be_typed_in(desk):
    r = Rig(desk(QHD)).start()
    r.desk.play()
    r.later()
    assert r.win.keyboard is False
    r.win.arrive("https://discord.com/login?redirect_to=x")
    assert r.win.keyboard is True and r.second._guarded_titles() == []
    r.win.arrive(SITE + "/edge?tab=map")
    assert r.win.keyboard is False and r.second._guarded_titles()[0] == edgewin.TITLE
    assert r.win.ran == edgewin.KEEP_CLICKED                    # a text box keeps the click that brought the window in front


# ------------------------------------------------------------------ the screens

def test_an_edge_screen_plugged_in_later_is_filled_and_unplugged_it_comes_back(desk):
    r = Rig(desk(QHD)).start().later(200)
    home = r.win.rect
    r.desk.plug(QHD, EDGE)
    r.later(2)
    assert r.win.rect == home                                              # a screen that wakes blinks first
    r.later(3)
    assert r.seen() and r.win.rect == EDGE["rect"] and r.side.status()["mode"] == "fill"
    r.desk.plug(QHD)
    r.later(5)
    assert r.seen() and r.win.rect == home and r.side.status()["mode"] == "window"


def test_a_wide_monitor_beside_the_main_one_is_left_alone(desk):
    r = Rig(desk(QHD, G9)).start()
    assert r.side.status()["mode"] == "window" and edgekit.overlap(r.win.rect, QHD["rect"])


def test_moved_away_from_the_edge_screen_by_hand_it_stays_until_that_is_plugged_in_anew(desk):
    r = Rig(desk(QHD, EDGE)).start().later(200)
    r.second.place("main", "window")
    r.settle()
    r.later(1)
    assert r.side.status()["mode"] == "window" and r.seen()
    r.win.drag((100, 100, 1100, 800))
    r.settle()
    # All the screens go to sleep together, and wake.
    r.desk.plug()
    r.later(10)
    r.desk.plug(QHD, EDGE)
    assert r.later(10).side.status()["mode"] == "window"
    r.desk.plug(QHD)                                                       # unplugged, and plugged in
    r.later(5)
    r.desk.plug(QHD, EDGE)
    assert r.later(5).side.status()["mode"] == "fill" and r.win.rect == EDGE["rect"]


def test_an_edge_screen_that_wakes_late_after_a_start_does_not_overrule_the_member(desk):
    d = desk(QHD)
    edgewin.save_choice("auto", "window")
    r = Rig(d).start().later(20)
    d.plug(QHD, EDGE)
    assert r.later(5).side.status()["mode"] == "window"


def test_hidden_it_does_not_come_up_on_an_edge_screen_either(desk):
    r = Rig(desk(QHD), Core(edge_window=False)).start().later(200)
    r.desk.plug(QHD, EDGE)
    assert r.later(10).win is None


def test_the_place_is_kept_and_a_screen_that_is_gone_is_no_place(desk):
    d = desk(QHD, SIDE)
    r = Rig(d).start()
    r.win.drag((-1800, 100, -800, 700))
    r.settle()
    r.side.quit()
    again = Rig(d).start()
    assert again.win.rect == (-1800, 100, -800, 700)
    again.side.quit()
    d.plug(QHD)
    third = Rig(d).start()
    assert inside(third.win.rect, QHD["work"])


def test_sizes_follow_windows_scale(desk):
    big = screen(0, 0, 3840, 2160, taskbar=72, main=True, mm=597)
    r = Rig(desk(big, scale=1.5), link=(1185, 459, 2655, 1629)).start()
    assert r.win.rect[3] - r.win.rect[1] == r.own.rect[3] - r.own.rect[1] and inside(r.win.rect, big["work"])
    assert abs(r.win.kw["width"] * 1.5 - (r.win.rect[2] - r.win.rect[0])) <= 1          # pywebview is told in its own units


# ------------------------------------------------------------------ Link's own window, an update, the first start

def test_link_opens_where_it_was_left(desk):
    d = desk(QHD)
    assert cockpit.link_frame(None, d.screens) == {"width": 980, "height": 780}
    assert cockpit.link_frame(None, [screen(0, 0, 1366, 768, main=True)]) == {"width": 980, "height": 712}     # never higher than the screen
    assert cockpit.link_frame(None, []) == {"width": 980, "height": 720}
    assert cockpit.link_frame((100, 50, 1080, 830), d.screens) == {"x": 100, "y": 50, "width": 980, "height": 780}
    assert cockpit.link_frame((150, 75, 1620, 1245), d.screens, 1.5) == {"x": 100, "y": 50, "width": 980, "height": 780}
    assert cockpit.link_frame((9000, 50, 9980, 830), d.screens) == {"width": 980, "height": 780}
    r = Rig(d).start()
    r.own.drag((30, 40, 1010, 820))
    r.settle()
    assert edgewin.EdgeWindow(Core()).link_place() == (30, 40, 1010, 820)


def test_after_an_update_it_is_there_again(desk, tmp_path):
    d = desk(QHD)
    r = Rig(d, tray=True).start()
    r.side.show()
    r.side.before_update()
    d.windows.clear()
    assert cockpit.Cockpit.was_up() is True and cockpit.Cockpit.was_up() is False           # said once
    r = Rig(d, tray=True).start(was_up=True)
    assert r.seen()
    r.side.hide()
    r.side.before_update()
    assert cockpit.Cockpit.was_up() is False
    (tmp_path / "cockpit_up.json").write_text(json.dumps({"at": 1}))
    assert cockpit.Cockpit.was_up() is False                                                # long ago


@pytest.mark.parametrize("stored, had_link, edge, on", [
    (None, False, False, True),                      # a new member: it comes up by itself
    (None, True, False, False),                      # linked before 0.48, no settings touched: not forced on them
    ({"tray": True}, True, False, False),
    ({"edge_window": False}, True, False, False),
    ({"edge_window": True}, True, False, True),      # it opened with Link: it still does
    ({"edge_window": False}, True, True, True),      # there is an Edge screen for it
    ({"edge_window": False}, False, False, False),
])
def test_whoever_had_link_before_keeps_what_they_had(tmp_path, monkeypatch, stored, had_link, edge, on):
    monkeypatch.setattr(prefs_mod, "data_dir", lambda: tmp_path)
    if stored is not None:
        (tmp_path / "app.json").write_text(json.dumps(stored))
    p = prefs_mod.Prefs()
    p.settle_cockpit(had_link, edge)
    assert p.get("edge_window") is on
    # Once is enough: what the member chooses after that is theirs.
    p.set("edge_window", not on)
    again = prefs_mod.Prefs()
    again.settle_cockpit(True, True)
    assert again.get("edge_window") is (not on)


# ------------------------------------------------------------------ the page in it

def test_a_window_that_is_asked_who_it_is_goes_to_links_own_sign_in(desk):
    r = Rig(desk(QHD)).start()
    r.win.arrive(SITE + "/login?next=%2Fedge")
    assert r.win.url == SITE + "/auth/cockpit?next=%2Fedge"
    r.win.arrive(SITE + "/login?next=%2Fedge&discord=1")
    assert r.win.url == SITE + "/login?next=%2Fedge&discord=1"             # the way out is left alone
    r.win.arrive(SITE + "/dashboard")
    assert r.win.url == SITE + "/edge"
    # A tab in a window of its own comes back to its own page.
    r.second.popout("mfd:power")
    pop = r.desk.win(edgewin.pop_title("mfd:power"))
    pop.arrive(SITE + "/login?next=x")
    assert pop.url == SITE + "/auth/cockpit?next=%2Fedge%3Ftab%3Dmfd%26panel%3Dpower%26solo%3D1"


def test_a_window_the_mouse_goes_through_is_set_back_when_cockpit_goes(desk):
    r = Rig(desk(QHD)).start()
    r.second.popout("map")
    r.second.set_look("map", {"pin": True, "through": True})
    r.side.hide()
    assert r.second.looks()["map"]["through"] is False and r.second.looks()["map"]["pin"] is True
    assert r.desk.win(edgewin.pop_title("map")) is not None                # the tab's own window stays


# ------------------------------------------------------------------ wired into Link (app.run_window)

class Link:
    """run_window() on the desktop of the test: Link's window, its page's calls and the menu by the clock."""

    def __init__(self, desk, monkeypatch, autostart=False, tray=True, linked=True, **prefs):
        self.desk, self.left = desk, []
        core = self.core = MagicMock()
        real = Core(linked=linked, tray=tray, start_with_windows=True, **prefs)
        core.prefs, core.token, core.linked, core.member, core.cockpit_open = real.prefs, real.token, real.linked, real.member, real.cockpit_open
        core.status.side_effect = lambda: {"version": "0"}
        monkeypatch.setattr(app, "Core", lambda: core)
        monkeypatch.setattr(app, "apply_startup", lambda on: None)
        monkeypatch.setattr(app.instance, "listen", lambda show: setattr(self, "again", show))
        monkeypatch.setattr(app.os, "_exit", self.left.append)
        monkeypatch.setattr("sevenhills_link.tray.Tray", self.tray)
        sys.modules["webview"].start = lambda started, **kw: started()
        assert app.run_window(None, autostart) == 0
        self.own = desk.win("7Hills Link")
        self.page, self.side = self.own.kw["js_api"], self.own.kw["js_api"]._cockpit
        self.tick()

    def tray(self, on_open, on_dashboard, on_quit, *a, cockpit=None, **kw):
        self.open, self.quit, self.item, self.menu = on_open, on_quit, cockpit, [x[0] for x in kw["extra"]]
        return MagicMock(available=True, can_hide=True)

    def tick(self, n=1):
        for _ in range(n):
            self.side.tick()
        return self

    @property
    def other(self):
        w = self.desk.win()
        return bool(w and w.visible)


def test_link_opens_with_cockpit_beside_it(desk, monkeypatch):
    link = Link(desk(QHD), monkeypatch)
    assert (link.own.kw["width"], link.own.kw["height"], link.own.kw["hidden"]) == (980, 780, False)
    assert link.other and link.page.status()["edge"]["open"] is True
    st = link.page.show_edge(False)
    assert not link.other and st["edge"]["card"] is True
    assert link.page.show_edge(True)["edge"]["open"] is True and link.other
    # The menu by the clock has it as an item of its own, no longer among the ticks below.
    name, toggle, up, may = link.item
    assert name == "Cockpit" and up() is True and may() and link.menu == ["Mute callouts", "Hear the whole ship"]
    toggle()
    assert up() is False and not link.other


def test_started_with_windows_nothing_comes_up_until_link_is_opened(desk, monkeypatch):
    link = Link(desk(QHD), monkeypatch, autostart=True)
    link.own.visible = False                       # pywebview shows and hides it as it is made
    assert not link.tick(5).other
    link.again()                                   # the member starts Link once more, or picks it by the clock
    assert link.own.visible and link.tick().other


def test_links_own_cross_leaves_cockpit_when_link_goes_to_the_clock(desk, monkeypatch):
    link = Link(desk(QHD), monkeypatch)
    link.own.cross()
    assert link.own.alive and not link.own.visible and link.other
    link.quit()
    assert link.desk.windows == []


@pytest.mark.parametrize("hidden", [False, True])
def test_closed_for_good_link_takes_cockpit_with_it(desk, monkeypatch, hidden):
    """With "Minimize to tray" off. A window left behind would keep Link running, and a hidden one unseen."""
    link = Link(desk(QHD), monkeypatch, tray=False)
    if hidden:
        link.page.show_edge(False)
    link.own.cross()
    assert link.desk.windows == [] and link.core.prefs["edge_window"] is (not hidden)


def test_the_core_tells_the_window_when_the_pc_is_linked_and_unlinked(desk, monkeypatch):
    link = Link(desk(QHD), monkeypatch, linked=False)
    assert not link.other
    link.core.token, link.core.linked, link.core.member = "tok", True, {"id": "me"}
    link.core.on_linked()
    assert link.tick().other
    link.core.token, link.core.linked, link.core.member = None, False, None
    link.core.on_unlinked()
    assert not link.other


def test_an_update_puts_both_windows_back_as_they_were(desk, monkeypatch):
    d = desk(QHD)
    link = Link(d, monkeypatch)
    seen = []
    monkeypatch.setattr(app.updater, "install", lambda exe, hidden: seen.append(hidden) or True)
    link.core.updates.install_hook("new.exe")
    assert seen == [False] and link.left == [0]
    assert cockpit.Cockpit.was_up() is True
    d.windows.clear()
    link = Link(d, monkeypatch, autostart=True)
    link.own.hide()                                # Link by the clock, Cockpit asked for
    link.side.show()
    link.core.updates.install_hook("new.exe")
    assert seen == [False, True] and cockpit.Cockpit.was_up() is True
