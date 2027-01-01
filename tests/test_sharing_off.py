"""Sharing Off sends no telemetry (0.57.0), nor does anything while sharing is stopped for everyone or
the member's choice is not known. What is checked is every call the upload loop makes."""

import json
import threading
import time

import pytest

from sevenhills_link import sharing


class Stream:
    """A game that sends: a new pulse at every look, and an event waiting."""
    connected = True

    def __init__(self):
        self.n, self.events = 0, ["GAME_EVENT_TYPE_ACTOR_DEAD"]

    def _frame(self):
        self.n += 1
        return {"actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "Pilot"}, "vitals": {"heart_rate": self.n}},
                "vehicle": {"state": {"name": "Gladius", "class_name": "AEGS_Gladius"}}}

    def pending(self, since): return True, bool(self.events)
    def peek(self): return self._frame()
    def peek_with_time(self): return self._frame(), time.time(), []
    def frame_age(self): return 0.0
    def hear(self): return self._frame(), []
    def tracked_title(self): return "A contract only the telemetry knows is tracked"
    def tracked_giver(self): return "Someone"
    def can_trigger(self): return False
    def stop(self): pass

    def take(self):
        ev, self.events = self.events, []
        return self._frame(), time.time(), ev


@pytest.fixture
def linked(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from sevenhills_link import core as core_mod

    def offline(*a, **k):
        raise core_mod.api.ApiError(0, "offline in tests")
    sent = []
    monkeypatch.setattr(core_mod.api, "_call", offline)
    monkeypatch.setattr(core_mod.api, "ingest", lambda token, frame, events, **kw: sent.append({"frame": frame, "events": events, **kw}))
    c = core_mod.Core()
    for name in ("scan", "ensure_stream"):
        monkeypatch.setattr(c, name, lambda: None)
    monkeypatch.setattr(c, "refresh_settings", lambda force=False: None)
    c.token, c.stream = "7hl_test", Stream()
    c.tracker.system, c.tracker.ship = "stanton", "AEGS_Gladius"
    yield c, sent, core_mod
    c.stop()


def run(c, seconds=0.9, meanwhile=None):
    t = threading.Thread(target=c.run, daemon=True)
    t.start()
    time.sleep(seconds)
    if meanwhile:
        meanwhile()
    c.stop()
    t.join(2)
    assert not t.is_alive()


def clean(body):
    loc = body.get("location") or {}
    return body["frame"] is None and body["events"] == [] and not any(loc.get(k) for k in ("state", "ship", "ship_src"))


@pytest.mark.parametrize("mode, paused, why", [("off", False, "private"), ("full", True, "paused"), ("off", True, "private"), (None, False, "starting")])
def test_no_telemetry_goes(linked, mode, paused, why):
    c, sent, _ = linked
    c.sharing.mode, c.sharing.paused = mode, paused
    run(c)
    assert sent and all(clean(b) for b in sent)
    assert "Gladius" not in json.dumps(sent) and "heart_rate" not in json.dumps(sent)
    assert sent[0]["why"] == why and sent[0]["location"]["place_id"] == "stanton"
    assert c.place_only is False and c.tele_why is None            # no fault in the window or on the Stream Deck
    assert c._peek_frame()                                         # Cockpit still has it, from this PC


@pytest.mark.parametrize("mode", ["online", "full"])
def test_telemetry_goes_when_it_may(linked, mode):
    c, sent, _ = linked
    c.sharing.mode = mode
    run(c)
    assert any(b["frame"] and b["frame"]["vehicle"]["state"]["name"] == "Gladius" for b in sent)
    assert any(b["events"] for b in sent) and not any("why" in b for b in sent)


def test_what_happened_on_off_is_not_sent_later(linked):
    c, sent, _ = linked
    c.sharing.mode = "off"
    def online():
        c.sharing.mode = "online"
        time.sleep(0.8)
    run(c, meanwhile=online)
    assert any(b["frame"] for b in sent) and not any(b["events"] for b in sent)


def test_the_choice_is_kept_until_the_pc_is_unlinked(tmp_path):
    a = sharing.Choice(tmp_path / "share.json")
    assert a.held() == "starting" and a.stopped() is None
    a.told({"share_mode": "off"})
    assert sharing.Choice(a.path).held() == "private"              # before 7Net has answered
    a.told({"share_mode": "full"}, True)
    assert sharing.Choice(a.path).held() == "paused"
    a.told(None)                                                   # an answer without a choice changes nothing
    assert a.held() == "paused"
    a.told({"share_mode": "full"}, False)
    assert a.held() is None
    a.forget()
    assert not a.path.exists() and sharing.Choice(a.path).held() == "starting"
    a.path.write_text("[]", encoding="utf-8")                      # a broken file
    assert sharing.Choice(a.path).held() == "starting"


def test_on_again_gives_what_the_member_had_before_off(tmp_path):
    a = sharing.Choice(tmp_path / "share.json")
    assert a.on_mode == "online"                                   # never chosen: the least
    for before in ("full", "online"):
        a.told({"share_mode": before})
        a.told({"share_mode": "off"})
        assert a.on_mode == before and sharing.Choice(a.path).on_mode == before     # also after a restart
    a.told({"share_mode": "full"})
    assert sharing.shown(a, True, may_full=False)["on_mode"] == "online"            # not for their rank any more
    a.forget()
    assert a.on_mode == "online"
    a.path.write_text('{"mode": "off", "paused": false}', encoding="utf-8")         # kept by 0.61.1 or older
    assert sharing.Choice(a.path).on_mode == "online"


def test_the_row_on_home_says_what_is_so(tmp_path):
    a = sharing.Choice(tmp_path / "share.json")
    state = lambda linked=True: sharing.shown(a, linked)["state"]
    assert state() == "waiting" and state(False) == "unlinked"
    for mode, paused, word in (("full", False, "on"), ("online", False, "on"), ("off", False, "off"), ("full", True, "paused"), ("off", True, "paused")):
        a.told({"share_mode": mode}, paused)
        assert state() == word
        assert (state() == "on") == (a.held() is None)             # On only when it may be sent
    a.told({"share_mode": "full"}, False)
    a.turning_off = True
    assert state() == "off"


def test_an_older_7net_without_a_mode():
    assert [sharing.mode_in(s) for s in (None, {}, {"share_org": True}, {"share_org": False}, {"share_mode": "x"})] == [None, None, "full", "online", None]


def test_off_counts_from_the_press(linked, monkeypatch):
    c, _, core_mod = linked
    c.stream, c.sharing.mode = None, "full"
    seen = []
    def patch(token, body):
        seen.append(c.sharing.held())
        return {"member": None, "settings": {"share_mode": "off"}}
    monkeypatch.setattr(core_mod.api, "patch_settings", patch)
    c.set_share({"share_mode": "off"})
    assert seen == ["private"] and c.sharing.held() == "private" and c.prefs.get("off_told") is True


def test_a_choice_that_was_not_saved_says_so(linked, monkeypatch):
    c, _, core_mod = linked
    c.stream, c.sharing.mode = None, "full"
    def down(token, body):
        raise core_mod.api.ApiError(0, "No answer")
    monkeypatch.setattr(core_mod.api, "patch_settings", down)
    s = c.set_share({"share_mode": "off"})
    assert s["share_error"] == "Not saved: No answer" and c.sharing.held() is None


def test_the_black_box_stops_and_throws_away_what_waited(linked, monkeypatch):
    c, _, core_mod = linked
    c.sharing.mode = "online"
    c._blackbox_by_share()
    assert c.blackbox.enabled and c.blackbox._ready()
    q = c.blackbox.queue_dir
    q.mkdir(parents=True, exist_ok=True)
    (q / "1.json").write_text("{}", encoding="utf-8")
    c.sharing.told({"share_mode": "off"})
    c._blackbox_by_share()
    assert not c.blackbox.enabled and not c.blackbox._ready() and not list(q.glob("*.json"))
    assert c.prefs.get("blackbox") is True                         # the member's own switch is kept
    c.set_blackbox(True)
    assert not c.blackbox.enabled
    c.sharing.told({"share_mode": "online"})
    c._blackbox_by_share()
    assert c.blackbox.enabled


def test_no_gun_is_asked_for_by_name_on_off(linked):
    c, _, _ = linked
    c.sharing.mode = "off"
    assert c.callouts._may_ask() is False
    c.sharing.mode = "online"
    assert c.callouts._may_ask() is True
