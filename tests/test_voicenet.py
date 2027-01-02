"""Voice nets (voicenet.py, voiceengine.py, pttinput.py) without 7Net, LiveKit or sound
devices: the member's choices, joining and leaving nets, the mixer and learning a button."""

import io
import time
import base64
import json
import math
import struct
import wave

import pytest

from sevenhills_link import api, pttinput, voicenet

NETS = {
    "enabled": True, "reason": None, "url": "wss://voice.example",
    "nets": [
        {"id": "party:11111111-1111-1111-1111-111111111111", "type": "party", "label": "Party", "sub": "Run",
         "optional": False, "can_talk": True, "version": "0.0.0"},
        {"id": "org", "type": "org", "label": "Org", "sub": "Everyone", "optional": True, "can_talk": True, "version": "1.0.0"},
        {"id": "squadron:22222222-2222-2222-2222-222222222222", "type": "squadron", "label": "Black Wolves",
         "tag": "BW", "home": True, "optional": True, "can_talk": False, "version": "3.0.0"},
    ],
}


class Sent(list):
    def ops(self, op):
        return [m for m in self if m.get("op") == op]


def make(tmp_path, monkeypatch, nets=NETS):
    v = voicenet.VoiceNets(token=lambda: "7hl_test", folder=tmp_path)
    v.p["on"] = True        # 0.31.0: voice starts off; core.py switches it on when the member goes live
    sent = Sent()
    monkeypatch.setattr(v, "_send", lambda msg: sent.append(msg))
    monkeypatch.setattr(v, "_start_engine", lambda: True)
    monkeypatch.setattr(voicenet, "available", lambda: True)
    monkeypatch.setattr(api, "get_voice_nets", lambda token: json.loads(json.dumps(nets)))
    tokens = []

    def token(tok, net):
        tokens.append(net)
        n = next(x for x in nets["nets"] if x["id"] == net)
        return {"url": nets["url"], "token": "jwt-" + net, "key": "a2V5", "version": n["version"], "can_talk": n["can_talk"]}
    monkeypatch.setattr(api, "get_voice_token", token)
    return v, sent, tokens


def test_bind_key_by_kind_for_nets_that_come_and_go():
    assert voicenet.bind_key({"id": "party:x", "type": "party"}) == "party"
    assert voicenet.bind_key({"id": "command:x", "type": "command"}) == "command"
    assert voicenet.bind_key({"id": "squadron:x", "type": "squadron"}) == "squadron:x"
    assert voicenet.bind_key({"id": "org", "type": "org"}) == "org"


def test_joins_every_net_once_and_again_only_when_the_key_changes(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch)
    v._tick()
    assert sorted(m["net"] for m in sent.ops("join")) == sorted(n["id"] for n in NETS["nets"])
    assert len(tokens) == 3
    sent.clear()
    v._tick()
    assert sent.ops("join") == []      # nothing changed
    changed = json.loads(json.dumps(NETS))
    changed["nets"][1]["version"] = "2.0.0"
    monkeypatch.setattr(api, "get_voice_nets", lambda token: changed)
    v._tick()
    assert [m["net"] for m in sent.ops("join")] == ["org"]


def test_switching_org_off_leaves_it_and_is_remembered(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    sent.clear()
    v.set_net("org", on=False)
    v._tick()
    assert [m["net"] for m in sent.ops("leave")] == ["org"]
    again = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    assert again.p["off"] == {"org": True}


def test_the_ear_is_kept_per_kind_and_sent_to_the_engine(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    sent.clear()
    party = "party:11111111-1111-1111-1111-111111111111"
    v.set_net(party, pan="right")
    assert sent.ops("volume")[-1] == {"op": "volume", "net": party, "volume": 1.0, "pan": "right"}
    assert v.p["pan"] == {"party": "right"}                     # the next party is in the right ear too
    assert next(n for n in v.status()["nets"] if n["id"] == party)["pan"] == "right"
    v.set_net(party, pan="both")
    assert v.p["pan"] == {}
    v.set_net("org", pan="left")
    again = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    assert again.p["pan"] == {"org": "left"}


def test_a_party_cannot_be_switched_off(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    v.set_net("party:11111111-1111-1111-1111-111111111111", on=False)
    assert v.p["off"] == {}


def test_a_net_that_is_gone_is_left(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    fewer = {**NETS, "nets": NETS["nets"][1:]}
    monkeypatch.setattr(api, "get_voice_nets", lambda token: fewer)
    sent.clear()
    v._tick()
    assert [m["net"] for m in sent.ops("leave")] == ["party:11111111-1111-1111-1111-111111111111"]


def test_voice_off_on_7net_joins_nothing(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch, {"enabled": False, "reason": "off", "url": None, "nets": []})
    stopped = []
    monkeypatch.setattr(v, "_stop_engine", lambda: stopped.append(1))
    v._tick()
    assert tokens == [] and stopped


def test_learned_button_is_kept_unless_another_net_has_it(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    v.learn("party")
    v._on_engine({"op": "learned", "binding": {"kind": "key", "vk": 120, "label": "F9"}})
    assert v.p["bind"]["party"]["label"] == "F9"
    v.learn("org")
    v._on_engine({"op": "learned", "binding": {"kind": "key", "vk": 120, "label": "F9"}})
    assert "org" not in v.p["bind"]
    assert "already the talk button for Party" in v.learn_error
    maps = sent.ops("bindings")
    assert maps[-1]["map"] == {"party:11111111-1111-1111-1111-111111111111": {"kind": "key", "vk": 120, "label": "F9"}}


def test_status_merges_engine_state(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    v._on_engine({"op": "state", "level": 0.4, "nets": {"org": {"state": "connected", "people": 12, "talking": ["Vexa"], "me": False}}})
    s = v.status()
    org = next(n for n in s["nets"] if n["id"] == "org")
    assert org["state"] == "connected" and org["talking"] == ["Vexa"] and org["people"] == 12
    sq = next(n for n in s["nets"] if n["type"] == "squadron")
    assert sq["home"] is True and sq["can_talk"] is False and sq["bind_key"] == sq["id"]
    assert v.deck_payload()["nets"][1]["talking"] == ["Vexa"]


def test_learner_takes_a_new_key_or_button():
    class Fake:
        def __init__(self):
            self.keys, self.joys = {0x41}, {}

        def snapshot(self):
            return set(self.keys), dict(self.joys)

        def joy_name(self, dev):
            return "Stick"

    f = Fake()
    learner = pttinput.Learner(f)
    assert learner.poll() is None                  # A was already held
    f.joys = {1: 1 << 13}
    assert learner.poll() is None                  # saved when it is let go
    f.joys = {}
    got = learner.poll()
    assert got == {"kind": "joy", "dev": 1, "button": 14, "label": "Joy2 B14", "name": "Stick"}
    learner = pttinput.Learner(f)
    f.keys = {0x41, 0x78}
    assert learner.poll() is None
    f.keys = {0x41}
    assert learner.poll()["label"] == "F9"
    learner = pttinput.Learner(f)
    f.keys = {0x41, 0x78, 0x1B}
    assert learner.poll() == {"kind": "cancel"}
    assert pttinput.same({"kind": "key", "vk": 1}, {"kind": "key", "vk": 1, "label": "x"})
    assert not pttinput.same({"kind": "joy", "dev": 0, "button": 1}, {"kind": "joy", "dev": 1, "button": 1})


def test_learner_takes_combos_of_keys_and_stick_buttons():
    class Fake:
        def __init__(self):
            self.keys, self.joys = set(), {}

        def snapshot(self):
            return set(self.keys), dict(self.joys)

        def joy_name(self, dev):
            return "Stick"

    f = Fake()
    learner = pttinput.Learner(f)
    f.keys = {0x78}                                # F9 first, then Left Ctrl: modifier still first
    assert learner.poll() is None
    f.keys = {0x78, 0xA2}
    assert learner.poll() is None
    f.keys = {0xA2}
    got = learner.poll()
    assert got["kind"] == "combo" and got["label"] == "LCtrl+F9"
    assert [p["vk"] for p in got["parts"]] == [0xA2, 0x78]

    learner = pttinput.Learner(f)                  # LCtrl still held from before: ignored until let go
    f.keys, f.joys = set(), {0: (1 << 2) | (1 << 13)}
    assert learner.poll() is None
    f.joys = {0: 1 << 13}
    got = learner.poll()
    assert got["label"] == "Joy1 B3+Joy1 B14" and len(got["parts"]) == 2

    learner = pttinput.Learner(f)                  # key + stick button mixed
    f.keys, f.joys = set(), {}
    learner.poll()
    f.keys, f.joys = {0xA0}, {2: 1}
    learner.poll()
    f.keys = set()
    assert learner.poll()["label"] == "LShift+Joy3 B1"

    combo = {"kind": "combo", "label": "x", "parts": [{"kind": "key", "vk": 0xA2}, {"kind": "key", "vk": 0x78}]}
    flip = {"kind": "combo", "label": "y", "parts": [{"kind": "key", "vk": 0x78}, {"kind": "key", "vk": 0xA2}]}
    f9 = {"kind": "key", "vk": 0x78}
    assert pttinput.same(combo, flip) and not pttinput.same(combo, f9)
    # F9 for Party, LCtrl+F9 for Org: both "held" while LCtrl+F9 is down, only Org talks.
    assert pttinput.suppressed({"party": f9, "org": combo}, {"party", "org"}) == {"party"}
    assert pttinput.suppressed({"party": f9, "org": combo}, {"party"}) == set()


def test_learner_keeps_an_sdl_stick_by_its_id_with_buttons_past_32():
    class Fake:
        def __init__(self):
            self.keys, self.joys = set(), {}

        def snapshot(self):
            return set(self.keys), dict(self.joys)

        def joy_name(self, dev):
            return "VPC Throttle"

        def joy_label(self, dev):
            return "Joy2"

    f = Fake()
    learner = pttinput.Learner(f)
    f.joys = {"0300abcd/SN1": 1 << 46}
    assert learner.poll() is None
    f.joys = {}
    got = learner.poll()
    assert got == {"kind": "joy", "id": "0300abcd/SN1", "button": 47, "label": "Joy2 B47", "name": "VPC Throttle"}
    old = {"kind": "joy", "dev": 1, "button": 47}
    assert pttinput.same(got, dict(got)) and not pttinput.same(got, old)


def test_combo_is_held_only_when_every_part_is():
    class In(pttinput.Inputs):
        def __init__(self, keys, joys):
            self._k, self._j = keys, joys

        def key_down(self, vk):
            return vk in self._k

        def joy_buttons(self, dev):
            return self._j.get(dev, 0)

    combo = {"kind": "combo", "label": "x", "parts": [{"kind": "key", "vk": 0xA2}, {"kind": "joy", "dev": 0, "button": 3}]}
    assert In({0xA2}, {0: 1 << 2}).held(combo)
    assert not In({0xA2}, {}).held(combo)
    assert not In(set(), {0: 1 << 2}).held(combo)
    assert not In(set(), {}).held({"kind": "combo", "parts": []})


def test_mixer_adds_up_sources_with_their_gains():
    np = pytest.importorskip("numpy")
    from sevenhills_link import voiceengine
    m = voiceengine.Mixer()
    m.master = 0.5
    m.gains["net:a"] = 1.0
    m.push("a|x", "net:a", np.full(480, 1000, dtype=np.int16).tobytes())
    m.push("callout", "callouts", np.full(240, 2000, dtype=np.int16).tobytes())
    out = m.pull(480)
    assert out[0] == 500 + 2000 and out[300] == 500
    assert not m.busy("callout")
    m.deaf = True
    m.push("a|x", "net:a", np.full(480, 1000, dtype=np.int16).tobytes())
    m.push("rxclick", "rx:a", np.full(480, 7, dtype=np.int16).tobytes())
    m.push("click", "fx:a", np.full(480, 100, dtype=np.int16).tobytes())
    m.push("callout", "callouts", np.full(480, 20, dtype=np.int16).tobytes())
    m.push("ui", "fx:__ui", np.full(480, 3, dtype=np.int16).tobytes())
    # Mute comms (0.30.0): others' voices and clicks are silent; your talk blip, callouts and its own sound play
    assert m.pull(480)[0] == 100 + 20 + 3


def test_mixer_puts_each_net_in_its_ear():
    np = pytest.importorskip("numpy")
    from sevenhills_link import voiceengine
    m = voiceengine.Mixer()
    m.master = 1.0
    m.pans["a"] = "left"
    m.pans["b"] = "right"
    m.push("a|x", "net:a", np.full(480, 1000, dtype=np.int16).tobytes())
    m.push("b|y", "net:b", np.full(480, 300, dtype=np.int16).tobytes())
    m.push("c|z", "net:c", np.full(480, 10, dtype=np.int16).tobytes())
    m.push("click", "fx:b", np.full(480, 5, dtype=np.int16).tobytes())
    m.push("callout", "callouts", np.full(480, 2, dtype=np.int16).tobytes())
    out = m.pull_stereo(480)
    assert out.shape == (480, 2)
    assert list(out[0]) == [1000 + 10 + 2, 300 + 10 + 5 + 2]   # b and its talk blip right, c and callouts both
    m.push("a|x", "net:a", np.full(480, 1000, dtype=np.int16).tobytes())
    assert m.pull(480)[0] == 1000                               # one-channel headphones: ears do not apply


def test_mixer_drops_audio_that_waited_too_long():
    np = pytest.importorskip("numpy")
    from sevenhills_link import voiceengine
    m = voiceengine.Mixer()
    m.push("a|x", "net:a", np.zeros(voiceengine.MAX_BUF * 2, dtype=np.int16).tobytes())
    assert len(m._bufs["a|x"]) == voiceengine.MAX_BUF * 2


def test_callout_wav_becomes_48k_mono(tmp_path):
    np = pytest.importorskip("numpy")
    from sevenhills_link import voiceengine
    p = tmp_path / "c.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"".join(struct.pack("<hh", int(8000 * math.sin(i / 10)), int(8000 * math.sin(i / 10))) for i in range(2400)))
    pcm = voiceengine._read_wav(str(p))
    assert len(pcm) // 2 == 4800      # 0.1 s at 48 kHz
    assert np.frombuffer(pcm, dtype=np.int16).max() > 7000


ME = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
VEXA = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
SMILEX = "cccccccc-cccc-cccc-cccc-cccccccccccc"
DIRECT_NETS = {
    **NETS,
    "direct": {"can_send": True, "dnd": False},
    "nets": NETS["nets"] + [{"id": "direct:" + ME, "type": "direct", "label": "Direct", "sub": "Sends to you",
                             "optional": False, "can_talk": False, "version": "0.0.0"}],
}
PEOPLE = {"me": ME, "dnd": False, "groups": [], "people": [
    {"id": VEXA, "name": "Vexa", "online": True, "dnd": False, "blocked": False, "reachable": True},
    {"id": SMILEX, "name": "Smilex", "online": True, "dnd": True, "blocked": False, "reachable": False},
]}


def make_direct(tmp_path, monkeypatch, refuse=()):
    v, sent, tokens = make(tmp_path, monkeypatch, DIRECT_NETS)
    monkeypatch.setattr(api, "get_voice_people", lambda token: json.loads(json.dumps(PEOPLE)))

    def token(tok, net):
        tokens.append(net)
        if net.startswith("direct:") and net != "direct:" + ME:
            if net.split(":", 1)[1] in refuse:
                raise api.ApiError(403, "They have Do not disturb on")
            return {"url": "wss://voice.example", "token": "jwt", "key": "a2V5", "version": "0.0.0", "can_talk": True}
        n = next(x for x in DIRECT_NETS["nets"] if x["id"] == net)
        return {"url": "wss://voice.example", "token": "jwt", "key": "a2V5", "version": n["version"], "can_talk": n["can_talk"]}
    monkeypatch.setattr(api, "get_voice_token", token)
    return v, sent, tokens








def test_groups_and_choices_go_to_7net(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(api, "voice_groups", lambda t, m, b: calls.append((m, b)) or {"ok": True})
    monkeypatch.setattr(api, "voice_me", lambda t, b: calls.append(("ME", b)) or {"ok": True})
    v._tick()
    v.tick(VEXA, True)
    assert v.save_group("Mining crew") is None
    assert calls[-1] == ("POST", {"name": "Mining crew", "members": [VEXA]})
    assert v.save_group("", "g1") is None
    assert calls[-1] == ("PATCH", {"id": "g1", "members": [VEXA]})
    assert v.delete_group("g1") is None and calls[-1] == ("DELETE", {"id": "g1"})
    assert v.set_dnd(True) is None and calls[-1] == ("ME", {"dnd": True})
    assert v.block(VEXA, True) is None and calls[-1] == ("ME", {"block": VEXA})
    assert VEXA not in v.ticked
    monkeypatch.setattr(api, "voice_me", lambda t, b: (_ for _ in ()).throw(api.ApiError(503, "Could not save that")))
    assert v.set_dnd(False) == "Could not save that"






def test_engine_takes_several_buttons_for_one_net():
    np = pytest.importorskip("numpy")  # noqa: F841 - the engine module needs it
    from sevenhills_link import voiceengine
    e = voiceengine.Engine.__new__(voiceengine.Engine)
    e.bindings, e._hold_down = {}, {"ai", "vc"}
    voiceengine.Engine.handle(e, {"op": "bindings", "holds": {"ai": {"kind": "key", "vk": 4}}, "map": {"direct:x": [{"kind": "key", "vk": 1}, {"kind": "key", "vk": 2}], "org": {"kind": "key", "vk": 3}, "bad": [1]}})
    assert set(e.bindings) == {"direct:x", "org"}
    assert e._hold_down == {"ai"}          # one that is gone is counted from the start when it comes back



def test_deck_talk_key_presses_and_lets_go_and_expires_without_repeats(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch)
    v._tick()
    sent.clear()
    v.deck_ptt("org", True)
    assert sent.ops("ptt") == [{"op": "ptt", "net": "org", "down": True}]
    v.deck_ptt("org", True)                               # the plugin's repeat while held
    v.deck_ptt("org", False)
    assert sent.ops("ptt")[-1] == {"op": "ptt", "net": "org", "down": False}
    sent.clear()
    v.deck_ptt("org", True)
    v._expire_deck(time.time() + 1.0)                     # still repeated in time: held
    assert not [m for m in sent.ops("ptt") if not m["down"]]
    v._expire_deck(time.time() + voicenet.DECK_HOLD_S + 0.1)  # no repeat (plugin closed): let go
    assert sent.ops("ptt")[-1] == {"op": "ptt", "net": "org", "down": False}
    sent.clear()
    v.ptt("org", True)                                    # the Edge page's touch button is not timed out
    v._expire_deck(time.time() + 60)
    assert sent.ops("ptt") == [{"op": "ptt", "net": "org", "down": True}]
    v.stop()


def test_deck_send_key_keeps_its_rooms_for_the_press_and_release_all(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    v._tick()
    v.p["sends"] = {"a": [VEXA]}
    v.p["bind"]["send:a"] = {"kind": "key", "vk": 0x76, "label": "F7"}
    v._tick()
    sent.clear()
    v.deck_ptt("send:a", True)
    assert sent.ops("ptt") == [{"op": "ptt", "net": "direct:" + VEXA, "down": True}]
    v.p["sends"] = {}                                     # removed while held: the same room is let go
    v.deck_ptt("send:a", False)
    assert sent.ops("ptt")[-1] == {"op": "ptt", "net": "direct:" + VEXA, "down": False}
    sent.clear()
    v.deck_ptt("direct:" + ME, True)                      # nobody talks in their own inbox
    assert sent.ops("ptt") == []
    v.deck_ptt("org", True)
    sent.clear()
    v.release_deck()
    assert sent.ops("ptt") == [{"op": "ptt", "net": "org", "down": False}]
    v.stop()


def test_deck_payload_carries_ear_state_and_line(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch)
    v._tick()
    v.set_net(NETS["nets"][0]["id"], pan="left")
    v._on_engine({"op": "state", "nets": {"org": {"state": "connected", "people": 4, "talking": []}}})
    nets = {n["id"]: n for n in v.deck_payload()["nets"]}
    assert nets[NETS["nets"][0]["id"]]["pan"] == "left"
    assert nets["org"]["state"] == "connected" and nets["org"]["people"] == 4 and nets["org"]["sub"] == "Everyone"


F7 = {"kind": "key", "vk": 0x76, "label": "F7"}
F8 = {"kind": "key", "vk": 0x77, "label": "F8"}


def test_send_to_one_or_more_people_with_one_button(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    v._tick()
    assert "direct:" + ME in tokens                       # the inbox, listen only
    v.tick(VEXA, True)
    v._tick()
    assert not any(t == "direct:" + VEXA for t in tokens)  # ticking alone sends nowhere
    assert v.add_binding("send") is None
    key = v.learning
    assert key.startswith("send:") and v.ticked == []
    v._on_engine({"op": "learned", "binding": F7})
    sent.clear()
    v._tick()
    assert [m["net"] for m in sent.ops("join")] == ["direct:" + VEXA]
    assert sent.ops("bindings")[-1]["map"]["direct:" + VEXA] == [F7]
    inbox = next(n for n in v.status()["nets"] if n["type"] == "direct")
    assert inbox["can_talk"] is False and inbox["binding"] is None
    b = v.status()["bindings"][0]
    assert b["kind"] == "send" and b["name"] == "Vexa" and b["binding"] == "F7"
    # The deck and the Edge page get it as a talk key of its own.
    deck = v.deck_payload()["nets"]
    assert any(n["id"] == key and n["type"] == "send" for n in deck)
    assert not any(n["type"] == "direct" for n in deck)
    sent.clear()
    v.ptt(key, True)
    assert sent.ops("ptt") == [{"op": "ptt", "net": "direct:" + VEXA, "down": True}]
    v.ptt(key, False)
    assert v.remove_binding(key) is None
    sent.clear()
    v._tick()
    assert [m["net"] for m in sent.ops("leave")] == ["direct:" + VEXA]
    v.stop()


def test_two_send_bindings_share_a_person_and_each_button_works(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    v._tick()
    v.p["sends"] = {"a": [VEXA], "b": [VEXA, SMILEX]}
    v.p["bind"]["send:a"] = F7
    v.p["bind"]["send:b"] = F8
    v.people["people"][1]["reachable"] = True
    v._tick()
    m = sent.ops("bindings")[-1]["map"]
    assert m["direct:" + VEXA] == [F7, F8] and m["direct:" + SMILEX] == [F8]


def test_a_refused_send_room_is_dropped(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch, refuse=(VEXA,))
    v._tick()
    v.p["sends"] = {"a": [VEXA]}
    v.p["bind"]["send:a"] = F7
    v._tick()
    assert v.status()["send_errors"] == {VEXA: "They have Do not disturb on"}
    assert v._send_rooms() == []
    assert "Do not disturb" in v.status()["bindings"][0]["error"]


def test_make_group_needs_two_and_shows_who_is_in_it(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(api, "voice_groups", lambda t, m, b: calls.append((m, b)) or {"ok": True, "id": "g9"})
    v._tick()
    v.ticked = [VEXA]
    assert "two or more" in v.add_binding("group")
    v.ticked = [VEXA, SMILEX]
    assert v.add_binding("group", "") is None
    assert calls[0] == ("POST", {"name": "Vexa, Smilex", "members": [VEXA, SMILEX]})
    assert v.learning == "group:g9"
    v.learn(None)
    v.people["groups"] = [{"id": "g9", "name": "Wing", "mine": False, "members": [ME, VEXA]}]
    g = next(b for b in v.status()["bindings"] if b["kind"] == "group")
    assert g["people"] == ["You", "Vexa"] and g["mine"] is False
    assert v.remove_binding("group:g9") is None and calls[-1] == ("DELETE", {"id": "g9"})   # leaves it
    assert v.add_binding() == "Tick one or more people first"


def test_old_person_buttons_become_send_bindings_and_direct_is_no_button(tmp_path):
    (tmp_path / "voice.json").write_text(json.dumps({"bind": {"person:" + VEXA: F7, "direct": F8}}))
    v = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    assert list(v.p["sends"].values()) == [[VEXA]]
    sid = next(iter(v.p["sends"]))
    assert v.p["bind"] == {"send:" + sid: F7}


def test_the_ship_net_keeps_its_button_from_ship_to_ship():
    assert voicenet.bind_key({"id": "ship:abc", "type": "ship"}) == "ship"



def test_ship_is_always_listed_so_its_button_can_be_set_before_boarding(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch)
    v._tick()
    s = v.status()
    ship = [n for n in s["nets"] if n["type"] == "ship" and not n.get("section")]      # its four sections stand in too (0.29.1)
    assert len(ship) == 1 and ship[0]["id"] == "ship" and ship[0]["state"] == "idle" and ship[0]["bind_key"] == "ship"
    # Not joined, no talk key on the deck, and talking in it sends nothing.
    assert "ship" not in tokens
    assert all(n["type"] != "ship" for n in v.deck_payload()["nets"])
    before = len(sent.ops("ptt"))
    v.ptt("ship", True)
    assert len(sent.ops("ptt")) == before


# ------------------------------------------------------------ Party (0.51.0)

PARTY_B = "party:33333333-3333-3333-3333-333333333333"
F8 = {"kind": "key", "label": "F8", "vk": 119}


def nets_with(*party, ship=False):
    """7Net's list for a member who is in this party, or in none; aboard a ship with others or not."""
    nets = json.loads(json.dumps(NETS))
    rest = [n for n in nets["nets"] if n["type"] != "party"]
    # 7Net lists the ship first, then the party (ORDER in lib/voice-nets-server.ts).
    here = [{"id": "ship:S1", "type": "ship", "label": "Ship", "sub": "Idris", "optional": True, "can_talk": True, "version": "0.0.0"}] if ship else []
    nets["nets"] = here + [{"id": p, "type": "party", "label": "Party", "sub": "Run", "optional": False, "can_talk": True, "version": "0.0.0"} for p in party] + rest
    return nets


def test_party_is_always_listed_so_its_button_can_be_set_before_a_party(tmp_path, monkeypatch):
    now = nets_with()                                                                 # in no party
    v, sent, tokens = make(tmp_path, monkeypatch, now)
    v._tick()
    first = v.status()["nets"][0]
    assert (first["id"], first["bind_key"], first["state"], first["placeholder"]) == ("party", "party", "idle", True)
    assert {"key": "party", "name": "Talk on Party", "button": None} in v.own_keys()  # Assist > Bindings and Home
    # Not joined, no talk key of its own on the deck or in Cockpit, and talking in it sends nothing.
    assert "party" not in tokens and all(n["type"] != "party" for n in v.deck_payload()["nets"])
    n = len(sent.ops("ptt"))
    v.ptt("party", True)
    assert len(sent.ops("ptt")) == n
    v.p["bind"]["party"] = F8
    v._tick()
    assert F8 not in sent.ops("bindings")[-1]["map"].values()                         # set, and heard nowhere yet


def test_one_party_button_follows_you_from_party_to_party_and_is_silent_between(tmp_path, monkeypatch):
    now = nets_with()
    v, sent, _ = make(tmp_path, monkeypatch, now)
    v.p["bind"]["party"] = F8
    heard = []
    for party in ((PARTY,), (PARTY_B,), (), (PARTY,)):
        now["nets"] = nets_with(*party)["nets"]
        v._tick()
        heard.append([net for net, b in sent.ops("bindings")[-1]["map"].items() if b == F8])
        assert [n["id"] for n in v.status()["nets"] if n["type"] == "party"] == list(party or ("party",))      # one row, always
    assert heard == [[PARTY], [PARTY_B], [], [PARTY]]
    assert [m["net"] for m in sent.ops("leave")] == [PARTY, PARTY_B]


def test_a_new_group_shows_at_once_even_when_the_people_list_fails(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    v._tick()
    monkeypatch.setattr(api, "voice_groups", lambda t, m, b: {"ok": True, "id": "g7", "members": [ME, VEXA, SMILEX]})

    def refused(token):
        raise api.ApiError(429, "Too many requests")
    monkeypatch.setattr(api, "get_voice_people", refused)
    v.ticked = [VEXA, SMILEX]
    assert v.add_binding("group", "Online lovers") is None
    v.learn(None)
    g = [b for b in v.status()["bindings"] if b["kind"] == "group" and b["id"] == "g7"]
    assert len(g) == 1 and g[0]["name"] == "Online lovers" and g[0]["mine"] is True and g[0]["members"] == 3
    assert v.people_error == "Too many requests"


def test_stream_deck_talks_to_one_friend_without_a_send_binding(tmp_path, monkeypatch):
    people = json.loads(json.dumps(PEOPLE))
    people["people"][0]["friend"] = True
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    monkeypatch.setattr(api, "get_voice_people", lambda token: json.loads(json.dumps(people)))
    v._tick()
    # Shown on Talk to…: Vexa's inbox is joined ahead, so a press talks at once.
    v.deck_prepare([VEXA, ME, "not-a-member"])
    v._tick()
    assert "direct:" + VEXA in tokens and list(v.adhoc) == [VEXA]
    assert v._ptt_rooms("to:" + VEXA) == ["direct:" + VEXA]
    assert v._ptt_rooms("to:" + ME) == []
    v.deck_ptt("to:" + VEXA, True)
    assert sent.ops("ptt")[-1] == {"op": "ptt", "net": "direct:" + VEXA, "down": True}
    v.deck_ptt("to:" + VEXA, False)
    assert sent.ops("ptt")[-1]["down"] is False
    # Friends and who talks to you, for the deck.
    v._on_engine({"op": "state", "nets": {"direct:" + ME: {"state": "connected", "talking": ["Vexa"], "talking_ids": {VEXA: "Vexa"}}}})
    d = v.deck_payload()
    assert [c["id"] for c in d["contacts"]] == [VEXA] and d["contacts"][0]["talking"] is True
    assert {"name": "Vexa", "net": "direct", "label": "Direct", "type": "direct", "color": None, "from": VEXA} in d["talkers"]
    # A picked person is let go after ADHOC_S.
    v.adhoc[VEXA] = 0
    assert VEXA not in v.bound_people()


def test_a_send_key_lights_when_its_person_talks_to_you(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    v._tick()
    v.ticked = [VEXA]
    v.add_binding("send")
    v.learn(None)
    v._on_engine({"op": "state", "nets": {"direct:" + ME: {"state": "connected", "talking": ["Vexa"], "talking_ids": {VEXA: "Vexa"}}}})
    send = next(n for n in v.deck_payload()["nets"] if n["type"] == "send")
    assert send["talking"] == ["Vexa"]
    # From a phone's browser (Comms on 7Net) Vexa joins as '<id>:web': still Vexa.
    v._on_engine({"op": "state", "nets": {"direct:" + ME: {"state": "connected", "talking": ["Vexa"], "talking_ids": {VEXA + ":web": "Vexa"}}}})
    d = v.deck_payload()
    assert next(n for n in d["nets"] if n["type"] == "send")["talking"] == ["Vexa"]
    assert {"name": "Vexa", "net": "direct", "label": "Direct", "type": "direct", "color": None, "from": VEXA} in d["talkers"]


def test_sealed_identities_in_org_get_their_names_from_7net(tmp_path, monkeypatch):
    """Org and the squadron nets carry no names (0.20.0): 7Net is asked who talks."""
    v = make(tmp_path, monkeypatch)[0]
    asked = []

    def who(token, net, ids):
        asked.append((net, list(ids)))
        return {"who": {"m_abc": {"id": VEXA, "name": "Vexa"}}}

    monkeypatch.setattr(voicenet.api, "voice_who", who)
    monkeypatch.setattr(voicenet.threading, "Thread", lambda target, args=(), **kw: type("T", (), {"start": lambda self: target(*args)})())
    v._on_engine({"op": "state", "nets": {"org": {"state": "connected", "talking": ["Member"], "talking_ids": {"m_abc": "Member", "m_zzz": "Member"}}}})
    assert asked == [("org", ["m_abc", "m_zzz"])]
    st = v.engine["nets"]["org"]
    assert st["talking_ids"] == {"m_abc": "Vexa", "m_zzz": "Someone"} and st["talking"] == ["Someone", "Vexa"]
    # Known names are not asked for again; the unknown one not within 3 seconds.
    v._on_engine({"op": "state", "nets": {"org": {"state": "connected", "talking": ["Member"], "talking_ids": {"m_abc": "Member", "m_zzz": "Member"}}}})
    assert len(asked) == 1
    # Plain identities (party, ship, Direct) keep the names the room gave.
    v._on_engine({"op": "state", "nets": {"party:p": {"state": "connected", "talking": ["Kestrel"], "talking_ids": {VEXA: "Kestrel"}}}})
    assert v.engine["nets"]["party:p"]["talking"] == ["Kestrel"] and len(asked) == 1



# ------------------------------------------------------------ the active channel (0.22.0)

PARTY, SQ = "party:11111111-1111-1111-1111-111111111111", "squadron:22222222-2222-2222-2222-222222222222"
F9 = {"kind": "key", "label": "F9", "vk": 120}
F10 = {"kind": "key", "label": "F10", "vk": 121}


def test_the_active_channel_is_the_first_you_can_talk_in_until_one_is_picked(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    assert v.active_net()["id"] == PARTY                 # listen-only nets are never active
    st = {n["id"]: (n["active"], n["can_active"]) for n in v.status()["nets"] if n["id"] in (PARTY, "org", SQ)}
    assert st == {PARTY: (True, True), "org": (False, True), SQ: (False, False)}
    assert v.set_active("org") is True and v.active_net()["id"] == "org"
    assert v.set_active(SQ) is False and v.active_net()["id"] == "org"


def test_next_and_previous_step_round_the_nets_that_are_on_and_tell_the_window(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    stepped = []
    v._on_active = lambda net: stepped.append(net["type"])
    v._on_engine({"op": "action", "key": "next"})
    assert v.active_net()["id"] == "org"
    v._on_engine({"op": "action", "key": "next"})
    assert v.active_net()["id"] == PARTY                 # round again; the squadron is listen only
    v._on_engine({"op": "action", "key": "prev"})
    assert v.active_net()["id"] == "org" and stepped == ["org", "party", "org"]
    v.set_net("org", on=False)                           # switched off: no longer a step, and the button is silent (0.51.0)
    assert v.active_net() is None and v.status()["active"]["waits"] == {"key": "org", "label": "Org", "off": True}
    v._on_engine({"op": "action", "key": "prev"})
    assert v.active_net()["id"] == PARTY                 # a step from there picks one again


def test_the_active_button_is_silent_when_the_picked_party_ends_and_talks_again_in_the_next(tmp_path, monkeypatch):
    now = nets_with(PARTY)
    v, sent, _ = make(tmp_path, monkeypatch, now)
    v._tick()
    v.p["bind"][voicenet.ACTIVE_TALK] = F10
    assert v.set_active(PARTY)
    now["nets"] = nets_with()["nets"]                    # the party ends
    v._tick()
    # Before 0.51.0 the button went on to Org: the whole org heard what was meant for the party.
    assert v.active_net() is None and sent.ops("bindings")[-1]["map"] == {} and v._ptt_rooms(voicenet.DECK_ACTIVE) == []
    st = v.status()
    assert st["active"]["on"] and st["active"]["net"] is None and st["active"]["waits"] == {"key": "party", "label": "Party", "off": False}
    assert [n["id"] for n in st["nets"] if n["waits"]] == ["party"] and not any(n["active"] for n in st["nets"])
    assert v.comms_payload()["active"]["label"] == "Party (closed)"
    assert v.deck_payload()["active"] == {"on": True, "net": None, "label": None}       # the deck's key says NO CHANNEL
    now["nets"] = nets_with(PARTY_B)["nets"]             # the next party: no new choice needed
    v._tick()
    assert v.active_net()["id"] == PARTY_B and sent.ops("bindings")[-1]["map"] == {PARTY_B: [F10]}
    assert v.status()["active"]["waits"] is None and v.comms_payload()["active"]["label"] == "Party"


def test_a_picked_party_is_kept_silent_when_link_starts_without_one(tmp_path, monkeypatch):
    v, _, _ = make(tmp_path, monkeypatch, nets_with(PARTY))
    v._tick()
    v.set_active(PARTY)
    v2, _, _ = make(tmp_path, monkeypatch, nets_with())
    assert v2.status()["active"]["waits"] is None        # nothing is said about it before 7Net has answered
    v2._tick()
    assert v2.active_net() is None and v2.status()["active"]["waits"]["label"] == "Party"
    assert v2.step_active(-1)["id"] == "org"             # Previous goes in from the end, Next from the top
    v2.p["active"] = "squadron:gone"                     # a squadron you left: no name to give
    assert v2.active_net() is None and v2.status()["active"]["waits"] == {"key": "squadron:gone", "label": None, "off": False}
    assert v2.comms_payload()["active"]["label"] == "Your channel (closed)"
    assert v2.step_active(1)["id"] == "org"


def test_with_nothing_picked_the_active_button_never_goes_on_to_a_net_that_was_open_all_along(tmp_path, monkeypatch):
    now = nets_with()
    v, _, _ = make(tmp_path, monkeypatch, now)

    def after(**kw):
        now["nets"] = nets_with(*kw.pop("party", ()), **kw)["nets"]
        v._tick()
        net = v.active_net()
        return net and net["type"]
    assert after() == "org"                              # nothing picked: the first you can talk in, as before
    assert after(party=(PARTY,)) == "party"              # a party opens: it goes there by itself, as before
    assert after() is None                               # it ends: not on to Org
    assert v.status()["active"]["waits"]["label"] == "Party"
    assert after(party=(PARTY_B,)) == "party"
    assert after(party=(PARTY_B,), ship=True) == "ship"  # aboard with others: the ship is first in 7Net's list
    assert after(party=(PARTY_B,)) is None               # off the ship: the party was open all along
    assert after() is None
    assert after(party=(PARTY,)) == "party"              # a new one is a new one
    assert v.p["active"] is None                         # and none of this was stored as a choice


def test_the_active_talk_button_is_one_more_talk_button_of_the_active_net(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    v.p["bind"]["org"] = F9
    v.p["bind"][voicenet.ACTIVE_TALK] = F10
    v.p["bind"][voicenet.ACTIVE_NEXT] = {"kind": "key", "label": "F11", "vk": 122}
    v.set_active("org")
    m = sent.ops("bindings")[-1]
    assert m["map"]["org"] == [F9, F10] and PARTY not in m["map"]
    assert list(m["actions"]) == ["next"]
    v.step_active(1)
    m = sent.ops("bindings")[-1]
    assert m["map"] == {"org": F9, PARTY: [F10]}
    keys = {k["key"]: k["binding"] for k in v.status()["active"]["keys"]}
    assert keys == {"active:talk": "F10", "active:next": "F11", "active:prev": None}


def test_the_active_choice_is_kept_between_starts(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    v.set_active("org")
    v2, _, _ = make(tmp_path, monkeypatch)
    v2._tick()
    assert v2.active_net()["id"] == "org"


# ------------------------------------------------------------ the active channel's name, spoken (0.22.1)

def _wait_for(cond, seconds=2.0):
    end = time.time() + seconds
    while time.time() < end and not cond():
        time.sleep(0.01)
    return cond()


def test_a_change_of_active_channel_says_its_name_once_the_sound_is_here(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    asked = []
    monkeypatch.setattr(api, "get_voice_name_audio", lambda token, net, limit=0: asked.append(net) or b"RIFF" + b"\0" * 40)
    v._sock = object()
    v._tick()                                             # fetches the names of the nets that can be active
    org = next(n for n in v.nets if n["id"] == "org")
    assert _wait_for(lambda: v._name_file(org).exists())
    assert sorted(asked) == sorted([PARTY, "org"])         # not the listen-only squadron
    assert v.say_name(org) == "said"
    m = sent.ops("play")[-1]
    assert m["name"] is True and m["pan"] == "both" and m["path"] == str(v._name_file(org))


def test_no_sound_yet_means_a_tone_and_one_request_only(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    asked = []

    def none(token, net, limit=0):
        asked.append(net)
        raise api.ApiError(404, "Not Found")
    monkeypatch.setattr(api, "get_voice_name_audio", none)
    v._sock = object()
    v._tick()
    org = next(n for n in v.nets if n["id"] == "org")
    assert _wait_for(lambda: len(asked) == 2 and not v._name_busy)
    assert v.say_name(org) == "none" and sent.ops("play") == []
    v.fetch_names()
    assert len(asked) == 2                                 # asked again only after ten minutes


def test_say_name_is_a_tick_of_its_own_and_the_name_plays_in_both_ears(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    monkeypatch.setattr(api, "get_voice_name_audio", lambda token, net, limit=0: b"RIFF" + b"\0" * 40)
    v._sock = object()
    v._tick()
    org = next(n for n in v.nets if n["id"] == "org")
    assert _wait_for(lambda: v._name_file(org).exists())
    v.set_active_options(pan="left")                      # the ear is for the talk, not for the name
    assert v.say_name(org) == "said" and sent.ops("play")[-1]["pan"] == "both"
    v.set_say(False)
    sent.clear()
    assert v.say_name(org) == "off" and sent.ops("play") == []
    assert v.status()["active"]["say"] is False
    v2, _, _ = make(tmp_path, monkeypatch)
    assert v2.p["say_names"] is False                      # kept between starts


def test_the_active_channel_has_an_ear_of_its_own_that_follows_it(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    v.set_net("org", pan="right")                         # Org's own ear
    assert v.active_net()["id"] == PARTY
    sent.clear()
    v.set_active_options(pan="left")                      # the talk in the active channel: left
    assert [(m["net"], m["pan"]) for m in sent.ops("volume")] == [(PARTY, "left")]
    sent.clear()
    v.step_active(1)                                       # Org becomes active: it moves left, the party goes back
    assert sorted((m["net"], m["pan"]) for m in sent.ops("volume")) == sorted([(PARTY, "both"), ("org", "left")])
    assert next(n for n in v.status()["nets"] if n["id"] == "org")["pan"] == "right"     # its own choice is kept
    sent.clear()
    v.set_active_options(pan="left")                      # the lit ear pressed again: back to the net's own
    assert v.p["active_pan"] is None and [(m["net"], m["pan"]) for m in sent.ops("volume")] == [("org", "right")]


def test_the_active_channel_can_be_switched_off_as_a_whole(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    v.p["bind"][voicenet.ACTIVE_TALK] = F10
    v.p["bind"][voicenet.ACTIVE_NEXT] = {"kind": "key", "label": "F11", "vk": 122}
    v.set_active_options(pan="left")
    sent.clear()
    v.set_active_options(on=False)
    m = sent.ops("bindings")[-1]
    assert m["map"] == {} and m["actions"] == {}         # the three buttons do nothing
    assert [(x["net"], x["pan"]) for x in sent.ops("volume")] == [(PARTY, "both")]       # back in its own ear
    st = v.status()
    assert st["active"]["on"] is False and st["active"]["net"] is None
    assert not any(n["active"] or n["can_active"] for n in st["nets"])
    assert v.step_active(1) is None and v.set_active("org") is False
    v.set_active_options(on=True)
    assert v.active_net()["id"] == PARTY and sent.ops("bindings")[-1]["map"] == {PARTY: [F10]}
    v2, _, _ = make(tmp_path, monkeypatch)
    v2.p["active_on"] = False
    assert v2.active_net() is None


def test_a_squadron_is_kept_by_its_name_and_every_other_net_by_its_kind(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    sq = {"id": SQ, "type": "squadron", "label": "Black Wolves"}
    assert v._name_file(sq) != v._name_file({**sq, "label": "Grey Wolves"})          # renamed: fetched again
    a = {"id": "party:1", "type": "party", "label": "Run"}
    assert v._name_file(a) == v._name_file({"id": "party:2", "type": "party", "label": "Other"})


def test_make_active_tells_the_window_too(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    told = []
    v._on_active = lambda net: told.append(net["id"])
    v.set_active("org")
    assert told == ["org"]


# ---------------------------------------------------------------- All squads (0.24.0)

SQ_A = "event_squad:aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
SQ_B = "event_squad:bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
SQ_C = "event_squad:cccccccc-cccc-cccc-cccc-cccccccccccc"
KEY_F8 = {"kind": "key", "vk": 0x77, "label": "F8"}


def all_squads(tmp_path, monkeypatch, refuse=()):
    nets = json.loads(json.dumps(NETS))
    # The lead sits in squad A themselves; B is a squad they are not in.
    nets["nets"].append({"id": SQ_A, "type": "event_squad", "label": "Ground", "sub": "Op", "optional": True, "can_talk": True, "version": "0.0.0"})
    nets["event_all"] = [
        {"event_id": "e1", "label": "All squads", "sub": "Op", "role": "event lead", "rooms": [SQ_A, SQ_B]},
        {"event_id": "e2", "label": "All squads", "sub": "Later op", "role": "co-host", "rooms": [SQ_C]},
    ]
    v, sent, tokens = make(tmp_path, monkeypatch, nets)
    plain = api.get_voice_token

    def token(tok, net):
        if net in refuse:
            raise api.ApiError(403, "You are not in this net", code="not_in_net")
        if net == SQ_B:
            tokens.append(net)
            return {"url": "wss://voice.example", "token": "jwt-send", "key": "a2V5", "version": "0.0.0", "can_talk": True, "send_only": True}
        return plain(tok, net)
    monkeypatch.setattr(api, "get_voice_token", token)
    return v, sent, tokens


def test_all_squads_joins_nothing_until_a_button_is_set(tmp_path, monkeypatch):
    v, sent, tokens = all_squads(tmp_path, monkeypatch)
    v._tick()
    assert SQ_B not in tokens and SQ_C not in tokens
    row = v.status()["event_all"]
    assert row["sub"] == "Op" and row["squads"] == 2 and row["binding"] is None and row["role"] == "event lead"
    assert v._ptt_rooms(voicenet.EVENT_ALL) == []


def test_all_squads_sends_to_every_squad_of_the_first_event_only(tmp_path, monkeypatch):
    v, sent, tokens = all_squads(tmp_path, monkeypatch)
    v.p["bind"][voicenet.EVENT_ALL] = KEY_F8
    v._tick()
    # A send-only place in the squad they are not in; their own squad is joined as a normal net; the later event is left alone.
    assert tokens.count(SQ_B) == 1 and SQ_C not in tokens
    assert v._ptt_rooms(voicenet.EVENT_ALL) == [SQ_A, SQ_B]
    v._send_bindings()
    m = sent.ops("bindings")[-1]["map"]
    assert KEY_F8 in m[SQ_A] and m[SQ_B] == [KEY_F8] and SQ_C not in m
    deck = [n for n in v.deck_payload()["nets"] if n["id"] == voicenet.EVENT_ALL]
    assert deck and deck[0]["type"] == "send" and deck[0]["label"] == "All squads"
    # The button taken away: the send-only place is left.
    v.unbind(voicenet.EVENT_ALL)
    v._tick()
    assert SQ_B in [x["net"] for x in sent.ops("leave")]


def test_all_squads_a_refused_squad_is_left_out_and_said(tmp_path, monkeypatch):
    v, sent, tokens = all_squads(tmp_path, monkeypatch, refuse=(SQ_B,))
    v.p["bind"][voicenet.EVENT_ALL] = KEY_F8
    v._tick()
    assert v._ptt_rooms(voicenet.EVENT_ALL) == [SQ_A]
    assert v.status()["event_all"]["error"] == "1 of 2 squads cannot be reached"
    assert v.error is None


def test_all_squads_button_clashes_like_any_other(tmp_path, monkeypatch):
    v, sent, tokens = all_squads(tmp_path, monkeypatch)
    v.p["bind"]["party"] = KEY_F8
    v.learn(voicenet.EVENT_ALL)
    v._on_engine({"op": "learned", "binding": dict(KEY_F8)})
    assert voicenet.EVENT_ALL not in v.p["bind"]
    assert v.clash_status() == {"button": "F8", "for": "All squads", "has": "Party"}


def test_an_update_does_not_hand_on_the_sdl_path(monkeypatch, tmp_path):
    """0.24.1: the exe started after an update must find its own SDL2.dll, not the old exe's."""
    from sevenhills_link import updater
    seen = {}
    monkeypatch.setenv("PYSDL2_DLL_PATH", r"C:\Temp\_MEI1\sdl2dll\dll")
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: seen.update(kw) or object())
    updater._start(tmp_path / "7HillsLink.exe", "--updated")
    assert "PYSDL2_DLL_PATH" not in seen["env"] and "PATH" in seen["env"]


def test_deck_active_key_talks_in_the_active_net(tmp_path, monkeypatch):
    """0.25.0: the Stream Deck's Active talk key, and its Previous and Next."""
    v, sent, tokens = make(tmp_path, monkeypatch)
    v._tick()
    first = v.active_net()["id"]
    assert v.deck_payload()["active"] == {"on": True, "net": first, "label": v.active_net()["label"]}
    v.deck_ptt(voicenet.DECK_ACTIVE, True)
    v.step_active(1)                                   # stepping while held does not move the press
    v.deck_ptt(voicenet.DECK_ACTIVE, False)
    assert [(m["net"], m["down"]) for m in sent.ops("ptt")] == [(first, True), (first, False)]
    assert v.active_net()["id"] != first
    v.set_active_options(False, None) if hasattr(v, "set_active_options") else v.p.__setitem__("active_on", False)
    assert v._ptt_rooms(voicenet.DECK_ACTIVE) == []


# ------------------------------------------------------------ ship sections and PINs (0.29.0)

SHIP = "ship:33333333-3333-3333-3333-333333333333"
GUN = "ship:44444444-4444-4444-4444-444444444444"
SQUAD = "event_squad:55555555-5555-5555-5555-555555555555"
SHIP_NETS = {"enabled": True, "url": "wss://voice.test", "nets": [
    {"id": SHIP, "type": "ship", "label": "Ship", "sub": "Idris", "optional": True, "can_talk": True, "version": "1.a"},
    {"id": GUN, "type": "ship", "label": "Gunnery", "sub": "Ship section · Idris", "optional": True, "can_talk": True, "version": "1.a",
     "section": "gunnery", "pin": True, "opt_in": True},
    {"id": SQUAD, "type": "event_squad", "label": "Bravo", "sub": "Op", "optional": True, "can_talk": True, "version": "2", "pin": True},
]}


def test_a_section_is_off_until_you_listen_and_is_kept_by_its_name(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch, SHIP_NETS)
    v._tick()
    assert sorted(m["net"] for m in sent.ops("join")) == sorted([SHIP, SQUAD])       # not the section
    rows = {n["id"]: n for n in v.status()["nets"]}
    assert rows[GUN]["on"] is False and rows[GUN]["opt_in"] is True and rows[GUN]["bind_key"] == "ship:gunnery"
    assert rows[SHIP]["pin"] is None and rows[GUN]["pin"] == "00000" and rows[SQUAD]["pin"] == "00000"
    v.set_net(GUN, on=True)
    v._tick()
    assert GUN in [m["net"] for m in sent.ops("join")]
    v2, _, _ = make(tmp_path, monkeypatch, SHIP_NETS)                                  # the next ship, the next start
    assert v2.p["listen"] == {"ship:gunnery": True}
    v.set_net(GUN, on=False)
    assert v.p["listen"] == {}


def test_a_pin_changes_the_key_on_this_pc_and_joins_the_net_again(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch, SHIP_NETS)
    v._tick()
    v.set_net(GUN, on=True)
    v._tick()
    first = next(m for m in sent.ops("join") if m["net"] == GUN)
    assert first["key"] == "a2V5" and first["version"] == "1.a"                       # 00000: the key as 7Net gave it
    assert v.set_pin(GUN, "48213") == {"ok": True}
    v._tick()
    again = [m for m in sent.ops("join") if m["net"] == GUN][-1]
    assert again["key"] == voicenet.pin_key("a2V5", "48213") != "a2V5"
    assert again["version"].startswith("1.a~") and "48213" not in json.dumps(again)
    n = len(sent.ops("join"))
    v._tick()
    assert len(sent.ops("join")) == n                                                  # joined once on that PIN
    assert v.set_pin(GUN, "00000") == {"ok": True} and v.p["pin"] == {}                # Reset
    v._tick()
    assert [m for m in sent.ops("join") if m["net"] == GUN][-1]["key"] == "a2V5"


def test_two_members_on_the_same_pin_get_the_same_key_and_another_pin_another(tmp_path, monkeypatch):
    assert voicenet.pin_key("a2V5", "12345") == voicenet.pin_key("a2V5", "12345")
    assert voicenet.pin_key("a2V5", "12345") != voicenet.pin_key("a2V5", "12346")
    assert voicenet.pin_key("a2V5", "12345") != voicenet.pin_key("b2V5", "12345")     # and it is this net's key
    assert len(base64.b64decode(voicenet.pin_key("a2V5", "12345"))) == 32


def test_a_pin_is_five_digits_and_only_for_nets_that_take_one(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch, SHIP_NETS)
    v._tick()
    for bad in ("1234", "123456", "12a45", "", None):
        assert v.set_pin(GUN, bad) == {"error": "A PIN is five digits."}
    assert v.set_pin(SHIP, "12345") == {"error": "This net takes no PIN."}
    assert v.set_pin(SQUAD, "90210") == {"ok": True} and v.p["pin"] == {"event_squad": "90210"}
    v._tick()
    assert [m for m in sent.ops("join") if m["net"] == SQUAD][-1]["key"] == voicenet.pin_key("a2V5", "90210")
    assert next(n for n in v.status()["nets"] if n["id"] == SQUAD)["pin"] == "90210"


def test_a_section_says_its_own_name(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch, SHIP_NETS)
    asked = []
    monkeypatch.setattr(api, "get_voice_name_audio", lambda token, net, limit=0: asked.append(net) or b"RIFF" + b"\0" * 40)
    v._sock = object()
    v._tick()
    v.set_net(GUN, on=True)
    v._tick()
    assert _wait_for(lambda: "gunnery" in asked)
    gun = next(n for n in v.nets if n["id"] == GUN)
    ship = next(n for n in v.nets if n["id"] == SHIP)
    assert v._name_file(gun) != v._name_file(ship)


def test_the_sections_are_listed_before_boarding_and_can_be_set_up_there(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch)                                     # no ship in 7Net's list
    v._tick()
    rows = {n["id"]: n for n in v.status()["nets"]}
    for key in ("gunnery", "engineering", "flight_deck", "leaders"):
        r = rows["ship:" + key]
        assert r["placeholder"] and r["state"] == "idle" and r["on"] is False and r["pin"] == "00000" and r["bind_key"] == "ship:" + key
    assert rows["ship"]["placeholder"] and rows["ship"]["pin"] is None
    n = len(sent.ops("join"))
    v.set_net("ship:gunnery", on=True, pan="left")
    assert v.set_pin("ship:gunnery", "48213") == {"ok": True}
    v._tick()
    assert len(sent.ops("join")) == n                                                 # a stand-in joins nothing
    assert v.p["listen"] == {"ship:gunnery": True} and v.p["pin"] == {"ship:gunnery": "48213"} and v.p["pan"]["ship:gunnery"] == "left"
    # Aboard: the real section finds what was set, and its stand-in is gone.
    v2, sent2, _ = make(tmp_path, monkeypatch, SHIP_NETS)
    v2._tick()
    rows = {n["id"]: n for n in v2.status()["nets"]}
    assert "ship:gunnery" not in rows and "ship" not in rows and "ship:leaders" in rows
    assert rows[GUN]["on"] is True and rows[GUN]["pin"] == "48213" and rows[GUN]["pan"] == "left"
    assert [m for m in sent2.ops("join") if m["net"] == GUN][-1]["key"] == voicenet.pin_key("a2V5", "48213")


def test_comms_keys_mute_and_step_the_level_with_sounds(tmp_path, monkeypatch):
    v, sent, _ = make(tmp_path, monkeypatch)
    changes = []
    v.on_comms = lambda: changes.append(v.comms_status())
    monkeypatch.setattr(v, "fetch_mute_sounds", lambda: None)
    v.p["bind"][voicenet.COMMS_MUTE] = {"kind": "key", "vk": 123, "label": "F12"}
    v.p["bind"][voicenet.COMMS_UP] = {"kind": "key", "vk": 107, "label": "Num +"}
    v._send_bindings()
    acts = sent.ops("bindings")[-1]["actions"]
    assert set(acts) == {"mute", "comms_up"}                       # only bound keys are read
    # A press of the Mute comms key: muted, a tone (no spoken sound here yet), noted with the key
    v._on_engine({"op": "action", "key": "mute"})
    assert v.deaf and sent.ops("deafen")[-1] == {"op": "deafen", "on": True}
    assert sent.ops("tone")[-1] == {"op": "tone", "kind": "mute"}
    assert changes[-1]["muted"] and changes[-1]["log"][0]["text"] == "Muted" and changes[-1]["log"][0]["from"] == "F12"
    # The spoken sound, once 7Net's is on this PC
    v.names_dir.mkdir(parents=True, exist_ok=True)
    (v.names_dir / "comms_unmuted.wav").write_bytes(b"RIFF")
    v.toggle_mute("Stream Deck")
    assert not v.deaf and sent.ops("play")[-1]["ui"] is True and sent.ops("play")[-1]["path"].endswith("comms_unmuted.wav")
    n = len(changes)
    v.set_mute(False, "this page")                                  # already unmuted: no sound, nothing noted
    assert len(changes) == n
    # Comms + and -: 10 at a time from 85, a tick that follows the level, saved
    v._on_engine({"op": "action", "key": "comms_up"})
    assert v.p["voices"] == 0.9 and sent.ops("tone")[-1] == {"op": "tone", "kind": "level", "level": 0.9 / 1.5}
    assert sent.ops("config")[-1]["voices"] == 0.9
    assert v.step_voices(-1) == 0.8 and v.step_voices(-1) == 0.7
    for _ in range(20):
        v.step_voices(1)
    assert v.p["voices"] == 1.5 and sent.ops("tone")[-1]["level"] == 1.0
    assert voicenet.VoiceNets(token=lambda: None, folder=tmp_path).p["voices"] == 1.5
    assert v.set_voices(0.33, "this page") == 0.33
    # Link always starts unmuted
    assert voicenet.VoiceNets(token=lambda: None, folder=tmp_path).deaf is False
    assert [k["key"] for k in v.status()["comms_keys"]] == [voicenet.COMMS_DOWN, voicenet.COMMS_UP, voicenet.COMMS_MUTE, voicenet.COMMS_MODE]


def test_engine_ui_tones_rise_with_the_level():
    np = pytest.importorskip("numpy")
    from sevenhills_link import voiceengine
    mute, unmute = voiceengine._ui_tone(np, "mute"), voiceengine._ui_tone(np, "unmute")
    assert mute and unmute and mute != unmute
    mid, top = voiceengine._ui_tone(np, "level", 0.5), voiceengine._ui_tone(np, "level", 1.0)
    assert len(top) > len(mid)                                   # twice at the end


def test_muted_sends_nothing_and_radio_sounds_are_two_switches(tmp_path, monkeypatch):
    from sevenhills_link import voiceengine
    # 0.30.2: Mute comms is silence both ways: no mic, not even in the release delay
    assert voiceengine._sends(True, False, True, 0.0, 0.15) is True
    assert voiceengine._sends(True, False, False, 0.1, 0.15) is True        # release delay
    assert voiceengine._sends(True, True, True, 0.0, 0.15) is False         # muted: nothing goes out
    assert voiceengine._sends(True, True, False, 0.1, 0.15) is False
    assert voiceengine._sends(False, False, True, 0.0, 0.15) is False
    v, sent, _ = make(tmp_path, monkeypatch)
    v._on_engine({"op": "muted_talk"})
    assert v.status()["muted_press_ago"] is not None and v.status()["muted_press_ago"] < 2
    assert v.status()["rx_click"] is True
    v.set_option("rx_click", False)
    assert sent.ops("config")[-1]["rx_click"] is False and sent.ops("config")[-1]["click"] is True
    assert voicenet.VoiceNets(token=lambda: None, folder=tmp_path).p["rx_click"] is False


def test_0_30_2_radio_sounds_off_turns_both_off(tmp_path):
    import json
    (tmp_path / "voice.json").write_text(json.dumps({"click": False}), encoding="utf-8")     # from 0.30.1
    v = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    assert v.p["click"] is False and v.p["rx_click"] is False
    (tmp_path / "voice.json").write_text(json.dumps({"click": True}), encoding="utf-8")
    assert voicenet.VoiceNets(token=lambda: None, folder=tmp_path).p["rx_click"] is True


# ---- Going live (0.31.0): voice starts off; Link or the game switches it on by itself

def test_voice_starts_off_and_the_start_choice_comes_from_how_it_was_left(tmp_path):
    v = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    assert v.p["on"] is False and v.p["on_start"] is True and v.p["with_game"] is True
    (tmp_path / "voice.json").write_text(json.dumps({"on": False}))
    left_off = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    assert left_off.p["on"] is False and left_off.p["on_start"] is False
    (tmp_path / "voice.json").write_text(json.dumps({"on": True, "on_start": False, "with_game": False}))
    chosen = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    assert chosen.p["on"] is False and chosen.p["on_start"] is False and chosen.p["with_game"] is False


def test_the_start_choices_are_settings_kept_on_this_pc(tmp_path):
    v = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    v.set_option("on_start", False)
    v.set_option("with_game", False)
    st = v.status()
    assert st["on_start"] is False and st["with_game"] is False
    again = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    assert again.p["on_start"] is False and again.p["with_game"] is False


def test_auto_on_switches_voice_on_once_and_says_why(tmp_path):
    v = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    assert v.auto_on("game") is True
    assert v.p["on"] is True and v.status()["auto_note"]["why"] == "game"
    assert v.auto_on("game") is False            # already on: nothing more
    v.set_on(False)                             # the member's own choice clears the note
    assert v.p["on"] is False and v.status()["auto_note"] is None


def test_do_not_disturb_leaves_voice_off_and_says_so(tmp_path):
    v = voicenet.VoiceNets(token=lambda: None, folder=tmp_path)
    v.note_dnd("dnd_game")
    assert v.p["on"] is False and v.status()["auto_note"]["why"] == "dnd_game"


def test_game_bindings_keep_the_button_reader_running_without_voice(tmp_path, monkeypatch):
    """0.39.1: Voice off, but a binding has a button: the engine runs for its buttons alone."""
    v, sent, tokens = make(tmp_path, monkeypatch)
    started, stopped = [], []
    monkeypatch.setattr(v, "_start_engine", lambda: started.append(1) or True)
    monkeypatch.setattr(v, "_stop_engine", lambda: stopped.append(1))
    v.p["on"] = False
    v._tick()
    assert stopped and not started                       # no bindings: as before, the engine stops
    stopped.clear()
    v.p["bind"]["game:abc1"] = {"kind": "joy", "label": "JS2 · Button 14"}
    v._tick()
    assert started and not stopped and tokens == []      # running, and no voice net was joined
    last = [m for m in sent if m.get("op") == "bindings"][-1]
    assert last["map"] == {} and list(last["holds"]) == ["game:abc1"]
    v.unbind("game:abc1")
    v._tick()
    assert stopped


def test_one_net_can_be_muted_for_you_and_stays_so(tmp_path, monkeypatch):
    """0.39.6: the speaker button on a row. The net plays at nothing, you stay in it, and it is
    remembered by net id; the other nets and the net's own volume are left alone."""
    v, sent, _ = make(tmp_path, monkeypatch)
    v._tick()
    v.set_net("org", volume=0.5)
    sent.clear()
    assert v.set_silenced("org", True, "Edge") is True
    assert sent.ops("volume")[-1] == {"op": "volume", "net": "org", "volume": 0.0, "pan": "both"}
    assert sent.ops("tone")[-1]["kind"] == "mute"
    assert not sent.ops("leave")
    nets = {n["id"]: n for n in v.status()["nets"]}
    assert nets["org"]["silenced"] is True and nets["org"]["on"] is True and nets["org"]["volume"] == 0.5
    assert nets["party:11111111-1111-1111-1111-111111111111"]["silenced"] is False
    assert {n["id"]: n["silenced"] for n in v.deck_payload()["nets"]}["org"] is True
    assert v.comms_log[0]["text"] == "Muted Org" and v.comms_log[0]["from"] == "Edge"
    # A volume change while muted is kept but not played.
    v.set_net("org", volume=0.8)
    assert sent.ops("volume")[-1]["volume"] == 0.0
    # Kept across a restart, and a rejoin plays it at nothing.
    again = voicenet.VoiceNets(token=lambda: "7hl_test", folder=tmp_path)
    assert again.p["silenced"] == {"org": True}
    # The other way round with no value; the net's own volume comes back.
    assert v.set_silenced("org") is False
    assert sent.ops("volume")[-1]["volume"] == 0.8 and sent.ops("tone")[-1]["kind"] == "unmute"
    assert v.set_silenced("nope", True) is None


# ---------------------------------------------------------------- Cockpit's talk panel (0.54.0)

def on_net(v, **nets):
    """The engine says how these rooms stand: net id -> its fields ("_" for ":")."""
    v._on_engine({"op": "state", "nets": {k: {"state": "connected", "me": False, "talking": [], "talking_ids": {}, **d} for k, d in nets.items()}})


def test_a_button_held_on_the_page_is_let_go_when_the_page_is_lost(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch)
    v._tick()
    sent.clear()
    v.page_ptt("org", True)
    v.page_ptt("org", True)                                       # said again every second
    v._expire_deck(time.time() + 1.0)
    assert [m["down"] for m in sent.ops("ptt")] == [True, True]
    v._expire_deck(time.time() + voicenet.DECK_HOLD_S + 0.1)      # the page is gone
    assert sent.ops("ptt")[-1] == {"op": "ptt", "net": "org", "down": False}
    sent.clear()
    v.page_ptt("org", True)
    v.release_deck()                                              # the Stream Deck's plugin went away: not this button
    assert [m["down"] for m in sent.ops("ptt")] == [True]
    v.page_ptt("org", False)
    assert sent.ops("ptt")[-1] == {"op": "ptt", "net": "org", "down": False}
    v.stop()


def test_a_player_is_joined_at_the_press_and_asked_for_once(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    v._tick()
    room = "direct:" + VEXA
    assert room not in tokens
    woken = []
    monkeypatch.setattr(v._wake, "set", lambda: woken.append(1))
    v.page_ptt("to:" + VEXA, True)
    assert sent.ops("ptt")[-1] == {"op": "ptt", "net": room, "down": True}      # the engine sends as soon as it is in
    for _ in range(5):
        v.page_ptt("to:" + VEXA, True)
    assert len(woken) == 1                                        # not a question to 7Net every second
    v._tick()
    assert tokens.count(room) == 1
    on_net(v, **{room: {"me": True}})
    assert v.page_payload()["sends"][VEXA] == {"state": "connected", "me": True, "error": None}
    v.page_ptt("to:" + VEXA, False)
    assert sent.ops("ptt")[-1] == {"op": "ptt", "net": room, "down": False}
    v._tick()
    assert room not in [m["net"] for m in sent.ops("leave")]      # joined a while longer, for the answer
    v.stop()


def test_a_player_7net_refuses_says_why_and_is_asked_about_at_the_next_press(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    v._tick()
    plain, asked = api.get_voice_token, []

    def refuse(tok, net):
        if net == "direct:" + VEXA:
            asked.append(net)
            raise api.ApiError(403, "They have Do not disturb on")
        return plain(tok, net)
    monkeypatch.setattr(api, "get_voice_token", refuse)
    v.page_ptt("to:" + VEXA, True)
    v._tick()
    v.page_ptt("to:" + VEXA, True)
    v._tick()
    assert len(asked) == 1
    assert v.page_payload()["sends"][VEXA] == {"state": None, "me": False, "error": "They have Do not disturb on"}
    v.page_ptt("to:" + VEXA, False)
    v.page_ptt("to:" + VEXA, True)
    assert VEXA not in v.send_errors
    v._tick()
    assert len(asked) == 2
    v.stop()


def test_all_squads_from_the_panel_needs_no_key(tmp_path, monkeypatch):
    v, sent, tokens = all_squads(tmp_path, monkeypatch)
    v._tick()
    assert SQ_B not in tokens and not v.panel_open()
    p = v.page_payload()
    assert p["event_all"] == {"event_id": "e1", "sub": "Op", "start_at": None, "squads": 2, "state": "connecting", "me": False, "error": None}
    assert voicenet.EVENT_ALL not in [n["id"] for n in p["nets"]]        # the Stream Deck still shows it only with a key
    v.page_people()                                               # the panel opens
    v._tick()
    assert tokens.count(SQ_B) == 1 and SQ_C not in tokens
    v._send_bindings()                                            # no key to hand to the engine
    assert SQ_B not in sent.ops("bindings")[-1]["map"]
    on_net(v, **{SQ_A: {"me": True}, SQ_B: {}})
    assert v.page_payload()["event_all"]["state"] == "connected"
    assert v.page_payload()["event_all"]["me"] is False           # your own squad alone is not all of them
    v.page_ptt(voicenet.EVENT_ALL, True)
    assert {m["net"] for m in sent.ops("ptt") if m["down"]} == {SQ_A, SQ_B}
    on_net(v, **{SQ_A: {"me": True}, SQ_B: {"me": True}})
    assert v.page_payload()["event_all"]["me"] is True
    v.page_ptt(voicenet.EVENT_ALL, False)
    v._panel_at -= voicenet.PANEL_S + 1                           # closed: what was joined for it is left
    v._tick()
    assert SQ_B in [m["net"] for m in sent.ops("leave")]
    v.stop()


def test_the_page_gets_the_event_of_a_channel_and_the_players(tmp_path, monkeypatch):
    v, sent, tokens = make_direct(tmp_path, monkeypatch)
    assert v.page_people() is None                                # not asked for yet: the page says so
    v._tick()
    people = {p["id"]: p for p in v.page_people()}
    assert ME not in people and people[VEXA]["name"] == "Vexa" and people[VEXA]["reachable"] is True
    assert set(people[VEXA]) == {"id", "name", "friend", "online", "lamp", "dnd", "reachable"}
    v.nets[0].update(event_id="e1", start_at="2026-12-25T20:00:00Z")
    got = v.page_payload()["nets"][0]
    assert (got["event_id"], got["start_at"]) == ("e1", "2026-12-25T20:00:00Z")
    assert "event_id" not in v.deck_payload()["nets"][0]          # the Stream Deck's picture is as it was
    v.stop()


def test_a_talk_key_pressed_while_muted_is_told_to_the_page_for_a_moment(tmp_path, monkeypatch):
    v, sent, tokens = make(tmp_path, monkeypatch)
    v._tick()
    assert v.page_payload()["refused"] is False
    v.set_mute(True)
    v._on_engine({"op": "muted_talk"})
    assert v.page_payload()["refused"] is True
    v._muted_press_at -= voicenet.REFUSED_S
    assert v.page_payload()["refused"] is False
    v._on_engine({"op": "muted_talk"})
    v.set_mute(False)
    assert v.page_payload()["refused"] is False                   # opened again: nothing to say
    v._on_engine({"op": "state", "mic_error": "Microphone: gone", "nets": {}})
    assert v.page_payload()["mic_error"] == "Microphone: gone"
    v.stop()
