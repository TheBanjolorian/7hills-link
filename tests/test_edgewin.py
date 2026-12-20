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
    S = lambda w, h: SimpleNamespace(width=w, height=h, x=0, y=0)
    main, edge = S(2560, 1440), S(2560, 720)
    assert edgewin.pick_screen([main, edge]) is edge
    assert edgewin.pick_screen([main, S(1920, 1080)]) is None
    assert edgewin.pick_screen([main, S(3440, 1440)]) is None


def test_game_answers():
    assert action_result({"status": "TRIGGER_GAME_ACTION_STATUS_OK"})["ok"] is True
    assert action_result({"status": "TRIGGER_GAME_ACTION_STATUS_MAP_INACTIVE"})["status"] == "MAP_INACTIVE"
    assert action_result({"status": "FILTERED"})["ok"] is False
    assert action_result({})["status"] == "UNKNOWN"


def test_voice_nets_and_touch_talk_buttons_only_for_the_site():
    calls = []
    voice = SimpleNamespace(deck_payload=lambda: {"on": True, "deaf": False, "nets": [{"id": "org"}]},
                            ptt=lambda net, down: calls.append((net, down)))
    a, core = api()
    core.voice = voice
    assert a.edge_voice()["nets"] == [{"id": "org"}]
    assert a.edge_ptt("org", True) == {"ok": True} and calls == [("org", True)]
    evil, core2 = api("https://evil.example/edge")
    core2.voice = voice
    assert evil.edge_voice() is None
    assert evil.edge_ptt("org", True)["ok"] is False and calls == [("org", True)]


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
    assert calls == [("toggle", "Edge"), ("step", 1, "Edge"), ("step", -1, "Edge")]
    evil, core2 = api("https://evil.example/edge")
    core2.voice = voice
    assert evil.edge_comms("toggle")["ok"] is False and len(calls) == 3


def test_window_stays_on_edge():
    s = edgewin.SITE
    assert edgewin.where_to(s + "/edge") is None
    assert edgewin.where_to(s + "/edge?tab=map") is None
    assert edgewin.where_to(s + "/login?next=/edge") is None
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
