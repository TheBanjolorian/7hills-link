"""The voice callouts' sound side: what 7Net has published, the member's choices, and playing.

7Net decides what exists (www.7hills.space/admin/callouts): which callouts are published,
what each says, in which voice, and the numbers its rule uses. This module

  * asks 7Net for that list when the client starts and every few minutes, and fetches a
    sound only when its hash is new (each file is checked against the hash before use);
    a callout that is no longer listed is removed here and can no longer be said;
  * keeps the member's choices in callouts.json: the main switch (off until the member
    turns it on), the volume, and one switch per family of callouts;
  * plays them in two layers (0.32.0): a warning tone that loops for as long as the danger
    lasts (pull up, missile, lock), and the spoken callouts over it, the most urgent first,
    missile and pull-up cutting off whatever is being said, and nothing older than three
    seconds, because by then it is no longer true. With voice on, both go through the voice
    engine (voiceengine.py); otherwise through a mixer of their own on Windows' default sound
    device (LocalOut), and only when that cannot open, winsound: one sound at a time, the tone
    once instead of looping;
  * says which gun was lost ("Size 4, M7A Cannon, inop"): 7Net makes one sound per gun, and
    the client fetches those for the guns of the ship it sits in before they are needed.

When a callout is given is callouts.py. Nothing here presses anything in the game.
"""

from __future__ import annotations

import array
import hashlib
import json
import re
import sys
import threading
import time
import wave
from pathlib import Path

from . import api, shipview
from .callouts import LOOPS, Engine, weapon_class
from .paths import data_dir

SYNC_EVERY_S = 300
STALE_S = 3.0          # a waiting callout older than this is dropped
CUT_IN = 90            # priority that cuts off what is playing
MAX_WAITING = 4
MAX_BYTES = 2_000_000  # no callout sound is anywhere near this
LOOP_RESEND_S = 2.0    # a looping tone is told to the output again this often (an engine restart forgets it)
WEAPON_RETRY_S = 3600  # a gun 7Net had no sound for is asked about again after this long
WEAPON_MAX_AGE_S = 7 * 86400   # a gun's sound is fetched again after a week (the voice may have changed)
_WEAPON = re.compile(r"^[A-Za-z0-9_]{2,80}$")
_PAUSE = re.compile(r"\s*\[\d{1,4}\]")


def words(says) -> str:
    """A callout's text as it is read: without the pauses 7Net writes in it ("Missile [60] missile")."""
    return _PAUSE.sub("", str(says or "")).strip()


def scaled(src: Path, dst: Path, volume: float) -> float:
    """Write `src` (16-bit PCM WAV) to `dst` at `volume` (0..1); returns its length in seconds."""
    with wave.open(str(src), "rb") as w:
        params = w.getparams()
        if params.sampwidth != 2 or params.comptype != "NONE":
            raise ValueError("not a 16-bit PCM WAV")
        frames = w.readframes(params.nframes)
    a = array.array("h")
    a.frombytes(frames[: len(frames) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    v = max(0.0, min(1.0, volume))
    out = array.array("h", (max(-32768, min(32767, int(s * v))) for s in a))
    if sys.byteorder == "big":
        out.byteswap()
    with wave.open(str(dst), "wb") as w:
        w.setparams(params)
        w.writeframes(out.tobytes())
    return params.nframes / float(params.framerate or 1)


class LocalOut:
    """Windows' default sound device through PortAudio, with the voice engine's mixer, for when
    voice is off: a tone looping under the spoken callouts needs a mixer, which winsound is not.
    Opened at the first sound and kept open; tried again at most every 30 s when it fails."""

    IDLE_CLOSE_S = 60.0   # closed again after this long with nothing to play, so no idle stream runs

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._mixer = None
        self._stream = None
        self._failed_at = 0.0
        self._used_at = 0.0

    @staticmethod
    def importable() -> bool:
        """sounddevice and numpy are here (the exe always has them); says nothing about the device."""
        import importlib.util
        return all(importlib.util.find_spec(m) is not None for m in ("sounddevice", "numpy"))

    def close_if_idle(self, looping: bool) -> None:
        with self._lock:
            if self._stream is not None and not looping and time.time() - self._used_at > self.IDLE_CLOSE_S:
                self._close()

    def can_play(self) -> bool:
        with self._lock:
            if self._stream is not None:
                if getattr(self._stream, "active", True):
                    return True
                self._close()
            if time.time() - self._failed_at < 30:
                return False
            try:
                import sounddevice as sd
                from .voiceengine import RATE, Mixer
                mixer = Mixer()

                def fill(outdata, frames, _time, _status):
                    outdata[:, 0] = mixer.pull(frames)

                stream = sd.OutputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=480, callback=fill)
                stream.start()
                self._mixer, self._stream = mixer, stream
                return True
            except Exception:
                self._failed_at = time.time()
                self._mixer = self._stream = None
                return False

    def _close(self) -> None:
        try:
            if self._stream is not None:
                self._stream.close()
        except Exception:
            pass
        self._mixer = self._stream = None

    def close(self) -> None:
        with self._lock:
            self._close()

    def play_sound(self, file: str) -> None:
        from .voiceengine import _read_wav
        self._used_at = time.time()
        if self._mixer is not None:
            self._mixer.push("callout", "callouts", _read_wav(str(file)), replace=True)

    def stop_sound(self) -> None:
        if self._mixer is not None:
            self._mixer.drop("callout")

    def loop_sound(self, file: str | None) -> None:
        from .voiceengine import _read_wav
        self._used_at = time.time()
        if self._mixer is not None:
            self._mixer.set_loop("warn", "callouts", _read_wav(str(file)) if file else None)


class Player:
    """Two layers: one tone looping (set_loop) and one spoken callout at a time over it (say),
    the most urgent first. A no-op where nothing can play."""

    def __init__(self, local: LocalOut | None = None) -> None:
        try:
            import winsound
            self._ws = winsound
        except ImportError:
            self._ws = None
        self._lock = threading.Lock()
        self._waiting: list[tuple[int, float, str, float]] = []   # (priority, queued at, file, seconds)
        self._wake = threading.Event()
        self._cut = threading.Event()
        self._playing_priority = -1
        self._stop = threading.Event()
        # While voice runs (voicenet.py), callouts play through it on the chosen headphones,
        # under the voices. Otherwise LocalOut, and winsound only when that cannot open.
        self.route = None
        self.local = local if local is not None else LocalOut()
        self._loop_file: str | None = None
        self._loop_out = None
        self._loop_sent = 0.0
        self.played: list[str] = []       # last few files started, newest last (for the tests)
        self._thread = threading.Thread(target=self._run, name="callout-player", daemon=True)
        self._thread.start()

    def _output(self):
        """Where sounds go now: the voice engine, the local mixer, or None (winsound)."""
        route = self.route
        if route and route.can_play():
            return route
        local = self.local
        if local is not None and local.can_play():
            return local
        return None

    @property
    def available(self) -> bool:
        """Can anything play here? Asked by the window often, so it opens no sound device."""
        route = self.route
        return (self._ws is not None or bool(route and route.can_play())
                or (self.local is not None and self.local.importable()))

    @property
    def can_loop(self) -> bool:
        return self._output() is not None

    @property
    def looping(self) -> str | None:
        return self._loop_file

    def set_loop(self, file: Path | str | None, now: float | None = None) -> None:
        """The tone that should loop now (None: none). Cheap to call every frame: only a change,
        a move between outputs, or every LOOP_RESEND_S reaches the output."""
        now = time.time() if now is None else now
        want = str(file) if file else None
        if want is None and self._loop_file is None:
            return                        # nothing looping and nothing wanted: leave the outputs alone
        out = self._output()
        with self._lock:
            same = want == self._loop_file and out is self._loop_out
            if same and (want is None or now - self._loop_sent < LOOP_RESEND_S):
                return
            old = self._loop_out
            self._loop_file, self._loop_sent = want, now
            self._loop_out = out if want else None
        try:
            if old is not None and old is not out:
                old.loop_sound(None)
            if out is not None:
                out.loop_sound(want)
        except Exception:
            pass                          # a tone that will not play must never stop the client

    def say(self, file: Path, seconds: float, priority: int, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            self._waiting.append((priority, now, str(file), seconds))
            self._waiting.sort(key=lambda w: (-w[0], w[1]))
            del self._waiting[MAX_WAITING:]
            if priority >= CUT_IN and priority > self._playing_priority >= 0:
                self._cut.set()
        self._wake.set()

    def clear(self) -> None:
        with self._lock:
            self._waiting.clear()
        self._cut.set()
        self.set_loop(None)

    def stop(self) -> None:
        self._stop.set()
        self.clear()
        self._wake.set()
        if self.local is not None:
            self.local.close()

    def _next(self) -> tuple[int, float, str, float] | None:
        with self._lock:
            now = time.time()
            self._waiting = [w for w in self._waiting if now - w[1] <= STALE_S]
            return self._waiting.pop(0) if self._waiting else None

    def _run(self) -> None:
        while not self._stop.is_set():
            item = self._next()
            if item is None:
                self._wake.wait(1.0)
                self._wake.clear()
                if self.local is not None:
                    self.local.close_if_idle(self._loop_file is not None and self._loop_out is self.local)
                continue
            priority, _, file, seconds = item
            self._cut.clear()
            self._playing_priority = priority
            self.played = (self.played + [file])[-10:]
            try:
                out = self._output()
                if out is not None:
                    out.play_sound(file)
                    if self._cut.wait(seconds + 0.05):
                        out.stop_sound()
                    continue
                if self._ws:
                    self._ws.PlaySound(file, self._ws.SND_FILENAME | self._ws.SND_ASYNC | self._ws.SND_NODEFAULT)
                # Wait for it to end, unless something more urgent comes in.
                if self._cut.wait(seconds + 0.05) and self._ws:
                    self._ws.PlaySound(None, self._ws.SND_PURGE)
            except Exception:
                pass                  # a sound that will not play must never stop the client
            finally:
                self._playing_priority = -1


class Callouts:
    """Ties it together for core.py: sync with 7Net, the member's choices, engine and player."""

    def __init__(self, token=lambda: None, folder: Path | None = None, player: Player | None = None,
                 may_ask=lambda: True) -> None:
        self._token = token
        self._may_ask = may_ask      # may 7Net be asked by what the telemetry says (sharing.py, 0.57.0)
        self.dir = folder or (data_dir() / "callouts")
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "play").mkdir(exist_ok=True)
        (self.dir / "weapons").mkdir(exist_ok=True)
        self._lock = threading.RLock()
        self.engine = Engine()
        # "Hear the whole ship": a second engine, fed from 7Net's party view (shipview.py).
        self.ship_engine = Engine()
        self.ship_state: dict = {"state": "off"}
        self.player = player or Player()
        self._ship_loop: str | None = None          # the tone the whole ship wants (feed_ship)
        self._weapon_tried: dict[str, float] = {}   # gun class -> when 7Net was last asked for its sound
        self._weapon_vol: dict[str, float] = {}     # gun class -> the volume its play file was made at
        self._weapon_busy = False
        self._prev_loop: str | None = None
        self.error: str | None = None
        self.synced_at = 0.0
        self._last_try = 0.0
        self._seconds: dict[str, float] = {}       # key -> length of its playable file
        self.last_said: tuple[str, float] | None = None
        s = self._read(self.dir / "callouts.json")
        self.on = bool(s.get("on", False))
        v = s.get("volume", 0.7)
        self.volume = min(1.0, max(0.0, float(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.7
        # The warning tones have their own level (0.32.0): a tone that loops wants to sit lower than the voice.
        tv = s.get("tone_volume", 0.5)
        self.tone_volume = min(1.0, max(0.0, float(tv))) if isinstance(tv, (int, float)) and not isinstance(tv, bool) else 0.5
        self.whole_ship = bool(s.get("whole_ship", True))   # on unless the member turns it off
        # The voice the member chose (0.44.0): "" is 7Net's standard one. `packs` is what 7Net offers.
        self.pack = str(s.get("pack") or "")[:24]
        fam = s.get("families")
        self.choices: dict[str, bool] = {str(k): bool(x) for k, x in fam.items()} if isinstance(fam, dict) else {}
        # One sound switched on or off by itself (0.38.0). A family's switch sets all of its
        # sounds and clears these; a sound without a choice of its own follows its family.
        keys = s.get("keys")
        self.key_choices: dict[str, bool] = {str(k): bool(x) for k, x in keys.items()} if isinstance(keys, dict) else {}
        known = s.get("known")
        self.known: set[str] = set(map(str, known)) if isinstance(known, list) else set()   # families the member has seen
        # What 7Net published at the last sync; kept on disk so callouts work when 7Net is unreachable.
        m = self._read(self.dir / "published.json")
        self.families: list[dict] = [f for f in m.get("families", []) if isinstance(f, dict)]
        self.published: list[dict] = [c for c in m.get("callouts", []) if isinstance(c, dict) and c.get("key")]
        self.version = str(m.get("version") or "")
        self.packs: list[dict] = [p for p in m.get("packs", []) if isinstance(p, dict) and p.get("key")]
        # Ship class -> small | medium | heavy | ground, from 7Net (pull up warns bigger ships earlier).
        self.ships: dict[str, str] = m.get("ships") if isinstance(m.get("ships"), dict) else {}
        # Planet or moon -> metres above its radius where a quantum jump can start (0.41.0, quantum_altitude).
        self.qt_altitudes: dict = m.get("qt_altitudes") if isinstance(m.get("qt_altitudes"), dict) else {}
        self._render_all()
        self._apply()

    # ------------------------------------------------------------ files
    @staticmethod
    def _read(path: Path) -> dict:
        try:
            j = json.loads(path.read_text(encoding="utf-8"))
            return j if isinstance(j, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            (self.dir / "callouts.json").write_text(json.dumps({
                "on": self.on, "volume": round(self.volume, 2), "tone_volume": round(self.tone_volume, 2), "whole_ship": self.whole_ship,
                "pack": self.pack, "families": self.choices, "keys": self.key_choices, "known": sorted(self.known)}), encoding="utf-8")
        except OSError:
            pass

    def _raw(self, key: str) -> Path:
        return self.dir / f"{key}.wav"

    def _play_file(self, key: str) -> Path:
        return self.dir / "play" / f"{key}.wav"

    def _is(self, key: str, digest: str) -> bool:
        """The sound on disk is already the one 7Net lists: a sync that stopped half way (another
        voice is about 140 sounds) goes on from where it was (0.44.0)."""
        try:
            return hashlib.sha256(self._raw(key).read_bytes()).hexdigest() == digest
        except OSError:
            return False

    def _is_tone(self, key: str) -> bool:
        return key in LOOPS or any(c.get("key") == key and c.get("kind") == "tone" for c in self.published)

    def _render(self, key: str) -> None:
        try:
            vol = self.tone_volume if self._is_tone(key) else self.volume
            self._seconds[key] = scaled(self._raw(key), self._play_file(key), vol)
        except (OSError, ValueError, EOFError, wave.Error):
            self._seconds.pop(key, None)

    def _weapon_raw(self, cls: str) -> Path:
        return self.dir / "weapons" / f"{cls}.wav"

    def _weapon_play(self, cls: str) -> tuple[Path, float] | None:
        """The lost gun's own sound at the member's volume, or None when 7Net has not given one yet."""
        raw = self._weapon_raw(cls)
        if not raw.exists():
            return None
        out = self.dir / "play" / f"weapon_{cls}.wav"
        try:
            if not out.exists() or out.stat().st_mtime < raw.stat().st_mtime or self._weapon_vol.get(cls) != self.volume:
                self._weapon_vol[cls] = self.volume
                return out, scaled(raw, out, self.volume)
            with wave.open(str(out), "rb") as w:
                return out, w.getnframes() / float(w.getframerate() or 1)
        except (OSError, ValueError, EOFError, wave.Error):
            return None

    def _render_all(self) -> None:
        self._seconds = {}
        for c in self.published:
            self._render(str(c["key"]))

    # ------------------------------------------------------------ choices
    def family_on(self, family: str) -> bool:
        if family in self.choices:
            return self.choices[family]
        return any(c.get("default_on") for c in self.published if c.get("family") == family)

    def key_on(self, c: dict) -> bool:
        """Is this one sound switched on: its own choice, else its family's."""
        key = str(c.get("key"))
        if key in self.key_choices:
            return self.key_choices[key]
        return self.family_on(str(c.get("family")))

    def _apply(self) -> None:
        """Tell the engine which callouts may be said now."""
        cfg = {}
        if self.on:
            for c in self.published:
                key = str(c["key"])
                if key in self._seconds and self.key_on(c):
                    cfg[key] = c.get("params") if isinstance(c.get("params"), dict) else {}
        self.engine.configure(cfg)
        # Crew who hear the whole ship get its state, not the pilot's flying (shipview.PILOT_ONLY).
        self.ship_engine.configure({k: v for k, v in cfg.items() if k not in shipview.PILOT_ONLY} if self.whole_ship else {})
        self.engine.set_ships(self.ships)
        self.ship_engine.set_ships(self.ships)
        self.engine.set_qt_altitudes(self.qt_altitudes)
        self.ship_engine.set_qt_altitudes(self.qt_altitudes)

    def set(self, on: bool | None = None, volume: float | None = None, family: str | None = None, family_on: bool | None = None,
            whole_ship: bool | None = None, tone_volume: float | None = None, key: str | None = None, key_on: bool | None = None,
            pack: str | None = None) -> None:
        with self._lock:
            if pack is not None and (pack == "" or any(p.get("key") == pack for p in self.packs)):
                self.pack = pack
            if whole_ship is not None:
                self.whole_ship = bool(whole_ship)
            if on is not None:
                self.on = bool(on)
                if not self.on:
                    self.player.clear()
            changed = False
            if isinstance(volume, (int, float)) and not isinstance(volume, bool):
                self.volume = min(1.0, max(0.0, float(volume)))
                changed = True
            if isinstance(tone_volume, (int, float)) and not isinstance(tone_volume, bool):
                self.tone_volume = min(1.0, max(0.0, float(tone_volume)))
                changed = True
            if changed:
                self._render_all()
                if self.player.looping:
                    self.player.set_loop(None)         # the next frame starts it again at the new level
            if family is not None and family_on is not None and any(f.get("key") == family for f in self.families):
                self.choices[str(family)] = bool(family_on)
                for c in self.published:           # the family's switch sets every sound in it
                    if c.get("family") == family:
                        self.key_choices.pop(str(c["key"]), None)
            if key is not None and key_on is not None:
                c = next((c for c in self.published if c.get("key") == key), None)
                if c:
                    if bool(key_on) == self.family_on(str(c.get("family"))):
                        self.key_choices.pop(str(key), None)     # same as its family: no choice of its own
                    else:
                        self.key_choices[str(key)] = bool(key_on)
            self._save()
            self._apply()

    def seen(self) -> None:
        """The member opened the list: the NEW marks go."""
        with self._lock:
            now_known = self.known | {str(f.get("key")) for f in self.families}
            if now_known != self.known:
                self.known = now_known
                self._save()

    # ------------------------------------------------------------ 7Net
    def sync(self, force: bool = False) -> None:
        """Fetch what is published. Quiet on failure: the last known list keeps working."""
        now = time.time()
        token = self._token()
        if not token or (not force and now - self._last_try < SYNC_EVERY_S):
            return
        self._last_try = now
        try:
            pack = self.pack
            listing = api.get_callouts(token, **({"pack": pack} if pack else {}))
            callouts = [c for c in listing.get("callouts", []) if isinstance(c, dict) and isinstance(c.get("key"), str)
                        and c["key"].replace("_", "").isalnum() and isinstance(c.get("hash"), str)]
            families = [f for f in listing.get("families", []) if isinstance(f, dict) and f.get("key")]
            have = {str(c["key"]): str(c.get("hash")) for c in self.published}
            ready = []
            for c in callouts:
                key = c["key"]
                if (have.get(key) != c["hash"] or not self._raw(key).exists()) and not self._is(key, c["hash"]):
                    data = api.get_callout_audio(token, key, MAX_BYTES, **({"pack": pack} if pack else {}))
                    if hashlib.sha256(data).hexdigest() != c["hash"]:
                        continue          # not the sound 7Net described: leave this one out until the next sync
                    self._raw(key).write_bytes(data)
                ready.append(c)
            with self._lock:
                gone = {str(c["key"]) for c in self.published} - {c["key"] for c in ready}
                for key in gone:
                    self._raw(key).unlink(missing_ok=True)
                    self._play_file(key).unlink(missing_ok=True)
                self.published, self.families = ready, families
                offered = listing.get("packs")
                self.packs = [{"key": str(p["key"])[:24], "label": str(p.get("label") or p["key"])[:40]} for p in offered
                              if isinstance(p, dict) and p.get("key")] if isinstance(offered, list) else []
                self.version = str(listing.get("version") or "")
                ships = listing.get("ships")
                self.ships = {str(k).lower(): str(v) for k, v in ships.items()} if isinstance(ships, dict) else {}
                qt = listing.get("qt_altitudes")
                self.qt_altitudes = {str(k): v for k, v in qt.items() if isinstance(v, (int, float))} if isinstance(qt, dict) else {}
                (self.dir / "published.json").write_text(json.dumps({"version": self.version, "families": families, "callouts": ready, "packs": self.packs,
                                                                     "ships": self.ships, "qt_altitudes": self.qt_altitudes}), encoding="utf-8")
                self._render_all()
                self._apply()
                self.synced_at, self.error = time.time(), None
        except api.ApiError as e:
            self.error = e.message
        except OSError as e:
            self.error = str(e)[:120]

    # ------------------------------------------------------------ playing
    def feed(self, frame: dict | None, events: list[str], now: float | None = None) -> list[str]:
        """One telemetry frame in (None: no fresh frame); what it gave is queued to be said, and
        the warning tone that should loop is set. Returns the keys."""
        now = time.time() if now is None else now
        with self._lock:
            if not self.on:
                return []
            said = self.engine.feed(frame, events, now)
            for key, priority in said:
                if key == "weapon_inop" and self.engine.detail.get(key):
                    own = self._weapon_play(self.engine.detail[key])
                    if own:
                        self.player.say(own[0], own[1], priority, now)
                        self.last_said = (key, now)
                        continue
                if key in self._seconds:
                    self.player.say(self._play_file(key), self._seconds[key], priority, now)
                    self.last_said = (key, now)
            self._loop(self.engine.loop or self._ship_loop, now)
            if frame and "weapon_inop" in self.engine.cfg:
                self._want_weapons(frame, now)
            return [k for k, _ in said]

    def _loop(self, key: str | None, now: float) -> None:
        """Start, keep or stop the looping tone. Without a mixer (winsound only) the tone plays once."""
        file = self._play_file(key) if key and key in self._seconds else None
        if file is not None and not self.player.can_loop:
            if self._prev_loop != key:
                self.player.say(file, self._seconds[key], CUT_IN + 5, now)
            self._prev_loop = key
            return
        self._prev_loop = key if file else None
        self.player.set_loop(file, now)

    # ------------------------------------------------------------ the lost gun's name
    def _want_weapons(self, frame: dict, now: float) -> None:
        """Ask 7Net for the sound of every gun on this ship we do not have, in the background,
        so "Size 4, M7A Cannon, inop" is ready before a gun is lost."""
        if self._weapon_busy or not self._may_ask():
            return
        want = []
        for w in ((frame.get("weapons") or {}).get("weapons") or []):
            cls = weapon_class(w.get("name")) if isinstance(w, dict) else ""
            if not _WEAPON.match(cls) or now - self._weapon_tried.get(cls, -1e9) < WEAPON_RETRY_S:
                continue
            raw = self._weapon_raw(cls)
            try:
                if raw.exists() and time.time() - raw.stat().st_mtime < WEAPON_MAX_AGE_S:
                    continue
            except OSError:
                pass
            if cls not in want:
                want.append(cls)
        token = self._token()
        if not want or not token:
            return
        for cls in want:
            self._weapon_tried[cls] = now
        self._weapon_busy = True
        threading.Thread(target=self._fetch_weapons, args=(token, want), name="callout-weapons", daemon=True).start()

    def _fetch_weapons(self, token: str, classes: list[str]) -> None:
        try:
            for cls in classes[:12]:
                try:
                    data = api.get_callout_weapon_audio(token, cls, MAX_BYTES)
                    if data:
                        self._weapon_raw(cls).write_bytes(data)
                except api.ApiError:
                    pass                  # 404: 7Net has no name for this gun; asked again in an hour
                except OSError:
                    pass
        finally:
            self._weapon_busy = False

    def feed_ship(self, view: dict | None, own_frame: dict | None, now: float | None = None) -> list[str]:
        """The party view in (about once a second); the ship's callouts are queued. Nothing when
        the member's own seat already gives the ship's data: then feed() says it, once."""
        now = time.time() if now is None else now
        with self._lock:
            if not (self.on and self.whole_ship):
                self.ship_state = {"state": "off"}
                self._ship_loop = None
                return []
            if shipview.own_seat_has_ship(own_frame):
                self.ship_engine.feed(None, [], now)
                self.ship_state = {"state": "own"}
                self._ship_loop = None
                return []
            self.ship_state = shipview.describe(view, now)
            said = self.ship_engine.feed(shipview.ship_frame(view, now), [], now)
            self._ship_loop = self.ship_engine.loop
            for key, priority in said:
                if key in self._seconds:
                    self.player.say(self._play_file(key), self._seconds[key], priority, now)
                    self.last_said = (key, now)
            return [k for k, _ in said]

    def say_key(self, key: str, priority: int = CUT_IN) -> bool:
        """Say one published callout now, outside the telemetry rules (the Dispatch request, 0.21.0).
        False when callouts are off, its family is off, or 7Net has not published it."""
        with self._lock:
            c = next((c for c in self.published if c.get("key") == key), None)
            if not (self.on and c and key in self._seconds and self.key_on(c)):
                return False
            self.player.say(self._play_file(key), self._seconds[key], priority)
            self.last_said = (key, time.time())
            return True

    def preview(self, key: str) -> bool:
        """Play one published callout now so the member can hear it before switching it on
        (0.39.1): whatever its switch or the main switch says. False when its sound is not here."""
        with self._lock:
            if not any(c.get("key") == key for c in self.published) or key not in self._seconds:
                return False
            self.player.say(self._play_file(key), self._seconds[key], CUT_IN)
            return True

    def test(self) -> bool:
        """Say something now, at the member's volume: any published callout, a voice if there is one."""
        with self._lock:
            pick = next((c for c in self.published if c.get("kind") != "tone" and c["key"] in self._seconds), None) \
                or next((c for c in self.published if c["key"] in self._seconds), None)
            if not pick:
                return False
            self.player.say(self._play_file(pick["key"]), self._seconds[pick["key"]], CUT_IN)
            return True

    def stop(self) -> None:
        self.player.stop()

    def status(self) -> dict:
        with self._lock:
            says: dict[str, list[str]] = {}
            sounds: dict[str, list[dict]] = {}
            for c in self.published:
                if c.get("says"):
                    says.setdefault(str(c.get("family")), []).append(words(c["says"]))
                # Every sound of the family with its own switch (0.38.0). `when` is 7Net's line
                # about when it is said; a tone has no words, so that line is all it shows.
                sounds.setdefault(str(c.get("family")), []).append({
                    "key": str(c["key"]), "says": words(c.get("says")), "when": str(c.get("when") or ""),
                    "tone": c.get("kind") == "tone", "on": self.key_on(c), "ready": str(c["key"]) in self._seconds})
            return {
                "on": self.on,
                "whole_ship": self.whole_ship,
                "ship": self.ship_state,
                "volume": self.volume,
                "tone_volume": self.tone_volume,
                "pack": self.pack if any(p["key"] == self.pack for p in self.packs) else "",
                "packs": self.packs,
                "loop": self.engine.loop or self._ship_loop,
                "can_play": self.player.available,
                "error": self.error,
                "synced_ago": round(time.time() - self.synced_at) if self.synced_at else None,
                "count": len(self.published),
                "families": [{
                    "key": f.get("key"), "label": f.get("label"), "group": f.get("group"),
                    "on": self.family_on(str(f.get("key"))),
                    "new": str(f.get("key")) not in self.known,
                    "says": says.get(str(f.get("key")), [])[:3],
                    "sounds": sounds.get(str(f.get("key")), []),
                    "needs": f.get("needs"),
                } for f in self.families],
                "last": {"key": self.last_said[0], "ago": round(time.time() - self.last_said[1])} if self.last_said else None,
            }
