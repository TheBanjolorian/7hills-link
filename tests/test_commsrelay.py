"""Comms on 7hills.space (commsrelay.py, 0.30.0): what Link reports and which presses it obeys."""

import json
import threading
import time

from sevenhills_link import api, commsrelay, voicenet

from test_voicenet import make


def test_presses_from_the_site_mute_and_step_and_nothing_else(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    monkeypatch.setattr(v, "fetch_mute_sounds", lambda: None)
    r = commsrelay.CommsRelay(token=lambda: "7hl_test", voice=v)
    assert r.apply({"id": "a1", "action": "toggle", "from": "mobile"}) and v.deaf
    assert v.comms_log[0] == {**v.comms_log[0], "text": "Muted", "from": "phone"}
    assert not r.apply({"id": "a1", "action": "toggle", "from": "mobile"}) and v.deaf      # the same press once only
    assert r.apply({"id": "a2", "action": "unmute", "from": "live"}) and not v.deaf
    assert v.comms_log[0]["from"] == "7hills.space/live"
    assert r.apply({"id": "a3", "action": "up"}) and v.p["voices"] == 0.9
    assert r.apply({"id": "a4", "action": "set", "level": 7}) and v.p["voices"] == 1.5           # kept within 0 to 150
    assert not r.apply({"id": "a5", "action": "unlink"})                                         # nothing else is obeyed
    assert not r.apply({"id": "a6", "action": "set", "level": "loud"})


def test_7net_says_that_the_party_changed(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    r = commsrelay.CommsRelay(token=lambda: "7hl_test", voice=v)
    v._wake.clear()
    assert r.apply({"id": "n1", "action": "nets", "from": "party"}) and v._wake.is_set()       # the nets are asked for now
    assert not v.deaf and v.comms_log == [] and v.p["voices"] == 0.85 and sent == []             # and nothing else happens


def test_a_word_from_7net_makes_one_look_now_and_a_bunch_of_them_one_more(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._wake.clear()
    v.nets_changed()                                      # nothing asked lately: at once
    assert v._wake.is_set()
    before = time.time()
    v._tick()
    assert v._nets_at >= before                           # every look is counted from when it was asked
    # A clock and a timer of the test's own from here: a look takes as long as the network does.
    timers = []

    class Timer:
        def __init__(self, wait, then):
            self.wait, self.then = wait, then

        def start(self):
            timers.append(self)

        def is_alive(self):
            return True
    monkeypatch.setattr(threading, "Timer", Timer)
    v._wake.clear()
    v._nets_at = time.time() + 60                         # asked just now, and a clock set back never makes it wait longer
    for _ in range(12):                                   # twelve people leave right after
        v.nets_changed()
    assert not v._wake.is_set() and [t.wait for t in timers] == [voicenet.NETS_GAP_S]      # not twelve questions: 7Net takes six in ten seconds
    timers[0].then()
    assert v._wake.is_set()                               # one, when the gap is over


def test_payload_for_the_comms_card(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    monkeypatch.setattr(v, "fetch_mute_sounds", lambda: None)
    v._tick()
    v._sock = object()                 # the engine is "connected"
    v.engine = {"nets": {"org": {"state": "connected", "people": 12, "talking": ["Kestrel"], "me": False}}}
    v.p["bind"][voicenet.COMMS_MUTE] = {"kind": "key", "vk": 123, "label": "F12"}
    v.set_mute(True, "F12")
    p = v.comms_payload()
    assert p["on"] and p["muted"] and p["keys"]["mute"] == "F12" and p["keys"]["up"] is None
    org = next(n for n in p["nets"] if n["id"] == "org")
    assert org["people"] == 12 and org["talking"] == ["Kestrel"]
    assert p["log"][0]["text"] == "Muted" and p["log"][0]["from"] == "F12"
    json.dumps(p)                      # goes to 7Net as JSON


def test_report_loop_tells_7net_when_it_changes(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    monkeypatch.setattr(v, "fetch_mute_sounds", lambda: None)
    v._sock = object()
    posted = []
    monkeypatch.setattr(api, "post_voice_comms", lambda token, body: posted.append(body) or {})
    monkeypatch.setattr(api, "wait_voice_comms", lambda token, s: (time.sleep(0.05), {"commands": []})[1])
    r = commsrelay.CommsRelay(token=lambda: "7hl_test", voice=v)
    v.on_comms = r.nudge
    r.start()
    try:
        end = time.time() + 3
        while time.time() < end and not posted:
            time.sleep(0.05)
        assert posted and posted[-1]["muted"] is False
        n = len(posted)
        time.sleep(0.6)
        v.set_mute(True, "F12")
        end = time.time() + 3
        while time.time() < end and not any(b.get("muted") for b in posted[n:]):
            time.sleep(0.05)
        assert any(b.get("muted") for b in posted[n:])
    finally:
        r.stop()


# ---------------------------------------------------------------- Live › Chat (0.55.0)

def relay(v):
    return commsrelay.CommsRelay(token=lambda: "7hl_test", voice=v)


def test_a_talk_button_on_live_is_held_said_again_and_let_go(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    r = relay(v)
    sent.clear()
    word = {"action": "talk", "net": "org", "press": "a", "from": "live"}
    assert r.apply({**word, "id": "1", "down": True}) and r.apply({**word, "id": "2", "down": True})
    ptt = [m for m in sent if m.get("op") == "ptt"]
    assert ptt and all(m["net"] == "org" and m["down"] for m in ptt)
    assert r.apply({**word, "id": "3", "down": False}) and [m for m in sent if m.get("op") == "ptt"][-1]["down"] is False
    # The browser is gone: nobody says it again, and the microphone closes by itself.
    r.apply({**word, "id": "4", "press": "b", "down": True})
    v._expire_deck(time.time() + voicenet.DECK_HOLD_S + 0.1)
    assert [m for m in sent if m.get("op") == "ptt"][-1]["down"] is False


def test_talk_from_live_can_be_switched_off_and_letting_go_still_works(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    r = relay(v)
    assert v.p["page_talk"] is True and v.comms_payload()["talk"] is True
    v.set_option("page_talk", False)
    sent.clear()
    assert v.comms_payload()["talk"] is False
    assert not r.apply({"id": "1", "action": "talk", "net": "org", "press": "a", "down": True, "from": "live"})
    assert not [m for m in sent if m.get("op") == "ptt"]
    assert r.apply({"id": "2", "action": "talk", "net": "org", "press": "a", "down": False, "from": "live"})
    r.panel = True
    assert "panel" not in r._body() and r._players() is None
    assert not r.apply({"id": "3", "action": "talk", "net": "org", "press": "a", "down": "yes"})
    assert not r.apply({"id": "4", "action": "talk", "press": "a", "down": True})


def test_one_channel_is_muted_from_live(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    r = relay(v)
    assert r.apply({"id": "1", "action": "net_mute", "net": "org", "on": True, "from": "live"}) and v.p["silenced"] == {"org": True}
    assert v.comms_log[0]["from"] == "7hills.space/live"
    assert r.apply({"id": "2", "action": "net_mute", "net": "org", "on": False}) and not v.p["silenced"]
    assert not r.apply({"id": "3", "action": "net_mute", "net": "nowhere", "on": True})
    assert not r.apply({"id": "4", "action": "net_mute", "net": "org"})


def test_the_panel_and_the_players_go_only_while_the_panel_is_open(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    r = relay(v)
    v.people = {"me": "me", "people": [
        {"id": "p1", "name": "Kestrel", "friend": True, "online": True, "lamp": "voice"},
        {"id": "p2", "name": "Away", "friend": True, "online": False, "lamp": "offline"}]}
    assert "panel" not in r._body() and r._players() is None
    r.apply({"id": "1", "action": "nets", "from": "party"})
    assert not r.panel
    r.apply({"id": "2", "action": "nets", "from": "live"})                  # the page was opened: at once
    assert r.panel and r._force
    panel = r._body()["panel"]
    assert any(n["id"] == "org" for n in panel["nets"]) and "names" not in panel and "contacts" not in panel
    assert [p["id"] for p in r._players()] == ["p1"]
    r._people = json.dumps(r._players(), sort_keys=True)
    assert r._players() is None                                              # told once, until somebody comes or goes
    json.dumps(r._body())


def test_hold_talk_beside_a_name_in_links_own_window(tmp_path, monkeypatch):
    from test_voicenet import PEOPLE, make_direct
    v, sent, _ = make_direct(tmp_path, monkeypatch)
    v._tick()
    pid = next(p["id"] for p in PEOPLE["people"] if p.get("reachable", True))
    r = v.talk_to(pid, True)
    assert r["me"] is False and "direct:" + pid in [n for n in v._ptt_rooms("to:" + pid)] or pid in v.adhoc
    v.engine = {"nets": {"direct:" + pid: {"state": "connected", "me": True}}}
    assert v.talk_to(pid, True) == {"state": "connected", "me": True, "muted": False, "error": None}
    sent.clear()
    v.talk_to(pid, False)
    assert all(not m["down"] for m in sent if m.get("op") == "ptt")
    assert not v._deck                                            # nothing is held any more


def test_the_people_list_is_read_more_often_while_it_is_looked_at(tmp_path, monkeypatch):
    v, _, _ = make(tmp_path, monkeypatch)
    assert v._people_every() == voicenet.PEOPLE_S
    v.people_seen()
    assert v._people_every() == voicenet.PEOPLE_SEEN_S
    v._people_seen = 0
    v.page_people()                                               # Cockpit's panel
    assert v._people_every() == voicenet.PEOPLE_SEEN_S
