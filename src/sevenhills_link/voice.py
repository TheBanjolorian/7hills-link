"""The voice callouts' sound side: what 7Net has published, the member's choices, and playing.

7Net decides what exists (www.7hills.space/admin/callouts): which callouts are published,
what each says, in which voice, and the numbers its rule uses. This module

  * asks 7Net for that list when the client starts and every few minutes, and fetches a
    sound only when its hash is new (each file is checked against the hash before use);
    a callout that is no longer listed is removed here and can no longer be said;
  * keeps the member's choices in callouts.json: the main switch (off until the member
    turns it on), the volume, and one switch per family of callouts;
  * plays them (Windows: winsound, a WAV file at a time, no extra package): the most
    urgent first, missile and pull-up cutting off whatever is being said, and nothing
    older than three seconds, because by then it is no longer true.

When a callout is given is callouts.py. Nothing here presses anything in the game.
"""

from __future__ import annotations

import array
import hashlib
import json
import sys
import threading
import time
import wave
from pathlib import Path

from . import api, shipview
from .callouts import Engine
from .paths import data_dir

SYNC_EVERY_S = 300
STALE_S = 3.0          # a waiting callout older than this is dropped
CUT_IN = 90            # priority that cuts off what is playing
MAX_WAITING = 4
MAX_BYTES = 2_000_000  # no callout sound is anywhere near this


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


class Player:
    """One sound at a time, the most urgent first. A no-op where there is no winsound."""

    def __init__(self) -> None:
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
        # under the voices. None: winsound on Windows' default device, as before.
        self.route = None
        self.played: list[str] = []       # last few files started, newest last (for the tests)
        self._thread = threading.Thread(target=self._run, name="callout-player", daemon=True)
        self._thread.start()

    @property
    def available(self) -> bool:
        route = self.route
        return self._ws is not None or bool(route and route.can_play())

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

    def stop(self) -> None:
        self._stop.set()
        self.clear()
        self._wake.set()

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
                continue
            priority, _, file, seconds = item
            self._cut.clear()
            self._playing_priority = priority
            self.played = (self.played + [file])[-10:]
            try:
                route = self.route
                if route and route.can_play():
                    route.play_sound(file)
                    if self._cut.wait(seconds + 0.05):
                        route.stop_sound()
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

    def __init__(self, token=lambda: None, folder: Path | None = None, player: Player | None = None) -> None:
        self._token = token
        self.dir = folder or (data_dir() / "callouts")
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "play").mkdir(exist_ok=True)
        self._lock = threading.RLock()
        self.engine = Engine()
        # "Hear the whole ship": a second engine, fed from 7Net's party view (shipview.py).
        self.ship_engine = Engine()
        self.ship_state: dict = {"state": "off"}
        self.player = player or Player()
        self.error: str | None = None
        self.synced_at = 0.0
        self._last_try = 0.0
        self._seconds: dict[str, float] = {}       # key -> length of its playable file
        self.last_said: tuple[str, float] | None = None
        s = self._read(self.dir / "callouts.json")
        self.on = bool(s.get("on", False))
        v = s.get("volume", 0.7)
        self.volume = min(1.0, max(0.0, float(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.7
        self.whole_ship = bool(s.get("whole_ship", True))   # on unless the member turns it off
        fam = s.get("families")
        self.choices: dict[str, bool] = {str(k): bool(x) for k, x in fam.items()} if isinstance(fam, dict) else {}
        known = s.get("known")
        self.known: set[str] = set(map(str, known)) if isinstance(known, list) else set()   # families the member has seen
        # What 7Net published at the last sync; kept on disk so callouts work when 7Net is unreachable.
        m = self._read(self.dir / "published.json")
        self.families: list[dict] = [f for f in m.get("families", []) if isinstance(f, dict)]
        self.published: list[dict] = [c for c in m.get("callouts", []) if isinstance(c, dict) and c.get("key")]
        self.version = str(m.get("version") or "")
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
                "on": self.on, "volume": round(self.volume, 2), "whole_ship": self.whole_ship, "families": self.choices, "known": sorted(self.known)}), encoding="utf-8")
        except OSError:
            pass

    def _raw(self, key: str) -> Path:
        return self.dir / f"{key}.wav"

    def _play_file(self, key: str) -> Path:
        return self.dir / "play" / f"{key}.wav"

    def _render(self, key: str) -> None:
        try:
            self._seconds[key] = scaled(self._raw(key), self._play_file(key), self.volume)
        except (OSError, ValueError, EOFError, wave.Error):
            self._seconds.pop(key, None)

    def _render_all(self) -> None:
        self._seconds = {}
        for c in self.published:
            self._render(str(c["key"]))

    # ------------------------------------------------------------ choices
    def family_on(self, family: str) -> bool:
        if family in self.choices:
            return self.choices[family]
        return any(c.get("default_on") for c in self.published if c.get("family") == family)

    def _apply(self) -> None:
        """Tell the engine which callouts may be said now."""
        cfg = {}
        if self.on:
            for c in self.published:
                key = str(c["key"])
                if key in self._seconds and self.family_on(str(c.get("family"))):
                    cfg[key] = c.get("params") if isinstance(c.get("params"), dict) else {}
        self.engine.configure(cfg)
        # Crew who hear the whole ship get its state, not the pilot's flying (shipview.PILOT_ONLY).
        self.ship_engine.configure({k: v for k, v in cfg.items() if k not in shipview.PILOT_ONLY} if self.whole_ship else {})

    def set(self, on: bool | None = None, volume: float | None = None, family: str | None = None, family_on: bool | None = None,
            whole_ship: bool | None = None) -> None:
        with self._lock:
            if whole_ship is not None:
                self.whole_ship = bool(whole_ship)
            if on is not None:
                self.on = bool(on)
                if not self.on:
                    self.player.clear()
            if isinstance(volume, (int, float)) and not isinstance(volume, bool):
                self.volume = min(1.0, max(0.0, float(volume)))
                self._render_all()
            if family is not None and family_on is not None and any(f.get("key") == family for f in self.families):
                self.choices[str(family)] = bool(family_on)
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
            listing = api.get_callouts(token)
            callouts = [c for c in listing.get("callouts", []) if isinstance(c, dict) and isinstance(c.get("key"), str)
                        and c["key"].replace("_", "").isalnum() and isinstance(c.get("hash"), str)]
            families = [f for f in listing.get("families", []) if isinstance(f, dict) and f.get("key")]
            have = {str(c["key"]): str(c.get("hash")) for c in self.published}
            ready = []
            for c in callouts:
                key = c["key"]
                if have.get(key) != c["hash"] or not self._raw(key).exists():
                    data = api.get_callout_audio(token, key, MAX_BYTES)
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
                self.version = str(listing.get("version") or "")
                (self.dir / "published.json").write_text(json.dumps({"version": self.version, "families": families, "callouts": ready}), encoding="utf-8")
                self._render_all()
                self._apply()
                self.synced_at, self.error = time.time(), None
        except api.ApiError as e:
            self.error = e.message
        except OSError as e:
            self.error = str(e)[:120]

    # ------------------------------------------------------------ playing
    def feed(self, frame: dict | None, events: list[str], now: float | None = None) -> list[str]:
        """One telemetry frame in; what it gave is queued to be said. Returns the keys."""
        now = time.time() if now is None else now
        with self._lock:
            if not self.on:
                return []
            said = self.engine.feed(frame, events, now)
            for key, priority in said:
                if key in self._seconds:
                    self.player.say(self._play_file(key), self._seconds[key], priority, now)
                    self.last_said = (key, now)
            return [k for k, _ in said]

    def feed_ship(self, view: dict | None, own_frame: dict | None, now: float | None = None) -> list[str]:
        """The party view in (about once a second); the ship's callouts are queued. Nothing when
        the member's own seat already gives the ship's data: then feed() says it, once."""
        now = time.time() if now is None else now
        with self._lock:
            if not (self.on and self.whole_ship):
                self.ship_state = {"state": "off"}
                return []
            if shipview.own_seat_has_ship(own_frame):
                self.ship_engine.feed(None, [], now)
                self.ship_state = {"state": "own"}
                return []
            self.ship_state = shipview.describe(view, now)
            said = self.ship_engine.feed(shipview.ship_frame(view, now), [], now)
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
            if not (self.on and c and key in self._seconds and self.family_on(str(c.get("family")))):
                return False
            self.player.say(self._play_file(key), self._seconds[key], priority)
            self.last_said = (key, time.time())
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
            for c in self.published:
                if c.get("says"):
                    says.setdefault(str(c.get("family")), []).append(str(c["says"]))
            return {
                "on": self.on,
                "whole_ship": self.whole_ship,
                "ship": self.ship_state,
                "volume": self.volume,
                "can_play": self.player.available,
                "error": self.error,
                "synced_ago": round(time.time() - self.synced_at) if self.synced_at else None,
                "count": len(self.published),
                "families": [{
                    "key": f.get("key"), "label": f.get("label"), "group": f.get("group"),
                    "on": self.family_on(str(f.get("key"))),
                    "new": str(f.get("key")) not in self.known,
                    "says": says.get(str(f.get("key")), [])[:3],
                } for f in self.families],
                "last": {"key": self.last_said[0], "ago": round(time.time() - self.last_said[1])} if self.last_said else None,
            }
