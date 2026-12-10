"""Talking to the 7Net AI (aivoice.py, aitext.py) without 7Net, Azure Speech or sound devices:
cutting sentences, the talk key, asking, the count that is left, and what the voice engine is
told about the key."""

import time

from sevenhills_link import aiaudio, aitext, aivoice, api, voicenet


# ---------------------------------------------------------------- aitext

def test_take_sentences_cuts_finished_ones_only():
    done, rest = aitext.take_sentences("The Hyun has four pods. Each holds 8 SCU and")
    assert done == ["The Hyun has four pods."]
    assert rest == " Each holds 8 SCU and"
    done, rest = aitext.take_sentences(rest, final=True)
    assert done == ["Each holds 8 SCU and"] and rest == ""


def test_take_sentences_keeps_versions_initials_and_short_pieces_together():
    done, rest = aitext.take_sentences("It is on 4.10.3 now. ")
    assert done == ["It is on 4.10.3 now."]
    done, _ = aitext.take_sentences("The U.E.E. Navy flies it. ", final=True)
    assert done == ["The U.E.E. Navy flies it."]
    # "Yes." alone is too short to be a sound of its own: it joins the next sentence
    done, rest = aitext.take_sentences("Yes. It fits three size 3 guns. ")
    assert done == ["Yes. It fits three size 3 guns."] and rest.strip() == ""


def test_take_sentences_cuts_an_over_long_sentence():
    long = "word, " * 120
    done, _ = aitext.take_sentences(long + "end. ", final=True)
    assert len(done) > 1 and all(len(p) <= aitext.MAX_SPEAK_CHARS + 1 for p in done)


def test_for_speech_drops_marks_and_links():
    assert aitext.for_speech("**Mantis GT-220**: see [the Armory](https://x.y/z) or https://a.b") == "Mantis GT-220: see the Armory or"
    assert aitext.for_speech("| Gun | DPS |\n|---|---|\n| NDB-30 | 712 |") == "Gun, DPS, NDB-30, 712"
    assert aitext.for_speech("- one\n- two") == "one two"


def test_other_guesses_are_whole_questions_that_differ():
    stretches = [["What pods fit the attack Hyun", "What pods fit the Gatac Hyun"], ["on LIVE"]]
    assert aitext.other_guesses(stretches) == ["What pods fit the Gatac Hyun on LIVE"]
    assert aitext.other_guesses([["one reading"]]) == []
    assert aitext.clean_guesses(["Same  thing!", "x" * 900, 7], "same thing") == ["x" * aitext.GUESS_CHARS]


# ---------------------------------------------------------------- aivoice

class FakePlayer:
    def __init__(self):
        self.played, self.stops = [], 0

    def play(self, path):
        self.played.append(path)

    def stop(self):
        self.stops += 1

    def playing(self):
        return False


class FakeNets:
    def __init__(self):
        self.played, self.stops, self.playing, self.running = [], 0, False, True
        self.p = {"input": "Headset Mic", "output": "Headset", "bind": {}}
        self.learning = None

    def engine_alive(self):
        return self.can_play()

    def can_play(self):
        return self.running

    def play_ai(self, path):
        self.played.append(path)

    def stop_ai(self):
        self.stops += 1

    def ai_playing(self):
        return self.playing

    def ai_binding(self):
        return "Right Ctrl+T"


class FakeApi:
    ApiError = api.ApiError

    def __init__(self):
        self.status = {"ok": True, "configured": True, "language": "en", "speaks": True, "asked_last_day": 12,
                       "per_member_day": 40, "phrases": ["Gatac", "Hyun"]}
        self.status_error = None
        self.events = [{"type": "start", "log_id": 7}, {"type": "delta", "turn": 1, "text": "The Hyun has four pods. "},
                       {"type": "delta", "turn": 1, "text": "Each holds 8 SCU."}, {"type": "done"}]
        self.asked, self.spoken, self.first, self.tokens = [], [], [], 0
        self.turns = [{"id": 7, "created_at": "2026-12-09T20:00:00Z", "place": "link", "input": "spoken",
                       "question": "What pods fit the Hyun?", "answer": "The Hyun has four pods. Each holds 8 SCU.", "status": "done"}]

    def ai_status(self, token):
        if self.status_error:
            raise self.status_error
        return dict(self.status)

    def ai_speech_token(self, token):
        self.tokens += 1
        return {"token": "speech", "region": "swedencentral"}

    def ai_history(self, token, after=None):
        return {"turns": list(self.turns)}

    def ai_first_sound(self, token, log_id, ms):
        self.first.append((log_id, ms))
        return {"ok": True}

    def ai_ask(self, token, body):
        self.asked.append(body)
        yield from self.events

    def ai_speak(self, token, text, lang, first, log_id):
        self.spoken.append((text, lang, first, log_id))
        return b"RIFF" + b"\0" * 40


class FakeListener:
    made = []

    def __init__(self, token, region, language, phrases, on_interim, mic=None):
        self.args = (token, region, language, phrases)
        self.mic = mic
        self.parts, self.guesses, self.detected, self.error = [], [], None, None
        self.on_interim, self.started, self.stopped = on_interim, False, False
        FakeListener.made.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True
        self.parts = ["What pods fit the attack Hyun?"]
        self.guesses = [["What pods fit the attack Hyun?", "What pods fit the Gatac Hyun?"]]


def make(tmp_path, calls=None, nets=None, has_sdk=True):
    FakeListener.made = []
    calls, nets = calls or FakeApi(), nets or FakeNets()
    heard = []
    a = aivoice.AiVoice(token=lambda: "7hl_test", nets=nets, calls=calls, folder=tmp_path, listener=FakeListener,
                        on_heard=lambda: heard.append(1), has_sdk=lambda: has_sdk, player=FakePlayer())
    a.tick()
    return a, calls, nets, heard


def wait(cond, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_status_says_who_may_and_how_many_are_left(tmp_path):
    a, calls, nets, _ = make(tmp_path)
    s = a.status()
    assert s["allowed"] and s["left"] == 28 and s["total"] == 40 and s["binding"] == "Right Ctrl+T"
    calls.status_error = api.ApiError(403, "Your rank may not talk to the AI here yet", "voice_off")
    a._next_status = 0
    a.tick()
    s = a.status()
    assert not s["allowed"] and s["refused"] == "Your rank may not talk to the AI here yet" and s["left"] is None


def test_the_owner_has_no_limit(tmp_path):
    calls = FakeApi()
    calls.status["per_member_day"] = None
    a, *_ = make(tmp_path, calls)
    assert a.status()["left"] is None and a.status()["total"] is None


def test_hold_ask_release_speaks_the_answer_in_order(tmp_path):
    a, calls, nets, heard = make(tmp_path)
    a._press()
    assert a.phase == "listening" and FakeListener.made[0].started
    assert FakeListener.made[0].args == ("speech", "swedencentral", "en", ["Gatac", "Hyun"])
    assert FakeListener.made[0].mic == "Headset Mic"          # the microphone picked for the nets
    FakeListener.made[0].on_interim("What pods")
    assert a.status()["interim"] == "What pods"
    a._release()
    assert wait(lambda: a.phase == "idle")
    body = calls.asked[0]
    assert body["message"] == "What pods fit the attack Hyun?" and body["input"] == "spoken" and body["client"] == "link"
    assert body["guesses"] == ["What pods fit the Gatac Hyun?"] and body["talk_ms"] >= 0
    assert [s[0] for s in calls.spoken] == ["The Hyun has four pods.", "Each holds 8 SCU."]
    assert [s[2] for s in calls.spoken] == [True, False] and all(s[3] == 7 for s in calls.spoken)
    assert len(nets.played) == 2 and calls.first and calls.first[0][0] == 7
    assert heard == [1]
    s = a.status()
    assert s["live"] is None and s["turns"][0]["answer"].startswith("The Hyun")
    assert s["left"] == 27          # one fewer at once; 7Net's own count is read again afterwards


def test_a_typed_question_is_asked_and_counted(tmp_path):
    a, calls, nets, _ = make(tmp_path)
    calls.events = [{"type": "start", "log_id": 9}, {"type": "delta", "turn": 1, "text": "Working"}]   # never finishes cleanly
    assert a.ask_typed("   ") == "Type a question first."
    assert a.ask_typed("How many turrets?") is None
    assert wait(lambda: calls.asked and a.phase == "idle")
    assert calls.asked[0]["input"] == "typed" and calls.asked[0]["talk_ms"] is None


def test_retract_drops_what_was_written_before_a_tool_call(tmp_path):
    a, calls, nets, _ = make(tmp_path)
    calls.events = [{"type": "start", "log_id": 3}, {"type": "delta", "turn": 1, "text": "Let me check that for you. "},
                    {"type": "retract"}, {"type": "delta", "turn": 2, "text": "Eight manned turrets. "}, {"type": "done"}]
    a._ask("How many turrets?", typed=True, lang="en", released=time.monotonic())
    assert nets.stops >= 2          # once when asking, once at the retract
    assert calls.spoken[-1][0] == "Eight manned turrets."


def test_no_sound_when_the_member_turned_it_off(tmp_path):
    a, calls, nets, _ = make(tmp_path)
    a.set_sound(False)
    a._ask("Q one two three?", typed=True, lang="en", released=time.monotonic())
    assert calls.spoken == [] and nets.played == [] and a._player.played == []


def test_with_voice_off_the_answer_is_played_here(tmp_path):
    a, calls, nets, _ = make(tmp_path)
    nets.running = False                    # the voice engine is not running
    a._ask("Q one two three?", typed=True, lang="en", released=time.monotonic())
    assert len(calls.spoken) == 2 and nets.played == [] and len(a._player.played) == 2
    a.stop_answer()
    assert a._player.stops >= 1


def test_the_limit_stops_the_key_and_the_box(tmp_path):
    calls = FakeApi()
    calls.status["asked_last_day"] = 40
    a, calls, nets, _ = make(tmp_path, calls)
    empty = []
    a._on_empty = lambda: empty.append(1)
    a._press()
    assert a.phase == "idle" and "which is the limit" in a.error and not FakeListener.made
    assert empty == [1]                     # a tone of its own: in the game the tab is not seen
    assert "which is the limit" in a.ask_typed("One more?")


def test_without_the_speech_package_the_key_says_so(tmp_path):
    a, calls, nets, _ = make(tmp_path, has_sdk=False)
    a._press()
    assert a.phase == "idle" and "cannot listen" in a.error
    assert a.ask_typed("Typed still works?") is None


def test_nothing_heard_is_not_sent(tmp_path):
    a, calls, nets, _ = make(tmp_path)

    class Silent(FakeListener):
        def stop(self):
            self.stopped = True
    a._listener = Silent
    a._press()
    a._release()
    assert a.phase == "idle" and a.error.startswith("Did not catch that") and calls.asked == []


def test_cancel_throws_the_recording_away(tmp_path):
    a, calls, nets, _ = make(tmp_path)
    a._press()
    a.cancel()
    a._release()
    time.sleep(0.05)
    assert a.phase == "idle" and calls.asked == []


def test_an_error_from_7net_is_shown(tmp_path):
    a, calls, nets, _ = make(tmp_path)
    calls.events = [{"type": "start", "log_id": 5}, {"type": "error", "message": "The assistant failed"}]
    a._ask("Q one two three?", typed=True, lang="en", released=time.monotonic())
    assert a.error == "The assistant failed" and a.phase == "idle"


# ---------------------------------------------------------------- the key in voice.json and the engine

def test_the_ai_key_is_sent_to_the_engine_as_a_hold_and_cannot_clash(tmp_path, monkeypatch):
    v = voicenet.VoiceNets(token=lambda: "7hl_test", folder=tmp_path)
    sent = []
    monkeypatch.setattr(v, "_send", lambda msg: sent.append(msg))
    key = {"kind": "key", "vk": 0x54, "label": "T"}
    v.learn(voicenet.AI_TALK)
    v._on_engine({"op": "learned", "binding": key})
    assert v.ai_binding() == "T"
    assert [m for m in sent if m.get("op") == "bindings"][-1]["holds"] == {"ai": key}
    # the same button for something else is not set, and says what has it
    v.learn(voicenet.ACTIVE_TALK)
    v._on_engine({"op": "learned", "binding": dict(key)})
    assert v.learn_error == "T is already the talk button for the 7Net AI"
    # ...and asked about: keeping it leaves everything as it was
    assert v.clash_status()["button"] == "T" and v.clash_status()["has"] == "the 7Net AI"
    v.resolve_clash(False)
    assert v.clash_status() is None and v.learn_error is None and v.ai_binding() == "T"
    assert voicenet.ACTIVE_TALK not in v.p["bind"]
    # moving it takes it from the AI and gives it to the other
    v.learn(voicenet.ACTIVE_TALK)
    v._on_engine({"op": "learned", "binding": dict(key)})
    v.resolve_clash(True)
    assert v.ai_binding() is None and v.p["bind"][voicenet.ACTIVE_TALK]["label"] == "T"
    assert [m for m in sent if m.get("op") == "bindings"][-1]["holds"] == {}
    v.learn(voicenet.AI_TALK)
    v._on_engine({"op": "learned", "binding": dict(key)})
    v.resolve_clash(True)                       # and back again, for the rest of the test
    assert v.ai_binding() == "T" and voicenet.ACTIVE_TALK not in v.p["bind"]
    # press and release reach whoever listens
    seen = []
    v.on_ai_key = seen.append
    v._on_engine({"op": "hold", "key": "ai", "down": True})
    v._on_engine({"op": "hold", "key": "ai", "down": False})
    assert seen == [True, False]
    v.unbind(voicenet.AI_TALK)
    assert v.ai_binding() is None and [m for m in sent if m.get("op") == "bindings"][-1]["holds"] == {}


def test_the_mixer_queues_an_answer_without_dropping_it():
    from sevenhills_link import voiceengine
    m = voiceengine.Mixer()
    one = b"\1\0" * voiceengine.RATE          # a second each: more than the 400 ms a net may wait
    m.push("ai", "fx:__ai", one, keep=True)
    m.push("ai", "fx:__ai", one, keep=True)
    assert len(m._bufs["ai"]) == 2 * len(one) and m.busy("ai")
    m.drop("ai")
    assert not m.busy("ai")


# ---------------------------------------------------------------- aiaudio

class FakeSd:
    class default:
        device = (1, 2)

    def __init__(self):
        self.written = []

    def query_hostapis(self):
        return [{"name": "MME", "devices": [0], "default_input_device": 0, "default_output_device": -1},
                {"name": "Windows WASAPI", "devices": [1, 2, 3], "default_input_device": 1, "default_output_device": 2}]

    def query_devices(self):
        return [{"name": "Headset Mic", "max_input_channels": 2, "max_output_channels": 0},
                {"name": "Webcam", "max_input_channels": 1, "max_output_channels": 0},
                {"name": "Speakers", "max_input_channels": 0, "max_output_channels": 2},
                {"name": "Headset Mic", "max_input_channels": 1, "max_output_channels": 0, "default_samplerate": 48000}]

    def RawOutputStream(self, **kw):
        outer = self

        class Out:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def write(self, data):
                outer.written.append((kw["device"], kw["samplerate"], len(data)))
        return Out()


def test_find_device_takes_the_named_one_from_wasapi_else_the_default():
    sd = FakeSd()
    assert aiaudio.find_device("Headset Mic", "input", sd)[0] == 3      # the WASAPI one, as the engine lists it
    assert aiaudio.find_device("Gone", "input", sd)[0] == 1
    assert aiaudio.find_device(None, "output", sd)[0] == 2


def test_resample_keeps_the_length_in_time():
    import numpy as np
    one_second = np.zeros(48000, dtype=np.int16)
    assert len(aiaudio.resample(one_second, 48000, 16000)) == 16000
    assert aiaudio.resample(np.array([40000.0]), 16000, 16000)[0] == 32767


def test_player_plays_in_order_and_stop_drops_the_rest(tmp_path):
    import wave
    sd = FakeSd()
    paths = []
    for i in range(2):
        p = tmp_path / f"s{i}.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
            w.writeframes(b"\0\0" * 2400 * (i + 1))
        paths.append(str(p))
    pl = aiaudio.Player(output=lambda: "Speakers", sd=sd)
    for p in paths:
        pl.play(p)
    assert wait(lambda: not pl.playing())
    assert sum(n for _, _, n in sd.written) == 4800 + 9600 and all(d == 2 and r == 24000 for d, r, _ in sd.written)
    pl.stop()
    pl.play(paths[0])                      # a new answer after Stop plays again
    assert wait(lambda: not pl.playing())
    assert sum(n for _, _, n in sd.written) == 4800 + 9600 + 4800


def test_the_watcher_leaves_the_sticks_to_the_engine(monkeypatch):
    """With the engine connected the main program opens no stick at all (0.23.2)."""
    from sevenhills_link import pttinput
    made = []
    monkeypatch.setattr(pttinput, "Inputs", lambda: made.append(1))
    ai = aivoice.AiVoice.__new__(aivoice.AiVoice)
    waits = iter([False, False, True])

    class Stop:
        def wait(self, _s):
            return next(waits, True)

    ai._stop = Stop()
    ai._nets = type("N", (), {"engine_alive": lambda self: True, "learning": "ai:talk", "p": {"bind": {}}})()
    ai._watch_key()
    assert made == []


def test_deck_ai_key_is_let_go_when_the_deck_stops_repeating(monkeypatch):
    """0.25.0: the AI key on the Stream Deck; a lost key-up never leaves the microphone open."""
    import threading
    ai = aivoice.AiVoice.__new__(aivoice.AiVoice)
    ai._lock, ai._deck_at, ai._deck_watch = threading.Lock(), None, object()
    keys = []
    ai.key = lambda down: keys.append(down)
    ai.deck_key(True); ai.deck_key(True); ai.deck_key(False)
    assert keys == [True, False]
    ai.deck_key(True)
    ai._deck_at -= aivoice.DECK_HOLD_S + 1
    waits = iter([False, True])
    ai._stop = type("S", (), {"wait": lambda self, _s: next(waits, True)})()
    ai._watch_deck()
    assert keys == [True, False, True, False] and ai._deck_at is None
