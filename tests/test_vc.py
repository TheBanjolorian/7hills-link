"""The VC channel of Talk among the radio's channels (0.64.0, voicenet.VC): Link is never in it. 7Net says which one the
member is in; the talk key is told to whoever has the voice there."""
import copy
import json
import time
from types import SimpleNamespace

from sevenhills_link import api, commsrelay, edgewin, voicenet

from test_voicenet import NETS, make

ROOM = {"room": "room:own:1", "label": "Alfa's channel", "say": "0123456789abcdef", "can_talk": True, "ptt": False}
KEY, NEXT, MODE = ({"kind": "key", "vk": n, "label": "F" + str(n - 111)} for n in (120, 121, 122))


def vc(tmp_path, monkeypatch, room=ROOM):
    nets = {**copy.deepcopy(NETS), "vc": dict(room) if room else None}
    v, sent, tokens = make(tmp_path, monkeypatch, nets)
    asked, words = [], []

    def audio(token, ref):
        asked.append(ref)
        return b"RIFF"
    monkeypatch.setattr(api, "get_voice_name_audio", audio)
    v._sock = object()
    v.on_vc = words.append
    v.p["bind"].update({voicenet.ACTIVE_TALK: KEY, voicenet.ACTIVE_NEXT: NEXT, voicenet.COMMS_MODE: MODE})
    return v, sent, tokens, nets, asked, words


def wait(check, seconds=2.0):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def last(sent, op):
    return sent.ops(op)[-1]


def test_it_is_the_first_stop_and_link_never_joins_it(tmp_path, monkeypatch):
    v, sent, tokens, *_ = vc(tmp_path, monkeypatch)
    v._tick()
    assert [n["id"] for n in v._cycle()][0] == voicenet.VC and voicenet.VC not in tokens
    assert all(m["net"] != voicenet.VC for m in sent.ops("join"))
    assert v.active_net()["type"] == "party"                     # nobody's radio key moves by going into a room
    assert v.step_active(-1)["id"] == voicenet.VC and v.p["active"] == voicenet.VC
    b = last(sent, "bindings")
    assert b["holds"][voicenet.VC] == KEY and voicenet.VC not in b["map"] and KEY not in b["map"].values()
    assert all(m["net"] != voicenet.VC for m in sent.ops("volume"))
    v.step_active(1)
    b = last(sent, "bindings")
    assert voicenet.VC not in b["holds"] and [KEY] == b["map"][v.active_net()["id"]]
    json.dumps([v.status(), v.comms_payload(), v.page_payload(), v.deck_payload()])


def test_its_name_is_asked_for_by_what_7net_gave_and_said(tmp_path, monkeypatch):
    v, sent, _, nets, asked, _ = vc(tmp_path, monkeypatch)
    v._on_active = v.say_name
    v._tick()
    assert wait(lambda: "vc:0123456789abcdef" in asked and v._name_file(v._vc_net()).exists())
    v.step_active(-1)
    assert last(sent, "play")["name"] and "vc-" in last(sent, "play")["path"]
    # Into another channel: the rotation is there already, and the new name is said when it has come.
    n = len(sent.ops("play"))
    nets["vc"] = {**ROOM, "room": "org:lounge", "label": "Lounge", "say": "fedcba9876543210"}
    v._tick()
    assert v.active_net()["label"] == "Lounge"
    assert wait(lambda: len(sent.ops("play")) == n + 1) and "vc:fedcba9876543210" in asked
    v._tick()
    assert len(sent.ops("play")) == n + 1                        # once


def test_the_talk_key_is_told_and_said_again_while_it_is_held(tmp_path, monkeypatch):
    monkeypatch.setattr(voicenet, "VC_REPEAT_S", 0.02)
    v, sent, _, _, _, words = vc(tmp_path, monkeypatch)
    v._tick()
    v.step_active(-1)
    v._on_engine({"op": "hold", "key": voicenet.VC, "down": True})
    assert wait(lambda: len(words) >= 3) and all(w["down"] for w in words)
    assert v.status()["vc"]["me"] and v.comms_payload()["vc"]["down"] and not v.comms_payload()["sending"]
    v._on_engine({"op": "hold", "key": voicenet.VC, "down": False})
    assert words[-1]["down"] is False
    n = len(words)
    assert wait(lambda: v._vc_beat is None) and len(words) == n and sent.ops("ptt") == []


def test_whatever_takes_the_key_or_the_room_away_lets_go(tmp_path, monkeypatch):
    v, _, _, nets, _, words = vc(tmp_path, monkeypatch)
    v._tick()

    def held():
        v.p["active"] = voicenet.VC
        v._send_bindings()
        v._vc_press(True, "key")
        assert words[-1]["down"]
    held()
    v.step_active(1)
    assert not words[-1]["down"]
    held()
    v.set_mute(True)
    assert not words[-1]["down"]
    v._vc_press(True, "key")
    assert not words[-1]["down"] and v.status()["muted_press_ago"] is not None
    v.set_mute(False)
    held()
    nets["vc"] = {**ROOM, "room": "org:lounge", "say": "x"}
    v._tick()
    assert not words[-1]["down"]
    held()
    nets["vc"] = None
    v._tick()
    assert not words[-1]["down"] and v.active_net() is None and v._active_waits()["label"] == "VC channel"
    v._vc_press(True, "key")
    assert not words[-1]["down"]
    nets["vc"] = dict(ROOM)
    v._tick()
    held()
    v._sock, v.p["on"] = None, False
    v._tick()
    assert not words[-1]["down"] and v.vc is None


def test_the_stream_deck_and_cockpit_talk_in_it_too(tmp_path, monkeypatch):
    v, sent, _, _, _, words = vc(tmp_path, monkeypatch)
    v._tick()
    v.step_active(-1)
    v.deck_ptt(voicenet.DECK_ACTIVE, True)
    v.page_ptt(voicenet.VC, True)
    assert words[-1]["down"] and len(words) == 1
    v.deck_ptt(voicenet.DECK_ACTIVE, False)
    assert v.vc_word()["down"]                                   # the other one still holds it
    v._expire_deck(time.time() + 10)
    assert not words[-1]["down"] and sent.ops("ptt") == []
    assert v.deck_payload()["active"] == {"on": True, "net": "vc", "label": "Alfa's channel"}
    p = v.page_payload()
    assert p["active"] == "vc" and p["cycle"][0] == "vc" and len(p["cycle"]) == 3


def test_the_key_between_voice_activation_and_push_to_talk(tmp_path, monkeypatch):
    v, sent, _, nets, _, words = vc(tmp_path, monkeypatch)
    v._tick()
    assert last(sent, "bindings")["actions"]["mode"] == MODE
    v._on_engine({"op": "action", "key": "mode"})
    assert words[-1]["mode"] == "ptt" and words[-1]["n"] > 0 and v.status()["vc"]["ptt"]
    v._tick()                                                    # 7Net has not heard of it yet
    assert v.status()["vc"]["ptt"]
    first = words[-1]["n"]
    v._on_engine({"op": "action", "key": "mode"})
    assert words[-1]["mode"] == "open" and words[-1]["n"] > first
    assert v.toggle_mode("open") is None                         # the button in the window: it is that already
    nets["vc"] = None
    v._tick()
    assert v.toggle_mode() is None


def test_an_older_7net_changes_nothing(tmp_path, monkeypatch):
    v, _, _, nets, _, _ = vc(tmp_path, monkeypatch, None)
    nets.pop("vc")
    v._tick()
    assert v.vc is None and voicenet.VC not in [n["id"] for n in v._cycle()] and v.status()["vc"] is None


def test_the_site_steps_the_active_channel_and_hears_of_the_key(tmp_path, monkeypatch):
    v, *_ = vc(tmp_path, monkeypatch)
    v._tick()
    r = commsrelay.CommsRelay(token=lambda: "7hl_test", voice=v)
    assert r.apply({"id": "s1", "action": "step", "by": -1}) and v.active_net()["id"] == "vc"
    assert not r.apply({"id": "s2", "action": "step", "by": 2})
    r.panel = True
    v.status = lambda real=v.status: {**real(), "page_talk": True}
    body = r._body()
    assert body["active"]["id"] == "vc" and body["panel"]["cycle"][0] == "vc" and body["vc"] == {"down": False, "mode": None, "n": 0}


def test_a_press_is_reported_at_once_and_again_every_second(tmp_path, monkeypatch):
    v, *_ = vc(tmp_path, monkeypatch)
    v._tick()
    v.p["active"] = "vc"
    got = []
    monkeypatch.setattr(api, "post_voice_comms", lambda token, body: got.append((time.time(), body["vc"]["down"])) or {})
    monkeypatch.setattr(commsrelay, "VC_EVERY_S", 0.1)
    monkeypatch.setattr(commsrelay, "MIN_GAP_S", 0.05)
    r = commsrelay.CommsRelay(token=lambda: "7hl_test", voice=v)
    monkeypatch.setattr(r, "_running", lambda: True)
    v.on_vc = lambda w: r.nudge()
    import threading
    threading.Thread(target=r._report_loop, daemon=True).start()
    assert wait(lambda: got)
    v._vc_press(True, "key")
    assert wait(lambda: sum(d for _, d in got) >= 3)
    v._vc_press(False, "key")
    assert wait(lambda: got[-1][1] is False)
    n = len(got)
    time.sleep(0.3)
    r.stop()
    assert len(got) == n


def test_every_window_of_ours_hears_it_and_no_other_page(monkeypatch):
    said = []

    def win(url):
        return SimpleNamespace(get_current_url=lambda: url, evaluate_js=lambda js: said.append((url, js)))
    monkeypatch.setattr(edgewin, "_json", lambda name: {})
    w = edgewin.EdgeWindow(SimpleNamespace(prefs=SimpleNamespace(get=lambda k: None)))
    w._window = win("https://www.7hills.space/edge")
    w._pops = {"chat": win("https://www.7hills.space/edge?tab=chat&solo=1"), "x": win("https://discord.com/login")}
    w.tell_vc({"down": True, "mode": None, "n": 0})
    assert wait(lambda: len(said) == 2)
    time.sleep(0.05)
    assert len(said) == 2 and "7net-link-vc" in said[0][1] and '"down": true' in said[0][1]
    w.show_vc("room:own:1")
    assert w.take_vc() == "room:own:1" and w.take_vc() is None
