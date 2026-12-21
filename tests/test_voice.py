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
    can_loop = True

    def __init__(self):
        self.said = []
        self.loops = []
        self.looping = None

    def say(self, file, seconds, priority, now=None):
        self.said.append((file.name, priority))

    def set_loop(self, file, now=None):
        name = file.name if file else None
        if name != self.looping:
            self.loops.append(name)
        self.looping = name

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


# --------------------------------------------------------------- 0.32.0: two layers

def loop_net(net):
    """7Net with the missile and lock tones published as loops, and the ship sizes."""
    net.sounds.update({"missile_loop": wav(0.1, 1600), "lock_loop": wav(0.7, 850), "weapon_inop": wav(0.3, 300)})
    net.FAMILY = {**net.FAMILY, "missile_loop": "missile", "lock_loop": "missile", "weapon_inop": "weapons"}
    net.listed = ["missile", "missile_loop", "lock_loop", "weapon_inop"]
    real = net.get_callouts

    def listing(token):
        out = real(token)
        for c in out["callouts"]:
            if c["key"].endswith("_loop"):
                c["kind"] = "tone"
            c["default_on"] = True
        out["families"].append({"key": "weapons", "label": "Weapons out of action", "group": "flight"})
        out["ships"] = {"anvl_lightning_f8c": "small"}
        return out
    net.get_callouts = listing
    import sevenhills_link.api as a
    a.get_callouts = listing


def lit(state, weapons=None):
    f = {"vehicle": {"state": {"name": "s", "class_name": "S", "annunciators": {"misl": "ANNUNCIATOR_STATE_" + state}}},
         "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "p"}}}
    if weapons is not None:
        f["weapons"] = {"weapons": weapons}
    return f


def test_the_missile_tone_loops_under_the_voice_and_stops_when_it_is_over(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    loop_net(net)
    c.sync(force=True)
    c.set(on=True)
    assert c.ships == {"anvl_lightning_f8c": "small"} and c.engine.ships == {"anvl_lightning_f8c": "small"}
    c.feed(lit("NOMINAL"), [], 1.0)
    c.feed(lit("MAJOR_ON"), [], 1.2)
    assert player.looping == "missile_loop.wav" and ("missile.wav", 100) in player.said
    for i in range(10):
        c.feed(lit("MAJOR_ON"), [], 1.4 + i * 0.2)
    assert [s for s in player.said if s[0] == "missile.wav"] == [("missile.wav", 100)]   # said once, the tone carries it
    c.feed(lit("NOMINAL"), [], 4.0)
    assert player.looping is None
    c.feed(lit("MAJOR_ON"), [], 4.2)
    c.feed(None, [], 4.4)                                           # the game stopped sending
    assert player.looping is None
    c.feed(lit("MAJOR_ON"), [], 4.6)
    c.set(on=False)
    assert ("clear", 0) in player.said


def test_without_a_mixer_the_tone_plays_once(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    player.can_loop = False
    loop_net(net)
    c.sync(force=True)
    c.set(on=True)
    c.feed(lit("NOMINAL"), [], 1.0)
    for i in range(10):
        c.feed(lit("MAJOR_ON"), [], 1.2 + i * 0.2)
    assert [s[0] for s in player.said].count("missile_loop.wav") == 1 and player.loops == []


def test_tones_have_their_own_volume(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    loop_net(net)
    c.sync(force=True)
    c.set(volume=1.0, tone_volume=0.25)

    def peak(key):
        with wave.open(str(tmp_path / "co" / "play" / f"{key}.wav"), "rb") as w:
            a = struct.unpack("<%dh" % w.getnframes(), w.readframes(w.getnframes()))
        return max(abs(x) for x in a)
    assert peak("missile") > 3 * peak("missile_loop")
    assert voice.Callouts(token=lambda: None, folder=tmp_path / "co", player=FakePlayer()).tone_volume == 0.25


def test_a_lost_gun_is_named_with_7nets_sound_for_it(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    loop_net(net)
    asked = []

    def weapon_audio(token, cls, limit):
        asked.append(cls)
        if cls != "BEHR_LaserCannon_S4":
            raise api.ApiError(404, "Not Found")
        return wav(0.5, 900)
    monkeypatch.setattr(api, "get_callout_weapon_audio", weapon_audio)
    c.sync(force=True)
    c.set(on=True)
    guns = [{"name": "BEHR_LaserCannon_S4_12057", "is_powered": True, "ready_to_fire": True},
            {"name": "KLWE_LaserRepeater_S2_88", "is_powered": True, "ready_to_fire": True}]
    c.feed(lit("NOMINAL", guns), [], 1.0)
    for _ in range(50):                                             # the background fetch
        if not c._weapon_busy and asked:
            break
        time.sleep(0.02)
    assert sorted(asked) == ["BEHR_LaserCannon_S4", "KLWE_LaserRepeater_S2"]
    t = 1.2
    for _ in range(30):
        c.feed(lit("NOMINAL", [{**guns[0], "ready_to_fire": False}, guns[1]]), [], t)
        t += 0.2
    assert ("weapon_BEHR_LaserCannon_S4.wav", 50) in player.said
    c.feed(lit("NOMINAL", guns), [], t)
    assert len(asked) == 2                                          # not asked again within the hour


def test_the_mixer_loops_a_sound_under_the_rest():
    np = pytest.importorskip("numpy")
    from sevenhills_link.voiceengine import Mixer
    m = Mixer()
    tone = np.array([1000, -1000, 500], dtype=np.int16).tobytes()
    m.set_loop("warn", "callouts", tone)
    a = m.pull(7)
    assert list(a) == [1000, -1000, 500, 1000, -1000, 500, 1000]
    m.set_loop("warn", "callouts", tone)                            # the same tone again: keeps its place
    assert list(m.pull(2)) == [-1000, 500]
    m.push("callout", "callouts", np.array([100, 100], dtype=np.int16).tobytes(), replace=True)
    assert list(m.pull(3)) == [1100, -900, 500]                     # the voice over the tone
    assert m.busy("warn")
    m.set_loop("warn", "callouts", None)
    assert list(m.pull(2)) == [0, 0] and not m.busy("warn")


class FakeOut:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def can_play(self):
        return self.ok

    def play_sound(self, file):
        self.calls.append(("play", file))

    def stop_sound(self):
        self.calls.append(("stop",))

    def loop_sound(self, file):
        self.calls.append(("loop", file))

    def importable(self):
        return True

    def close_if_idle(self, looping):
        pass

    def close(self):
        pass


def test_the_loop_moves_to_the_voice_engine_when_voice_comes_on(tmp_path):
    local, route = FakeOut(), FakeOut(ok=False)
    p = voice.Player(local=local)
    p.route = route
    try:
        p.set_loop(tmp_path / "missile_loop.wav", now=1.0)
        assert local.calls == [("loop", str(tmp_path / "missile_loop.wav"))]
        p.set_loop(tmp_path / "missile_loop.wav", now=1.2)          # same tone, same output: nothing sent
        assert len(local.calls) == 1
        route.ok = True                                              # voice comes on
        p.set_loop(tmp_path / "missile_loop.wav", now=1.4)
        assert local.calls[-1] == ("loop", None) and route.calls == [("loop", str(tmp_path / "missile_loop.wav"))]
        p.set_loop(None, now=1.6)
        assert route.calls[-1] == ("loop", None)
        assert p.available and p.can_loop
    finally:
        p.stop()


def test_asking_whether_sound_can_play_opens_no_device():
    local = FakeOut()
    p = voice.Player(local=local)
    try:
        assert p.available
        assert local.calls == []
    finally:
        p.stop()


def test_a_voice_pack_is_fetched_and_kept(tmp_path, monkeypatch):
    """0.44.0: the member picks who speaks. 7Net answers with that voice's sounds."""
    net, player, c = make(tmp_path, monkeypatch)
    plain, asked = net.get_callouts, []

    def listing(token, pack=""):
        asked.append(pack)
        net.sounds["missile"] = wav(freq=900 if pack == "fun" else 500)
        return {**plain(token), "packs": [{"key": "serious", "label": "Serious"}, {"key": "fun", "label": "Fun"}]}
    monkeypatch.setattr(api, "get_callouts", listing)
    monkeypatch.setattr(api, "get_callout_audio", lambda t, k, l, pack="": net.get_audio(t, k, l))
    c.sync(force=True)
    assert c.status()["pack"] == "" and [p["key"] for p in c.status()["packs"]] == ["serious", "fun"]
    c.set(pack="nope")
    assert c.pack == ""
    net.fetched.clear()
    c.set(pack="fun")
    c.sync(force=True)
    assert asked == ["", "fun"] and net.fetched == ["missile"]            # only the lines that sound different
    again = voice.Callouts(token=lambda: None, folder=tmp_path / "co", player=FakePlayer())
    assert again.status()["pack"] == "fun"


def test_a_sync_that_stopped_half_way_goes_on(tmp_path, monkeypatch):
    """0.44.0: 7Net says stop in the middle: what was fetched is not fetched again."""
    net, player, c = make(tmp_path, monkeypatch)
    real = net.get_audio

    def busy(token, key, limit):
        if len(net.fetched) >= 2:
            raise api.ApiError(429, "Too many requests")
        return real(token, key, limit)
    monkeypatch.setattr(api, "get_callout_audio", busy)
    c.sync(force=True)
    assert c.error and len(net.fetched) == 2 and c.published == []
    monkeypatch.setattr(api, "get_callout_audio", real)
    c.sync(force=True)
    assert c.error is None and len(net.fetched) == 3 and len(c.published) == 3
