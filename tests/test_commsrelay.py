"""Comms on 7hills.space (commsrelay.py, 0.30.0): what Link reports and which presses it obeys."""

import json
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
    monkeypatch.setattr(voicenet, "NETS_GAP_S", 0.4)
    v._wake.clear()
    v.nets_changed()                                      # nothing asked lately: at once
    assert v._wake.is_set()
    v._tick()
    v._wake.clear()
    for _ in range(12):                                   # twelve people leave right after
        v.nets_changed()
    assert not v._wake.is_set()                           # not twelve questions: 7Net takes six in ten seconds
    assert v._wake.wait(3.0)                              # one, when the gap is over
    v._wake.clear()
    assert not v._wake.wait(0.6)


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
