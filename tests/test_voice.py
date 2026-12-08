"""The voice callouts' sound side (voice.py): what 7Net published, the member's choices, the
queue. 7Net is replaced by a made-up answer and nothing is played (the player is a stand-in)."""

import hashlib
import io
import math
import struct
import time
import wave

import pytest

from sevenhills_link import api, voice


def wav(seconds=0.2, freq=440, rate=24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(20000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(int(seconds * rate))))
    return buf.getvalue()


class FakePlayer:
    available = True

    def __init__(self):
        self.said = []

    def say(self, file, seconds, priority, now=None):
        self.said.append((file.name, priority))

    def clear(self):
        self.said.append(("clear", 0))

    def stop(self):
        pass


class Net:
    """A stand-in for 7Net: what is published, and each sound."""

    def __init__(self, monkeypatch):
        self.sounds = {"missile": wav(freq=500), "shields_down": wav(freq=600), "oxygen_low": wav(freq=700)}
        self.listed = ["missile", "shields_down", "oxygen_low"]
        self.fetched = []
        self.fail = None
        monkeypatch.setattr(api, "get_callouts", self.get_callouts)
        monkeypatch.setattr(api, "get_callout_audio", self.get_audio)

    FAMILY = {"missile": "missile", "shields_down": "shields", "oxygen_low": "air"}

    def get_callouts(self, token):
        if self.fail:
            raise self.fail
        fams = {"missile": ("Incoming missile", "flight"), "shields": ("Shields (SCM only)", "flight"), "air": ("Oxygen and air", "fps")}
        used = {self.FAMILY[k] for k in self.listed}
        return {
            "version": "v" + str(len(self.listed)),
            "families": [{"key": k, "label": v[0], "group": v[1]} for k, v in fams.items() if k in used],
            "callouts": [{"key": k, "family": self.FAMILY[k], "kind": "voice", "says": k.replace("_", " "), "params": {"repeat_s": 2},
                          "default_on": k == "missile", "hash": hashlib.sha256(self.sounds[k]).hexdigest()} for k in self.listed],
        }

    def get_audio(self, token, key, limit):
        self.fetched.append(key)
        return self.sounds[key]


def make(tmp_path, monkeypatch):
    net = Net(monkeypatch)
    player = FakePlayer()
    c = voice.Callouts(token=lambda: "7hl_x", folder=tmp_path / "co", player=player)
    return net, player, c


MISSILE = {"vehicle": {"state": {"name": "s", "class_name": "S", "annunciators": {"misl": "ANNUNCIATOR_STATE_MAJOR_ON"}}},
           "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "p"}}}
CALM = {"vehicle": {"state": {"name": "s", "class_name": "S", "annunciators": {"misl": "ANNUNCIATOR_STATE_NOMINAL"}}},
        "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "p"}}}


def test_off_until_turned_on_and_defaults_from_7net(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    c.sync(force=True)
    assert c.error is None and sorted(net.fetched) == ["missile", "oxygen_low", "shields_down"]
    assert c.on is False
    assert c.feed(CALM, [], 1.0) == [] and c.feed(MISSILE, [], 1.2) == []     # the main switch is off
    c.set(on=True)
    st = c.status()
    assert {f["key"]: f["on"] for f in st["families"]} == {"missile": True, "shields": False, "air": False}   # 7Net's defaults
    assert all(f["new"] for f in st["families"])
    c.feed(CALM, [], 2.0)
    assert c.feed(MISSILE, [], 2.2) == ["missile"]
    assert player.said[-1] == ("missile.wav", 100)
    c.seen()
    assert not any(f["new"] for f in c.status()["families"])


def test_member_choices_are_kept(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    c.sync(force=True)
    c.set(on=True, volume=0.5)
    c.set(family="missile", family_on=False)
    c.set(family="shields", family_on=True)
    assert set(c.engine.cfg) == {"shields_down"}
    again = voice.Callouts(token=lambda: None, folder=tmp_path / "co", player=FakePlayer())     # a restart, 7Net not reachable
    assert again.on and again.volume == 0.5 and set(again.engine.cfg) == {"shields_down"}
    assert again.engine.cfg["shields_down"] == {"repeat_s": 2}       # the rule's numbers come from 7Net


def test_only_changed_sounds_are_fetched_and_withdrawn_ones_go(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    c.sync(force=True)
    c.set(on=True)
    net.fetched.clear()
    c.sync(force=True)
    assert net.fetched == []                                          # nothing changed
    net.sounds["missile"] = wav(freq=900)                             # a new voice on 7Net
    net.listed = ["missile", "oxygen_low"]                            # shields_down withdrawn
    c.sync(force=True)
    assert net.fetched == ["missile"]
    assert (tmp_path / "co" / "missile.wav").read_bytes() == net.sounds["missile"]
    assert not (tmp_path / "co" / "shields_down.wav").exists()
    assert [f["key"] for f in c.status()["families"]] == ["missile", "air"]   # not shown at all
    c.set(family="shields", family_on=True)                           # not a family any more: ignored
    assert "shields_down" not in c.engine.cfg


def test_a_sound_that_does_not_match_its_hash_is_left_out(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    real = net.get_audio
    monkeypatch.setattr(api, "get_callout_audio", lambda t, k, l: b"RIFFjunk" if k == "missile" else real(t, k, l))
    c.sync(force=True)
    assert "missile" not in {x["key"] for x in c.published}
    assert not (tmp_path / "co" / "missile.wav").exists()


def test_7net_down_keeps_the_last_list(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    c.sync(force=True)
    net.fail = api.ApiError(0, "no network")
    c.sync(force=True)
    assert c.error == "no network" and len(c.published) == 3


def test_volume_scales_the_file(tmp_path):
    src, dst = tmp_path / "a.wav", tmp_path / "b.wav"
    src.write_bytes(wav())
    seconds = voice.scaled(src, dst, 0.5)
    assert abs(seconds - 0.2) < 0.01
    with wave.open(str(dst)) as w:
        frames = w.readframes(w.getnframes())
    peak = max(abs(v[0]) for v in struct.iter_unpack("<h", frames))
    assert 9900 <= peak <= 10000


def test_the_queue_plays_the_most_urgent_first_and_drops_old_ones(tmp_path):
    p = voice.Player()
    p._ws = None                       # never a real sound in the tests
    f = tmp_path / "x.wav"
    f.write_bytes(wav(0.05))
    now = time.time()
    p.say(tmp_path / "old.wav", 0.01, 50, now - 10)       # too old: dropped
    p.say(tmp_path / "low.wav", 0.01, 20, now)
    p.say(tmp_path / "high.wav", 0.01, 100, now)
    deadline = time.time() + 3
    while len(p.played) < 2 and time.time() < deadline:
        time.sleep(0.02)
    p.stop()
    names = [n.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] for n in p.played]
    assert "old.wav" not in names
    assert set(names) == {"high.wav", "low.wav"}


def test_waiting_callouts_are_ordered_by_urgency(tmp_path):
    p = voice.Player()
    p.stop()                           # the worker is gone: only the waiting list is looked at
    p._thread.join(2)
    now = time.time()
    for name, prio in (("a", 20), ("b", 100), ("c", 50), ("d", 80), ("e", 20), ("f", 20)):
        p.say(tmp_path / (name + ".wav"), 0.01, prio, now)
    assert [w[0] for w in p._waiting] == [100, 80, 50, 20]      # at most four wait, the most urgent first


def test_own_talk_sound_is_double_blip_in_single_blip_out():
    np = pytest.importorskip("numpy")
    from sevenhills_link import voiceengine as ve
    on = np.frombuffer(ve._talk_sound(np, True), dtype=np.int16)
    off = np.frombuffer(ve._talk_sound(np, False), dtype=np.int16)
    assert len(on) == int(ve.RATE * 0.035) * 2 + int(ve.RATE * 0.03)   # two blips and the gap between
    assert len(off) == int(ve.RATE * 0.09)
    assert abs(int(np.abs(on).max()) - int(32767 * ve.CLICK_GAIN)) <= 1
    gap = on[int(ve.RATE * 0.035):int(ve.RATE * 0.065)]
    assert not gap.any()


def test_say_key_says_a_published_callout_outside_the_telemetry_rules(tmp_path, monkeypatch):
    """The Dispatch request (0.21.0): said when 7Net published it and the member has it on."""
    net, player, c = make(tmp_path, monkeypatch)
    net.sounds["dispatch_request"] = wav(freq=800)
    net.listed.append("dispatch_request")
    net.FAMILY = {**net.FAMILY, "dispatch_request": "missile"}       # any family that is on by default
    c.sync(force=True)
    assert c.say_key("dispatch_request") is False                   # callouts are off
    c.set(on=True)
    assert c.say_key("dispatch_request", 89) is True
    assert player.said[-1] == ("dispatch_request.wav", 89)
    assert c.say_key("not_published") is False
    c.set(family="missile", family_on=False)
    assert c.say_key("dispatch_request") is False
    # A key the telemetry rules do not know leaves them working.
    c.set(family="missile", family_on=True)
    c.feed(CALM, [], 2.0)
    assert c.feed(MISSILE, [], 2.2) == ["missile"]
