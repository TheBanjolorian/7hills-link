"""The Edge window's bridge (edgewin.py): which page may call it, which actions it sends, and when."""

import time
from types import SimpleNamespace

from sevenhills_link import edgewin
from sevenhills_link.stream import action_result


class FakeStream:
    connected = True

    def __init__(self):
        self.sent = []
        self.frame = {"actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "uec_balance": 99}}}

    def can_trigger(self):
        return True

    def peek_with_time(self):
        return self.frame, time.time() - 0.05, []

    def trigger(self, action, hold_ms=0):
        self.sent.append((action, hold_ms))
        return {"ok": True, "status": "OK", "error": None}


class FakeCore:
    def __init__(self, actions=True, rank=True, seat=True):
        self.stream = FakeStream()
        self.prefs = SimpleNamespace(get=lambda k: {"ship_actions": actions}.get(k, False))
        self._rank, self._seat = rank, seat

    def may(self, what):
        return self._rank

    def ship_actions_ok(self):
        return self._seat


def api(url="https://www.7hills.space/edge", **kw):
    core = FakeCore(**kw)
    return edgewin.EdgeApi(core, lambda: url), core


def test_only_www_7hills_space():
    assert edgewin.from_site("https://www.7hills.space/edge")
    assert edgewin.from_site("https://www.7hills.space")
    assert not edgewin.from_site("https://www.7hills.space.evil.example/edge")
    assert not edgewin.from_site("http://www.7hills.space/edge")
    assert not edgewin.from_site("https://discord.com/oauth2/authorize")
    a, core = api("https://discord.com/login")
    assert a.edge_frame() is None and a.edge_status() is None
    assert a.edge_action("v_lights")["ok"] is False and core.stream.sent == []


def test_frame_keeps_the_balance_on_the_pc():
    a, _ = api()
    r = a.edge_frame()
    assert "uec_balance" not in r["frame"]["actor"]["state"]
    assert 0 <= r["age"] < 1


def test_only_the_edge_buttons():
    a, core = api()
    assert a.edge_action("v_self_destruct")["status"] == "REFUSED"
    assert a.edge_action("v_eject")["status"] == "REFUSED"
    assert a.edge_action("v_toggle_landing_system")["ok"] is True
    assert core.stream.sent == [("v_toggle_landing_system", 0)]
    # The nine of Edge v1 and the 22 of Edge v3 (0.34.0); never self-destruct or eject.
    assert len(edgewin.ALLOWED_ACTIONS) == 31


def test_needs_ship_actions_rank_and_seat():
    for kw, text in [({"actions": False}, "Ship actions"), ({"rank": False}, "rank"), ({"seat": False}, "seat")]:
        a, core = api(**kw)
        r = a.edge_action("v_lights")
        assert r["ok"] is False and text in r["error"] and core.stream.sent == []
        assert a.edge_status()["seat_ok"] is False


def test_demo_is_off_until_turned_on():
    # 0.35.1 (Costas, 2026-12-16): the Edge page's demo follows Settings → Edge screen → Demo.
    a, core = api()
    assert a.edge_status()["demo"] is False
    core.prefs = SimpleNamespace(get=lambda k: {"ship_actions": True, "edge_demo": True}.get(k, False))
    assert a.edge_status()["demo"] is True
    from sevenhills_link.prefs import DEFAULTS
    assert DEFAULTS["edge_demo"] is False


def test_double_tap_is_one_press():
    a, core = api()
    a.edge_action("v_lights")
    a.edge_action("v_lights")
    assert len(core.stream.sent) == 1


def test_pick_screen():
    S = lambda w, h, x=0, y=1440: SimpleNamespace(width=w, height=h, x=x, y=y)
    main, edge = S(2560, 1440, 0, 0), S(2560, 720)
    assert edgewin.pick_screen([main, edge]) is edge
    assert edgewin.pick_screen([main, S(1920, 1080)]) is None
    assert edgewin.pick_screen([main, S(3440, 1440)]) is None


def test_the_main_screen_is_never_taken_by_itself():
    """0.46.0: a 32:9 monitor the game is on is as wide as an Edge screen."""
    S = lambda w, h, x=0, y=0: SimpleNamespace(width=w, height=h, x=x, y=y)
    wide, side, edge = S(5120, 1440), S(1920, 1080, 5120), S(2560, 720, 0, 1440)
    assert edgewin.pick_screen([wide]) is None
    assert edgewin.pick_screen([wide, side]) is None
    assert edgewin.pick_screen([wide, edge]) is edge                       # an Edge screen beside it still is
    assert edgewin.pick_chosen([wide, side], edgewin.screen_id(wide)) is wide    # picked by hand: used
    # A tab in a window of its own opens where the game is, on whatever shape of screen.
    assert edgewin.main_screen([side, wide]) is wide
    assert edgewin.main_screen([edge, side]) is side
    assert edgewin.main_screen([]) is None


def test_game_answers():
    assert action_result({"status": "TRIGGER_GAME_ACTION_STATUS_OK"})["ok"] is True
    assert action_result({"status": "TRIGGER_GAME_ACTION_STATUS_MAP_INACTIVE"})["status"] == "MAP_INACTIVE"
    assert action_result({"status": "FILTERED"})["ok"] is False
    assert action_result({})["status"] == "UNKNOWN"


def test_voice_nets_and_touch_talk_buttons_only_for_the_site():
    calls = []
    voice = SimpleNamespace(page_payload=lambda: {"on": True, "deaf": False, "nets": [{"id": "org"}]},
                            ptt=lambda net, down: calls.append((net, down)),
                            page_ptt=lambda net, down: calls.append(("page", net, down)),
                            page_people=lambda: [{"id": "p1", "name": "Vexa"}])
    a, core = api()
    core.voice = voice
    assert a.edge_voice()["nets"] == [{"id": "org"}]
    assert a.edge_ptt("org", True) == {"ok": True} and calls == [("org", True)]
    # The talk panel (0.54.0): a press of its own, and the players.
    assert a.edge_talk("to:p1", 1) == {"ok": True} and calls[-1] == ("page", "to:p1", True)
    assert a.edge_people() == {"people": [{"id": "p1", "name": "Vexa"}]}
    calls.clear()
    evil, core2 = api("https://evil.example/edge")
    core2.voice = voice
    assert evil.edge_voice() is None and evil.edge_people() is None
    assert evil.edge_ptt("org", True)["ok"] is False and evil.edge_talk("to:p1", True)["ok"] is False and calls == []
    core.voice = None
    assert a.edge_talk("org", True)["ok"] is False and a.edge_people() == {"people": None}


def test_edge_mutes_comms_and_steps_the_level_only_for_the_site():
    calls = []
    voice = SimpleNamespace(deaf=False, p={"voices": 0.85})
    voice.toggle_mute = lambda src: (calls.append(("toggle", src)), setattr(voice, "deaf", not voice.deaf))
    voice.step_voices = lambda step, src: calls.append(("step", step, src))
    a, core = api()
    core.voice = voice
    assert a.edge_comms("toggle") == {"ok": True, "deaf": True, "voices": 0.85}
    assert a.edge_comms("up")["ok"] and a.edge_comms("down")["ok"]
    assert a.edge_comms("loud")["ok"] is False
    assert calls == [("toggle", "Cockpit"), ("step", 1, "Cockpit"), ("step", -1, "Cockpit")]
    evil, core2 = api("https://evil.example/edge")
    core2.voice = voice
    assert evil.edge_comms("toggle")["ok"] is False and len(calls) == 3


def test_window_stays_on_edge():
    s = edgewin.SITE
    assert edgewin.where_to(s + "/edge") is None
    assert edgewin.where_to(s + "/edge?tab=map") is None
    assert edgewin.where_to(s + "/login?next=/edge") == "sign_in"       # 0.48.0: with this PC's own key
    assert edgewin.where_to(s + "/login") == "sign_in"
    assert edgewin.where_to(s + "/login?next=%2Fedge&discord=1") is None    # the way out, when Link's own way fails
    assert edgewin.where_to(s + "/auth/cockpit?next=%2Fedge") is None
    assert edgewin.where_to(s + "/auth/callback?code=x") is None
    assert edgewin.where_to("https://discord.com/oauth2/authorize") is None
    assert edgewin.where_to(s + "/dashboard") == "back"
    assert edgewin.where_to(s + "/") == "back"
    assert edgewin.where_to(s) == "back"
    assert edgewin.where_to(s + "/live") == "browser"
    assert edgewin.where_to(s + "/friends?with=x") == "browser"
    assert edgewin.where_to(s + "/edgeways") == "browser"


def test_edge_window_does_not_take_focus_from_the_game():
    assert edgewin.no_activate_style(0x00000100) == 0x08000100
    assert edgewin.no_activate_style(0x08000000) == 0x08000000
    assert edgewin.keep_game_in_front() is False   # not Windows here


def test_edge_dropout_needs_a_core_that_has_it():
    """0.40.0: the Snare tab arms through edge_dropout; an older core answers plainly."""
    a = edgewin.EdgeApi.__new__(edgewin.EdgeApi) if hasattr(edgewin, "EdgeApi") else None
    if a is None:
        return
    a._core = type("C", (), {})()
    a._ok_page = lambda: True
    assert a.edge_dropout("arm", "Hurston", 1e8) == {"ok": False, "error": "Not in this version"}
    a._ok_page = lambda: False
    assert a.edge_dropout("arm", "Hurston", 1e8)["ok"] is False


# ------------------------------------------------------------------ 0.45.0: any screen, any shape

MAIN_SCREEN = {"rect": (0, 0, 2560, 1440), "work": (0, 0, 2560, 1392)}
EDGE_SCREEN = {"rect": (0, 1440, 2560, 2160), "work": (0, 1440, 2560, 2160)}


def test_shapes_fit_the_screen_they_are_put_on():
    kit = edgewin.edgekit
    for screen in (MAIN_SCREEN, EDGE_SCREEN, {"work": (-1080, 0, 0, 1920)}, {"work": (0, 0, 1366, 728)}):
        a, b, c, d = screen["work"]
        for shape in kit.SHAPES:
            left, top, right, bottom = kit.shape_rect(screen["work"], shape)
            assert a <= left < right <= c and b <= top < bottom <= d, (screen, shape)
    left, top, right, bottom = kit.shape_rect(MAIN_SCREEN["work"], "upright")
    assert abs((right - left) / (bottom - top) - 9 / 16) < 0.01
    left, top, right, bottom = kit.shape_rect(MAIN_SCREEN["work"], "wide")
    assert abs((right - left) / (bottom - top) - 32 / 9) < 0.02


def test_a_kept_place_must_be_a_place_and_still_on_a_screen():
    kit = edgewin.edgekit
    assert kit.good_rect([10, 20, 900, 700]) == (10, 20, 900, 700)
    for bad in (None, "x", [1, 2, 3], [0, 0, 10, 10], [0, 0, 900.5, 700], [True, 0, 900, 700], [0, 0, 900, 99999]):
        assert kit.good_rect(bad) is None, bad
    works = [MAIN_SCREEN["work"], EDGE_SCREEN["work"]]
    assert kit.still_seen((100, 100, 900, 700), works)
    assert kit.still_seen((2400, 1500, 3400, 2000), works)            # a corner is enough to take hold of
    assert not kit.still_seen((2560, 0, 3400, 700), works)            # the screen to the right is gone
    assert not kit.still_seen((100, -900, 900, -300), works)
    assert not kit.still_seen((100, 100, 900, 700), [])


def test_the_screen_a_window_is_on():
    kit = edgewin.edgekit
    both = [MAIN_SCREEN, EDGE_SCREEN]
    assert kit.monitor_of((0, 1300, 1000, 1900), both) is EDGE_SCREEN
    assert kit.monitor_of((0, 900, 1000, 1500), both) is MAIN_SCREEN
    assert kit.monitor_of((5000, 1900, 5600, 2100), both) is EDGE_SCREEN   # on neither: the nearest
    assert kit.monitor_of(None, both) is None


class Desk:
    """A desktop with one Edge window on it: what edgekit answers on Windows."""

    def __init__(self, monkeypatch, tmp_path, rect=(100, 100, 1100, 700)):
        self.rect, self.moves = rect, []
        kit = edgewin.edgekit
        monkeypatch.setattr("sevenhills_link.paths.data_dir", lambda: tmp_path)
        monkeypatch.setattr(kit, "find_window", lambda title: 7)
        monkeypatch.setattr(kit, "window_rect", lambda hwnd: self.rect if hwnd else None)
        monkeypatch.setattr(kit, "client_width", lambda hwnd: self.rect[2] - self.rect[0] - 16)
        monkeypatch.setattr(kit, "monitors", lambda: [MAIN_SCREEN, EDGE_SCREEN])
        monkeypatch.setattr(kit, "move_window", self.move)

    def move(self, hwnd, rect):
        self.rect = tuple(rect)
        self.moves.append(self.rect)
        return True


def edge_window(monkeypatch, tmp_path, mode="window", **k):
    desk = Desk(monkeypatch, tmp_path, **k)
    w = edgewin.EdgeWindow(FakeCore())
    w._mode = mode
    return w, desk


def test_dragging_to_another_screen_is_kept(monkeypatch, tmp_path):
    w, desk = edge_window(monkeypatch, tmp_path)
    assert w.grab("main") == {"ok": True, "width": 984}
    assert w.pull("main", "drag", 50, 10) and w.pull("main", "drag", 200, 1500)
    assert desk.rect == (300, 1600, 1300, 2200)       # from where it was taken hold of, not step on step
    w._keep_place("main")                              # Windows' own "moved" while the finger rests: still held
    assert w.pull("main", "drag", 210, 1500)
    w.drop("main")
    assert not w.pull("main", "drag", 0, 0)
    again = edgewin.EdgeWindow(FakeCore())
    again._mode = "window"
    desk.rect = (0, 0, 800, 600)
    again._put_back("main")
    assert desk.rect == (310, 1600, 1310, 2200)


def test_a_place_on_a_screen_that_is_gone_is_left_alone(monkeypatch, tmp_path):
    w, desk = edge_window(monkeypatch, tmp_path, rect=(0, 1500, 1000, 2000))
    w.drop("main")
    monkeypatch.setattr(edgewin.edgekit, "monitors", lambda: [MAIN_SCREEN])
    w._put_back("main")
    assert desk.moves == []


def test_resizing_has_a_smallest_size(monkeypatch, tmp_path):
    w, desk = edge_window(monkeypatch, tmp_path)
    w.grab("mfd:power")
    assert w.pull("mfd:power", "stretch", -5000, -5000)
    left, top, right, bottom = desk.rect
    assert (left, top) == (100, 100) and (right - left, bottom - top) == (edgewin.edgekit.MIN_W, edgewin.edgekit.MIN_H)


def test_a_window_that_fills_the_screen_is_not_dragged(monkeypatch, tmp_path):
    w, desk = edge_window(monkeypatch, tmp_path, mode="fill")
    assert w.grab("main") == {"ok": False} and not w.pull("main", "drag", 5, 5)
    w.drop("main")
    assert w._places == {} and desk.moves == []


def test_shape_float_and_fill(monkeypatch, tmp_path):
    opened = []
    w, desk = edge_window(monkeypatch, tmp_path)
    monkeypatch.setattr(edgewin.threading, "Timer", lambda s, f, args=(): SimpleNamespace(start=lambda: opened.append(f)))
    assert w.place("main", "upright") == {"ok": True} and opened == []
    assert desk.rect[3] - desk.rect[1] > desk.rect[2] - desk.rect[0]
    assert w.place("main", "window") == {"ok": True} and opened == []
    assert w.place("main", "fill")["reopens"] and opened == [w.reopen]
    assert edgewin.load_choice()["mode"] == "fill"
    # From a filled screen a shape is where it opens next.
    w._mode = "fill"
    desk.rect = EDGE_SCREEN["rect"]
    assert w.place("main", "standard")["reopens"] and edgewin.load_choice()["mode"] == "window"
    assert edgewin.edgekit.monitor_of(w._places["main"], [MAIN_SCREEN, EDGE_SCREEN]) is EDGE_SCREEN
    # A panel in a window of its own only grows to the screen it is on: it never opens anew.
    n = len(opened)
    desk.rect = (100, 100, 600, 500)
    assert w.place("mfd:power", "fill") == {"ok": True} and desk.rect == MAIN_SCREEN["work"] and len(opened) == n


def test_window_handles_only_for_the_site():
    owner = SimpleNamespace(grab=lambda k: {"ok": True, "width": 900}, pull=lambda *a: True, drop=lambda k: None,
                            place=lambda k, w: {"ok": True, "k": k, "w": w})
    a, _ = api()
    a._owner = owner
    assert a.edge_grab()["width"] == 900 and a.edge_drag(1.4, "2")["ok"] and a.edge_stretch(0, 0)["ok"] and a.edge_drop()["ok"]
    assert a.edge_place("wide") == {"ok": True, "k": "main", "w": "wide"}
    assert a.edge_place("moon")["ok"] is False and a.edge_drag("x", 1)["ok"] is False and a.edge_drag(float("inf"), 1)["ok"] is False
    evil, _ = api("https://evil.example/edge")
    evil._owner = owner
    assert not any(r["ok"] for r in (evil.edge_grab(), evil.edge_drag(1, 1), evil.edge_stretch(1, 1), evil.edge_drop(), evil.edge_place("fill")))
