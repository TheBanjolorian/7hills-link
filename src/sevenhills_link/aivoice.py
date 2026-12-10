"""Talk to the 7Net AI from the game (0.23.0).

Hold the AI talk key, ask, let go: the question goes to 7Net with this PC's key and the short
answer is read aloud in the headphones, one sentence at a time, while it is still being
written. The same can be typed on the AI tab. 7Net decides who may (www.7hills.space/admin/ai-bot,
tab Voice, place "7Hills Link"), how long answers are, the voice, and how many questions a
member may ask in 24 hours; this module shows the count that is left.

How it fits together:

  the key        one more talk button in voice.json ("ai:talk"), read by the voice engine with the
                 other talk buttons (keyboard, mouse side buttons, sticks). The engine reports
                 press and release; nothing is recorded while the key is up.
  listening      Azure Speech, streamed from the microphone picked on the Voice tab (else the
                 Windows default one) with a ten-minute token from 7Net (the Speech key never
                 leaves 7Net). The recognizer is given
                 7Net's list of game terms and ship names, and its other guesses for what was
                 said go to 7Net with the question.
  the answer     7Net's /api/assistant/voice/ask streams the text; each finished sentence is
                 fetched as a WAV from /speak and queued in the voice engine, which plays it at
                 the callouts' volume.
  without Voice  with Voice off the engine is not running: this module then reads the talk key
                 itself (pttinput.py, as the engine does) and plays the answer itself
                 (aiaudio.py), on the headphones picked on the Voice tab.
  the list       the member's own questions of the last 24 hours from every place (phone, web),
                 read from 7Net while the AI tab is open. Nothing is stored on this PC but the
                 sentences being played, which are deleted afterwards.

7Net already knows the member's ship and seat from the telemetry this client sends, so "my
ship" needs no name. Nothing here presses anything in the game.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import queue
import threading
import time
from pathlib import Path

from . import aiaudio, api
from .aitext import for_speech, other_guesses, take_sentences
from .paths import data_dir

DECK_HOLD_S = 2.5          # a Stream Deck key is repeated every second; let go when it stops (as voicenet)

log = logging.getLogger(__name__)

STATUS_S = 300.0        # may I, the limit and the phrase list again every five minutes
HISTORY_OPEN_S = 5.0    # the list while the AI tab is open
TOKEN_S = 8 * 60        # a speech token is good for ten minutes
MAX_TURNS = 40
MAX_QUESTION = 2000
PHASES = ("idle", "listening", "hearing", "thinking", "speaking")


def sdk_available() -> bool:
    """The Azure Speech package is in this build."""
    try:
        return importlib.util.find_spec("azure.cognitiveservices.speech") is not None
    except (ImportError, ValueError):
        return False


class Listener:
    """One stretch of listening: the microphone to Azure Speech until stop().

    `language`: "en", "sv" or "auto" (English or Swedish, whichever is spoken)."""

    def __init__(self, token: str, region: str, language: str, phrases: list[str], on_interim, mic: str | None = None) -> None:
        import azure.cognitiveservices.speech as sdk
        self._sdk = sdk
        self._feed = None
        self._push = None
        self.parts: list[str] = []
        self.guesses: list[list[str]] = []
        self.detected: str | None = None
        self.error: str | None = None
        self._on_interim = on_interim
        cfg = sdk.SpeechConfig(auth_token=token, region=region)
        # The microphone picked for the nets, fed to the recognizer; if that cannot be opened,
        # the recognizer opens the Windows default microphone itself.
        try:
            fmt = sdk.audio.AudioStreamFormat(samples_per_second=aiaudio.MIC_RATE, bits_per_sample=16, channels=1)
            self._push = sdk.audio.PushAudioInputStream(stream_format=fmt)
            self._feed = aiaudio.MicFeed(mic, self._push.write)
            audio = sdk.audio.AudioConfig(stream=self._push)
        except Exception as e:  # noqa: BLE001
            log.warning("ai voice: the picked microphone could not be opened, using the default one: %s", e)
            self._feed = self._push = None
            audio = sdk.audio.AudioConfig(use_default_microphone=True)
        self._auto = language == "auto"
        if self._auto:
            detect = sdk.languageconfig.AutoDetectSourceLanguageConfig(languages=["en-US", "sv-SE"])
            self._rec = sdk.SpeechRecognizer(speech_config=cfg, auto_detect_source_language_config=detect, audio_config=audio)
        else:
            cfg.speech_recognition_language = "sv-SE" if language == "sv" else "en-US"
            # Detailed output carries the recognizer's other guesses (NBest) beside the best one.
            cfg.output_format = sdk.OutputFormat.Detailed
            self._rec = sdk.SpeechRecognizer(speech_config=cfg, audio_config=audio)
        if phrases:
            grammar = sdk.PhraseListGrammar.from_recognizer(self._rec)
            for p in phrases:
                grammar.addPhrase(p)
        self._rec.recognizing.connect(self._recognizing)
        self._rec.recognized.connect(self._recognized)
        self._rec.canceled.connect(self._canceled)

    def _recognizing(self, evt) -> None:
        self._on_interim(" ".join(self.parts + [evt.result.text or ""]).strip())

    def _recognized(self, evt) -> None:
        r = evt.result
        if r.reason != self._sdk.ResultReason.RecognizedSpeech or not r.text:
            return
        self.parts.append(r.text)
        heard = [r.text]
        try:
            nbest = json.loads(r.json or "{}").get("NBest")
            if isinstance(nbest, list):
                shown = [str(n.get("Display") or "").strip() for n in nbest if isinstance(n, dict)]
                heard += [t for t in shown if t and t != r.text]
        except (ValueError, AttributeError):
            pass
        self.guesses.append(heard[:4])
        if self._auto:
            try:
                self.detected = self._sdk.AutoDetectSourceLanguageResult(r).language
            except Exception:  # noqa: BLE001
                pass
        self._on_interim(" ".join(self.parts))

    def _canceled(self, evt) -> None:
        try:
            if evt.cancellation_details.reason == self._sdk.CancellationReason.Error:
                self.error = str(evt.cancellation_details.error_details or "unknown error")[:200]
        except Exception:  # noqa: BLE001
            self.error = "listening stopped"

    def start(self) -> None:
        self._rec.start_continuous_recognition_async().get()

    def stop(self) -> None:
        """Returns when the last words have arrived."""
        try:
            if self._feed is not None:
                self._feed.close()
                self._push.close()
            self._rec.stop_continuous_recognition_async().get()
        finally:
            self._rec = self._feed = self._push = None


class AiVoice:
    def __init__(self, token=lambda: None, nets=None, calls=api, folder: Path | None = None,
                 listener=Listener, on_heard=lambda: None, has_sdk=sdk_available, player=None,
                 on_empty=lambda: None) -> None:
        self._token = token
        self._nets = nets                   # voicenet.VoiceNets: the talk key and the headphones
        self._api = calls
        self._listener = listener
        self._on_heard = on_heard           # a short tone: the question was taken
        self._on_empty = on_empty           # two low notes: no questions left, nothing was sent
        self._has_sdk = has_sdk
        # The answer's sound when the voice engine is not running (Voice off).
        self._player = player or aiaudio.Player(output=lambda: (getattr(self._nets, "p", None) or {}).get("output"))
        self._watch: threading.Thread | None = None
        self.dir = (folder or data_dir()) / "ai-voice"
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self.settings: dict | None = None   # 7Net's answer to "may I", None until it said yes
        self.refused: str | None = None
        self.phase = "idle"
        self.interim = ""
        self.live: dict | None = None       # {"question", "answer", "typed"} while an answer is written
        self.turns: list[dict] = []
        self.error: str | None = None
        self.sound = True                   # read answers aloud; the member's choice (prefs)
        self.open = False                   # the AI tab is showing
        self._asked_here = 0                # questions since the count was last read from 7Net
        self._next_status = 0.0
        self._next_history = 0.0
        self._speech: tuple[str, str, float] | None = None
        self._run = 0                       # one question and its answer; a new one or Stop bumps it
        self._talk: dict | None = None      # {"listener", "pressed", "released"}
        self._deck_at: float | None = None  # the Stream Deck's AI key is held: when it was last repeated
        self._deck_watch: threading.Thread | None = None
        self._files = 0

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._thread is None:
            self._sweep()
            self._thread = threading.Thread(target=self._loop, name="ai-voice", daemon=True)
            self._thread.start()
            self._watch = threading.Thread(target=self._watch_key, name="ai-keys", daemon=True)
            self._watch.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self.stop_answer()

    def wake(self) -> None:
        """The PC was linked or unlinked: ask 7Net again."""
        self._next_status = 0.0
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:      # a bad answer must not end the thread
                log.exception("ai voice")
            self._wake.wait(1.0)
            self._wake.clear()

    def _sweep(self) -> None:
        """Sentences left from an earlier run."""
        try:
            for f in self.dir.glob("*.wav"):
                f.unlink(missing_ok=True)
        except OSError:
            pass

    def tick(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        token = self._token()
        if not token:
            with self._lock:
                self.settings, self.refused, self.turns = None, None, []
            return
        if now >= self._next_status:
            self._next_status = now + STATUS_S
            self._read_status(token)
        if self.settings and self.open and self.phase in ("idle", "speaking") and now >= self._next_history:
            self._next_history = now + HISTORY_OPEN_S
            self._read_history(token)

    def _read_status(self, token: str) -> None:
        try:
            s = self._api.ai_status(token)
        except api.ApiError as e:
            with self._lock:
                if e.status == 403:
                    self.settings, self.refused = None, e.message
                elif e.status in (400, 404):
                    self.settings, self.refused = None, "7Net does not offer this yet"
                # Not reached, or busy: keep what was known and try again sooner.
                else:
                    self._next_status = time.monotonic() + 30.0
            return
        with self._lock:
            self.settings, self.refused, self._asked_here = s, None, 0

    def _read_history(self, token: str) -> None:
        try:
            fresh = self._api.ai_history(token).get("turns") or []
        except api.ApiError:
            return
        with self._lock:
            self.turns = [t for t in fresh if isinstance(t, dict)][-MAX_TURNS:]

    # ------------------------------------------------------------ choices
    def set_open(self, on: bool) -> None:
        self.open = bool(on)
        if on:
            self._next_history = 0.0
            self._wake.set()

    def set_sound(self, on: bool) -> None:
        self.sound = bool(on)
        if not on:
            self._hush()

    # ------------------------------------------------------------ the headphones
    def _engine(self) -> bool:
        """The voice engine is running: it reads the key and plays the answer."""
        return bool(self._nets and self._nets.can_play())

    def _hush(self) -> None:
        if self._nets:
            self._nets.stop_ai()
        self._player.stop()

    def _play(self, path: str) -> None:
        if self._engine():
            self._nets.play_ai(path)
        else:
            self._player.play(path)

    def _playing(self) -> bool:
        return bool(self._nets and self._nets.ai_playing()) or self._player.playing()

    # ------------------------------------------------------------ the talk key without the engine
    def _watch_key(self) -> None:
        """With Voice off nobody reads the talk buttons: read the AI's one here, and learn it here.

        The sticks are opened only while this loop needs them and given back as soon as the voice
        engine is connected (0.23.2). In 0.23.0 they were opened at start and kept, so two
        processes held every stick; with Voice on a stick button could then not be set for the AI.
        """
        from .voicenet import AI_TALK
        try:
            from .pttinput import Inputs, Learner
        except Exception as e:  # noqa: BLE001
            log.info("ai voice: the talk key is read by the voice engine only: %s", e)
            return
        inputs = None
        learner = None
        down = False

        def let_go():
            nonlocal inputs, learner, down
            if inputs is not None:
                inputs.close()
                log.info("ai voice: the sticks are left to the voice engine")
            inputs, learner, down = None, None, False

        while not self._stop.wait(0.03):
            nets = self._nets
            # Connected is enough: the engine reads the buttons also when its sound output failed.
            if nets is None or nets.engine_alive():
                let_go()
                self._stop.wait(0.5)
                continue
            learning = nets.learning == AI_TALK
            binding = nets.p["bind"].get(AI_TALK)
            if not learning and not isinstance(binding, dict):
                let_go()
                self._stop.wait(0.5)
                continue
            try:
                if inputs is None:
                    inputs = Inputs()
                    seen = inputs.devices()
                    log.info("ai voice: reading the talk key here (Voice is off): %d stick(s) through %s%s",
                             len(seen), "SDL" if inputs.sdl else "winmm",
                             "; SDL: " + inputs.sdl_error if inputs.sdl_error else "")
                inputs.tick()
                if learning:
                    learner = learner or Learner(inputs)
                    got = learner.poll()
                    if got is not None:
                        learner = None
                        nets._on_engine({"op": "learned", "binding": None if got.get("kind") == "cancel" else got})
                    continue
                learner = None
                held = inputs.held(binding)
                if held != down:
                    down = held
                    self.key(down)
            except Exception as e:  # noqa: BLE001
                log.warning("ai voice: reading the talk key: %s", e)
                self._stop.wait(2.0)

    def left(self) -> tuple[int | None, int | None]:
        """(questions left in the 24 hours, the limit); None, None when there is no limit."""
        s = self.settings or {}
        total, asked = s.get("per_member_day"), s.get("asked_last_day")
        if not isinstance(total, int) or total <= 0 or not isinstance(asked, int):
            return None, None
        return max(0, total - asked - self._asked_here), total

    def _lang(self, detected: str | None = None) -> str:
        pick = (self.settings or {}).get("language") or "en"
        if pick == "auto":
            return "sv" if str(detected or "").lower().startswith("sv") else "en"
        return "sv" if pick == "sv" else "en"

    def _fail(self, message: str) -> None:
        with self._lock:
            self.error, self.phase, self.interim, self.live = message, "idle", "", None

    # ------------------------------------------------------------ the talk key
    def deck_key(self, down: bool) -> None:
        """The AI key on the Stream Deck (deckfeed.py, 0.25.0). The plugin repeats the press every
        second while the key is held; one that is not repeated for DECK_HOLD_S is let go here, so a
        closed plugin or a lost key-up never leaves the microphone open."""
        with self._lock:
            was = self._deck_at is not None
            self._deck_at = time.monotonic() if down else None
            if down and self._deck_watch is None:
                self._deck_watch = threading.Thread(target=self._watch_deck, name="ai-deck", daemon=True)
                self._deck_watch.start()
        if bool(down) != was:
            self.key(bool(down))

    def _watch_deck(self) -> None:
        while not self._stop.wait(0.5):
            with self._lock:
                gone = self._deck_at is not None and time.monotonic() - self._deck_at > DECK_HOLD_S
                if gone:
                    self._deck_at = None
            if gone:
                self.key(False)

    def deck_status(self) -> dict:
        """For the Stream Deck's AI key: may they talk to it here, what it does now, questions left."""
        left, total = self.left()
        return {"allowed": bool(self.settings), "can_listen": self._has_sdk(), "phase": self.phase,
                "left": left, "total": total, "error": self.error or self.refused or None}

    def key(self, down: bool) -> None:
        """The AI talk key went down or up (from the voice engine)."""
        threading.Thread(target=self._press if down else self._release, name="ai-key", daemon=True).start()

    def _speech_token(self, token: str) -> tuple[str, str]:
        hit = self._speech
        if hit and time.monotonic() - hit[2] < TOKEN_S:
            return hit[0], hit[1]
        d = self._api.ai_speech_token(token)
        if not d.get("token") or not d.get("region"):
            raise api.ApiError(0, "7Net gave no speech token")
        self._speech = (str(d["token"]), str(d["region"]), time.monotonic())
        return self._speech[0], self._speech[1]

    def _press(self) -> None:
        token = self._token()
        with self._lock:
            if self._talk is not None or not token:
                return
            if not self.settings:
                self.error = self.refused or "Talking to the AI is not available yet"
                return
            if self.left()[0] == 0:
                self.error = f"You have asked {self.left()[1]} questions in the last 24 hours, which is the limit."
                self._quiet(self._on_empty)     # heard in the game, where the AI tab is not seen
                return
            if not self._has_sdk():
                self.error = "This build cannot listen. Type the question on the AI tab."
                return
            talk = self._talk = {"listener": None, "pressed": time.monotonic(), "released": None}
            self._run += 1                      # talking over an answer cuts it off
            self.error, self.interim, self.live, self.phase = None, "", None, "listening"
        self._hush()
        try:
            speech, region = self._speech_token(token)
            pick = (self.settings or {}).get("language") or "en"
            mic = (getattr(self._nets, "p", None) or {}).get("input")
            lst = self._listener(speech, region, pick, list((self.settings or {}).get("phrases") or []), self._interim(talk), mic=mic)
            lst.start()
        except api.ApiError as e:
            self._talk = None
            self._fail(e.message)
            return
        except Exception as e:  # noqa: BLE001
            self._talk = None
            self._speech = None
            self._fail("Could not start the microphone: " + str(e)[:160])
            return
        with self._lock:
            talk["listener"] = lst
            released = talk["released"] is not None
        if released:                            # let go before the microphone was open
            self._finish(talk)

    def _interim(self, talk: dict):
        def show(text: str) -> None:
            if self._talk is talk:
                self.interim = text[:MAX_QUESTION]
        return show

    def _release(self) -> None:
        with self._lock:
            talk = self._talk
            if talk is None or talk["released"] is not None:
                return
            talk["released"] = time.monotonic()
            self.phase = "hearing"
            ready = talk["listener"] is not None
        if ready:
            self._finish(talk)

    def _finish(self, talk: dict) -> None:
        lst = talk["listener"]
        try:
            lst.stop()
        except Exception as e:  # noqa: BLE001
            log.warning("ai voice: stopping the recognizer: %s", e)
        heard_at = time.monotonic()
        with self._lock:
            if self._talk is not talk:
                return
            self._talk = None
            self.interim = ""
        text = " ".join(" ".join(lst.parts).split())[:MAX_QUESTION]
        if not text:
            self._fail(("Listening stopped: " + lst.error) if lst.error else "Did not catch that. Hold the key while you talk.")
            return
        self._ask(text, typed=False, lang=self._lang(lst.detected), released=talk["released"],
                  talk_ms=int((talk["released"] - talk["pressed"]) * 1000), heard_ms=int((heard_at - talk["released"]) * 1000),
                  guesses=other_guesses(lst.guesses))

    def cancel(self) -> None:
        """Throw away what is being heard and send nothing."""
        with self._lock:
            talk, self._talk = self._talk, None
            if talk is None:
                return
            self.interim, self.phase = "", "idle"
        lst = talk.get("listener")
        if lst is not None:
            threading.Thread(target=lambda: self._quiet(lst.stop), name="ai-cancel", daemon=True).start()

    @staticmethod
    def _quiet(fn) -> None:
        try:
            fn()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------ asking
    def ask_typed(self, text: str) -> str | None:
        """A typed question. Returns why not, or None when it was sent."""
        q = " ".join(str(text or "").split())[:MAX_QUESTION]
        if not q:
            return "Type a question first."
        if not self._token():
            return "Link this PC to 7Net first."
        if not self.settings:
            return self.refused or "Talking to the AI is not available yet"
        if self.left()[0] == 0:
            return f"You have asked {self.left()[1]} questions in the last 24 hours, which is the limit."
        threading.Thread(target=lambda: self._ask(q, typed=True, lang=self._lang(), released=time.monotonic()),
                         name="ai-ask", daemon=True).start()
        return None

    def stop_answer(self) -> None:
        with self._lock:
            self._run += 1
            self.live = None
            if self.phase in ("thinking", "speaking"):
                self.phase = "idle"
        self._hush()
        self._next_history = 0.0
        self._wake.set()

    def _ask(self, question: str, typed: bool, lang: str, released: float, talk_ms: int | None = None,
             heard_ms: int | None = None, guesses: list[str] | None = None) -> None:
        token = self._token()
        if not token:
            return
        with self._lock:
            self._run += 1
            run = self._run
            self.error, self.phase = None, "thinking"
            self.live = {"question": question, "answer": "", "typed": typed}
            self._asked_here += 1
        self._hush()
        alive = lambda: self._run == run and not self._stop.is_set()  # noqa: E731
        self._quiet(self._on_heard)

        speak = bool(self.sound and (self.settings or {}).get("speaks") is not False)
        says: queue.Queue = queue.Queue()       # (generation, sentence) or None at the end
        state = {"log": None, "gen": 0, "spoken": False, "said": 0}
        worker = threading.Thread(target=self._speaker, args=(token, lang, says, state, alive, released), name="ai-speak", daemon=True)
        waiting: list[str] = []

        def say(sentence: str) -> None:
            if not speak or not for_speech(sentence):
                return
            if state["log"] is None:            # cut before 7Net has named the question's row
                waiting.append(sentence)
                return
            says.put((state["gen"], sentence))

        buffer = shown = ""
        turn = None
        failed: str | None = None
        events = self._api.ai_ask(token, {"message": question, "input": "typed" if typed else "spoken", "lang": lang,
                                          "talk_ms": talk_ms, "heard_ms": heard_ms, "client": "link", "guesses": guesses or []})
        try:
            if speak:
                worker.start()
            for ev in events:
                if not alive():
                    break
                kind = ev.get("type")
                if kind == "start":
                    state["log"] = ev.get("log_id") if isinstance(ev.get("log_id"), int) else None
                    if state["log"] is not None:
                        for s in waiting:
                            says.put((state["gen"], s))
                        waiting.clear()
                elif kind == "delta":
                    if turn != ev.get("turn"):
                        turn, buffer, shown = ev.get("turn"), "", ""
                    piece = str(ev.get("text") or "")
                    buffer += piece
                    shown += piece
                    done, buffer = take_sentences(buffer)
                    for s in done:
                        say(s)
                    with self._lock:
                        if alive() and self.live:
                            self.live["answer"] = shown
                elif kind == "retract":
                    # The model wrote before calling a tool: drop the text and what was queued to be said.
                    state["gen"] += 1
                    self._hush()
                    buffer, shown, turn = "", "", None
                    with self._lock:
                        if alive() and self.live:
                            self.live["answer"] = ""
                elif kind == "done":
                    for s in take_sentences(buffer, True)[0]:
                        say(s)
                    buffer = ""
                elif kind == "error":
                    failed = str(ev.get("message") or "The assistant failed")
                    break
        except api.ApiError as e:
            failed = e.message if e.status else "7Net could not be reached"
        finally:
            events.close()
            says.put(None)
        if not alive():
            return
        if failed:
            with self._lock:
                self.error = failed
        # The finished row replaces the live bubble before the sound ends.
        self._read_history(token)
        self._next_status = 0.0                 # the count again from 7Net
        with self._lock:
            if alive():
                self.live = None
        if speak:
            worker.join(timeout=60)
            while alive() and self._playing():
                time.sleep(0.2)
        with self._lock:
            if alive():
                self.phase = "idle"
        self._wake.set()

    def _speaker(self, token: str, lang: str, says: queue.Queue, state: dict, alive, released: float) -> None:
        """Fetches the sentences as sound, in order, and hands them to the voice engine."""
        while True:
            item = says.get()
            if item is None or not alive():
                return
            gen, sentence = item
            if gen != state["gen"]:
                continue
            try:
                wav = self._api.ai_speak(token, for_speech(sentence), lang, state["said"] == 0, state["log"])
            except api.ApiError as e:
                with self._lock:
                    if alive():
                        self.error = e.message if e.status else "The answer could not be read aloud"
                continue
            state["said"] += 1
            if not alive() or gen != state["gen"] or not self.sound:
                continue
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                self._files += 1
                path = self.dir / f"say-{self._files % 60:02d}.wav"
                path.write_bytes(wav)
                self._play(str(path))
            except OSError as e:
                log.warning("ai voice: %s", e)
                continue
            if not state["spoken"]:
                state["spoken"] = True
                with self._lock:
                    if alive():
                        self.phase = "speaking"
                try:
                    self._api.ai_first_sound(token, state["log"], int((time.monotonic() - released) * 1000))
                except api.ApiError:
                    pass

    # ------------------------------------------------------------ for the window
    def status(self) -> dict:
        with self._lock:
            left, total = self.left()
            nets = self._nets
            return {
                "allowed": self.settings is not None,
                "refused": self.refused,
                "can_listen": self._has_sdk(),
                "speaks": (self.settings or {}).get("speaks") is not False,
                "sound": self.sound,
                "phase": self.phase,
                "interim": self.interim,
                "live": dict(self.live) if self.live else None,
                "turns": [{k: t.get(k) for k in ("id", "created_at", "place", "input", "question", "answer", "status")} for t in self.turns],
                "error": self.error,
                "left": left, "total": total,
                "binding": nets.ai_binding() if nets else None,
            }
