"""The voice engine: radio-style nets over LiveKit, in a process of its own.

7HillsLink.exe starts a second copy of itself with --voice-engine <port> <secret>, so the
audio never waits for screen reading or uploads in the main process. The two talk over a
socket on 127.0.0.1, one JSON object per line; the engine first sends the secret, and it
quits when the socket closes, so it never outlives the client.

The main process (voicenet.py) decides which nets to be in, with tokens and keys from
7Net. This process:

  * keeps one LiveKit room per net, end-to-end encrypted with the net's key;
  * publishes the microphone into a net only while its talk button is held (the track is
    muted otherwise, so nothing is sent);
  * plays every net, the voice callouts and a short radio click on the chosen headphones;
  * reads the talk buttons (pttinput.py) and learns new ones for Settings.

Messages in:  config, join, leave, volume, bindings, learn, ptt, play, stop_sound, loop, stop_ai, deafen, tone, quit
Messages out: hello, state (about 5 a second), learned, action, hold, log
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import socket
import sys
import threading
import time
import wave

RATE = 48000
FRAME = 480                 # 10 ms, what the audio processing works on
MAX_BUF = RATE * 4 // 10    # at most 400 ms waiting per sound source; older audio is dropped
STATE_EVERY = 0.2
CLICK_GAIN = 0.18


def _np():
    import numpy as np
    return np


class Mixer:
    """Adds up the sound sources for the headphones. Thread-safe: the audio callback reads
    from another thread than the one that pushes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bufs: dict[str, bytearray] = {}
        self._group: dict[str, str] = {}
        # Sounds that repeat until they are taken away (0.32.0: the callouts' warning tones):
        # sid -> [samples (int16), where the next pull starts], played under everything else.
        self._loops: dict[str, list] = {}
        self.gains: dict[str, float] = {}   # group -> gain
        self.pans: dict[str, str] = {}      # net id -> "left" | "right" (both ears when missing)
        self.master = 0.85                  # the Voices slider applies to the nets only
        # Mute comms (0.30.0): what other players say goes silent: every net ("net:<id>") and their
        # radio clicks ("rx:<id>"). Callouts, the AI and channel names still play. (From 0.30.2 the
        # engine also sends nothing while muted.)
        self.deaf = False

    def push(self, sid: str, group: str, pcm: bytes, replace: bool = False, keep: bool = False) -> None:
        """`keep`: add to what is waiting and drop nothing (the AI's answer, sentence after sentence)."""
        with self._lock:
            buf = self._bufs.get(sid)
            if buf is None or replace:
                buf = self._bufs[sid] = bytearray()
                self._group[sid] = group
            buf.extend(pcm)
            over = len(buf) - MAX_BUF * 2
            if over > 0 and not replace and not keep:
                del buf[:over + (over & 1)]

    def drop(self, sid: str) -> None:
        with self._lock:
            self._bufs.pop(sid, None)
            self._group.pop(sid, None)

    def drop_group(self, group: str) -> None:
        with self._lock:
            for sid in [s for s, g in self._group.items() if g == group]:
                self._bufs.pop(sid, None)
                self._group.pop(sid, None)

    def busy(self, sid: str) -> bool:
        with self._lock:
            return bool(self._bufs.get(sid)) or sid in self._loops

    def set_loop(self, sid: str, group: str, pcm: bytes | None) -> None:
        """Repeat `pcm` (16-bit mono at RATE) until set_loop(sid, group, None). Replacing a loop
        with the same sound keeps its place, so the tone does not restart."""
        np = _np()
        with self._lock:
            if not pcm:
                self._loops.pop(sid, None)
                return
            a = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype=np.int16).copy()
            if len(a) == 0:
                self._loops.pop(sid, None)
                return
            old = self._loops.get(sid)
            if old is not None and len(old[0]) == len(a) and np.array_equal(old[0], a):
                return
            self._loops[sid] = [a, 0]
            self._group[sid] = group

    def _loop_chunk(self, np, a, pos: int, n: int):
        """n samples of a looped sound from `pos`, and where the next chunk starts."""
        idx = (np.arange(n) + pos) % len(a)
        return a[idx].astype(np.float32), (pos + n) % len(a)

    def _pan(self, group: str) -> str:
        # "net:<id>" is the net's voices, "rx:<id>" others starting and stopping there, "fx:<id>"
        # your own talk sound on that net.
        _, _, nid = group.partition(":")
        return self.pans.get(nid, "both") if group.startswith(("net:", "rx:", "fx:")) else "both"

    def pull(self, n: int):
        """Mono, for one-channel headphones: which ear a net is in does not apply."""
        return self._mix(n, False)

    def pull_stereo(self, n: int):
        """(n, 2): a net set to the left ear plays only in the left earcup, and so on."""
        return self._mix(n, True)

    def _mix(self, n: int, stereo: bool):
        np = _np()
        out = np.zeros((n, 2) if stereo else n, dtype=np.float32)
        with self._lock:
            for sid, lp in list(self._loops.items()):
                chunk, lp[1] = self._loop_chunk(np, lp[0], lp[1], n)
                gain = self.gains.get(self._group.get(sid, ""), 1.0)
                if stereo:
                    out[:, 0] += chunk * gain
                    out[:, 1] += chunk * gain
                else:
                    out += chunk * gain
            for sid, buf in list(self._bufs.items()):
                if not buf:
                    continue
                take = min(len(buf), n * 2)
                take -= take & 1
                chunk = np.frombuffer(bytes(buf[:take]), dtype=np.int16).astype(np.float32)
                del buf[:take]
                group = self._group.get(sid, "")
                gain = self.gains.get(group, 1.0)
                if group.startswith("net:"):
                    gain *= self.master
                if self.deaf and group.startswith(("net:", "rx:")):
                    gain = 0.0
                if not stereo:
                    out[: len(chunk)] += chunk * gain
                    continue
                pan = self._pan(group)
                if pan != "right":
                    out[: len(chunk), 0] += chunk * gain
                if pan != "left":
                    out[: len(chunk), 1] += chunk * gain
        np.clip(out, -32768, 32767, out=out)
        return out.astype(np.int16)


def _click(np, rising: bool) -> bytes:
    """A short radio click: a 1.4 kHz blip (higher when someone starts) that fades out in 45 ms."""
    n = int(RATE * 0.045)
    t = np.arange(n, dtype=np.float32) / RATE
    f = 1500.0 if rising else 1150.0
    wave_ = np.sin(2 * math.pi * f * t) * np.exp(-t * 70.0) * 32767 * CLICK_GAIN
    return wave_.astype(np.int16).tobytes()


def _blip(np, f: float, sec: float, decay: float):
    t = np.arange(int(RATE * sec), dtype=np.float32) / RATE
    env = np.minimum(1.0, t / 0.003) * np.exp(-t * decay) * np.minimum(1.0, (sec - t) / 0.006)
    return np.sin(2 * math.pi * f * t) * env


def _talk_sound(np, on: bool) -> bytes:
    """Your own talk button ("Fighter comm", chosen 2026-12-07): a double 1.6 kHz blip when you
    start sending, one low 900 Hz blip when you stop. Others starting and stopping keep _click."""
    if on:
        wave_ = np.concatenate([_blip(np, 1600.0, 0.035, 40.0), np.zeros(int(RATE * 0.03), dtype=np.float32),
                                _blip(np, 1600.0, 0.035, 40.0)])
    else:
        wave_ = _blip(np, 900.0, 0.09, 25.0)
    return (wave_ / max(1e-9, float(np.abs(wave_).max())) * 32767 * CLICK_GAIN).astype(np.int16).tobytes()


def _sends(ready: bool, muted: bool, held: bool, since_held: float, release_s: float) -> bool:
    """Is the mic sent in a net now? While its talk button is held, and for the release delay after;
    never while comms are muted (0.30.2), not even in the release delay of a press before muting."""
    return ready and not muted and (held or since_held < release_s)


def _ui_tone(np, kind: str, level: float = 0.0) -> bytes:
    """The comms keys' own sounds (0.30.0). "mute": two blips falling (1.2 kHz, then 750 Hz);
    "unmute": the same rising. They stand in until 7Net's spoken "Comms muted" is here.
    "level": one short tick for Comms - and +, higher the louder (500 Hz at 0, 1.55 kHz at 150),
    twice at either end."""
    gap = np.zeros(int(RATE * 0.03), dtype=np.float32)
    if kind in ("mute", "unmute"):
        hi, lo = _blip(np, 1200.0, 0.04, 35.0), _blip(np, 750.0, 0.06, 30.0)
        wave_ = np.concatenate([hi, gap, lo] if kind == "mute" else [_blip(np, 750.0, 0.04, 35.0), gap, _blip(np, 1200.0, 0.06, 30.0)])
    else:
        lv = max(0.0, min(1.0, float(level)))
        tick = _blip(np, 500.0 + 1050.0 * lv, 0.035, 40.0)
        wave_ = np.concatenate([tick, gap, tick]) if lv <= 0.001 or lv >= 0.999 else tick
    return (wave_ / max(1e-9, float(np.abs(wave_).max())) * 32767 * CLICK_GAIN).astype(np.int16).tobytes()


def _read_wav(path: str) -> bytes:
    """A 16-bit PCM WAV as 48 kHz mono samples."""
    np = _np()
    with wave.open(path, "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width != 2:
        raise ValueError("not 16-bit")
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if rate != RATE and len(a):
        m = int(len(a) * RATE / rate)
        a = np.interp(np.linspace(0, len(a) - 1, m), np.arange(len(a)), a)
    return a.astype(np.int16).tobytes()


class Net:
    def __init__(self, nid: str) -> None:
        self.id = nid
        self.room = None
        self.source = None
        self.track = None
        self.can_talk = False
        self.version = ""
        self.volume = 1.0
        self.state = "connecting"
        self.error: str | None = None
        self.talking: dict[str, str] = {}     # identity -> name, while their mic is unmuted
        self.people = 0
        self.pumps: dict[str, asyncio.Task] = {}
        self.task: asyncio.Task | None = None
        self.talk_on = False


class Engine:
    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self._send_lock = threading.Lock()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.mixer = Mixer()
        self.nets: dict[str, Net] = {}
        self.bindings: dict[str, dict] = {}
        # Buttons that are no talk button (0.22.0): "next" and "prev" step the active channel. A press
        # is reported once, as {"op": "action", "key": ...}; voicenet.py does the stepping.
        self.actions: dict[str, dict] = {}
        self._action_held: set[str] = set()
        # Buttons whose press AND release are reported (0.23.0): "ai" is the talk key for the 7Net
        # AI. {"op": "hold", "key": ..., "down": ...}; aivoice.py listens and asks.
        self.holds: dict[str, dict] = {}
        self._hold_down: set[str] = set()
        self.inputs = None
        self.deck_down: set[str] = set()
        self.release_s = 0.15
        self.click = True                   # your own blips when you start and stop sending
        self.rx_click = True                # the click when someone else does (0.30.2)
        self.noise = True
        self.hear_self = False
        self.input_name: str | None = None
        self.output_name: str | None = None
        self.level = 0.0
        self.error: str | None = None
        self.mic_error: str | None = None
        self.out_error: str | None = None
        self.learning = None
        self._held_at: dict[str, float] = {}
        self._muted_press: set[str] = set()    # talk buttons held while muted, told once per press (0.30.2)
        self._mic_q: asyncio.Queue | None = None
        self._in_stream = None
        self._out_stream = None
        self._apm = None
        self._quit: asyncio.Event | None = None
        self._dirty = True
        self._devices: dict = {"inputs": [], "outputs": []}
        self._acc = b""

    # ------------------------------------------------------------ talking to the client

    def send(self, msg: dict) -> None:
        data = (json.dumps(msg, separators=(",", ":")) + "\n").encode()
        with self._send_lock:
            try:
                self.sock.sendall(data)
            except OSError:
                pass

    def _reader(self) -> None:
        buf = b""
        while True:
            try:
                chunk = self.sock.recv(65536)
            except OSError:
                chunk = b""
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if self.loop:
                    self.loop.call_soon_threadsafe(self.handle, msg)
        if self.loop and self._quit:
            self.loop.call_soon_threadsafe(self._quit.set)

    # ------------------------------------------------------------ devices

    def _hostapi(self):
        """On Windows DirectSound: full device names, and it converts the sample rate itself."""
        import sounddevice as sd
        apis = sd.query_hostapis()
        for i, a in enumerate(apis):
            if a.get("name") == "Windows DirectSound":
                return i, a
        i = sd.default.hostapi
        return i, apis[i]

    def _list_devices(self) -> dict:
        try:
            import sounddevice as sd
            h, api = self._hostapi()
            ins, outs = [], []
            for idx in api.get("devices", []):
                d = sd.query_devices(idx)
                name = d.get("name", "")
                if name.startswith("Primary Sound"):
                    continue
                if d.get("max_input_channels", 0) > 0:
                    ins.append(name)
                if d.get("max_output_channels", 0) > 0:
                    outs.append(name)
            return {"inputs": ins, "outputs": outs}
        except Exception as e:  # noqa: BLE001
            return {"inputs": [], "outputs": [], "error": str(e)}

    def _device(self, name: str | None, kind: str):
        import sounddevice as sd
        h, api = self._hostapi()
        if name:
            for idx in api.get("devices", []):
                d = sd.query_devices(idx)
                if d.get("name") == name and d.get(f"max_{kind}_channels", 0) > 0:
                    return idx, d
        idx = api.get(f"default_{kind}_device", -1)
        if idx is None or idx < 0:
            idx = sd.default.device[0 if kind == "input" else 1]
        return idx, sd.query_devices(idx)

    def _open_output(self) -> None:
        self._close_output()
        try:
            import sounddevice as sd
            np = _np()
            idx, d = self._device(self.output_name, "output")
            channels = 2 if d.get("max_output_channels", 1) >= 2 else 1

            def cb(outdata, frames, time_info, status):  # noqa: ARG001
                if channels >= 2:
                    outdata[:, :2] = self.mixer.pull_stereo(frames)
                    return
                outdata[:, 0] = self.mixer.pull(frames)

            self._out_stream = sd.OutputStream(samplerate=RATE, channels=channels, dtype="int16", device=idx,
                                               blocksize=FRAME * 2, latency="low", callback=cb)
            self._out_stream.start()
            self.out_error = None
        except Exception as e:  # noqa: BLE001
            self._out_stream = None
            self.out_error = "Headphones: " + str(e)
        self._dirty = True

    def _close_output(self) -> None:
        s, self._out_stream = self._out_stream, None
        if s:
            try:
                s.stop()
                s.close()
            except Exception:  # noqa: BLE001
                pass

    def _open_input(self) -> None:
        self._close_input()
        try:
            import sounddevice as sd
            from livekit import rtc
            np = _np()
            idx, _ = self._device(self.input_name, "input")
            self._apm = rtc.AudioProcessingModule(noise_suppression=self.noise, high_pass_filter=True,
                                                  auto_gain_control=True) if self.noise else None
            loop = self.loop

            def cb(indata, frames, time_info, status):  # noqa: ARG001
                self._acc += bytes(indata[:, 0].tobytes())
                while len(self._acc) >= FRAME * 2:
                    pcm, self._acc = self._acc[: FRAME * 2], self._acc[FRAME * 2:]
                    if self._apm is not None:
                        try:
                            f = rtc.AudioFrame(pcm, RATE, 1, FRAME)
                            self._apm.process_stream(f)
                            pcm = bytes(f.data.cast("B"))
                        except Exception:  # noqa: BLE001
                            pass
                    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
                    rms = float(np.sqrt(np.mean(a * a))) if len(a) else 0.0
                    db = 20 * math.log10(max(rms, 1.0) / 32768.0)
                    self.level = max(self.level * 0.85, min(1.0, max(0.0, (db + 60) / 60)))
                    if self.hear_self:
                        self.mixer.push("self", "self", pcm)
                    if self._mic_q is not None and loop is not None:
                        loop.call_soon_threadsafe(self._mic_put, pcm)

            self._in_stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", device=idx,
                                             blocksize=FRAME, latency="low", callback=cb)
            self._in_stream.start()
            self.mic_error = None
        except Exception as e:  # noqa: BLE001
            self._in_stream = None
            self.mic_error = "Microphone: " + str(e)
        self._dirty = True

    def _close_input(self) -> None:
        s, self._in_stream = self._in_stream, None
        if s:
            try:
                s.stop()
                s.close()
            except Exception:  # noqa: BLE001
                pass

    def _mic_put(self, pcm: bytes) -> None:
        q = self._mic_q
        if q is None:
            return
        if any(n.talk_on for n in self.nets.values()):
            if q.qsize() > 20:
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(pcm)

    async def _mic_pump(self) -> None:
        from livekit import rtc
        assert self._mic_q is not None
        while True:
            pcm = await self._mic_q.get()
            for n in list(self.nets.values()):
                if n.talk_on and n.source is not None:
                    try:
                        await n.source.capture_frame(rtc.AudioFrame(pcm, RATE, 1, FRAME))
                    except Exception:  # noqa: BLE001
                        pass

    # ------------------------------------------------------------ nets

    async def _connect(self, n: Net, url: str, token: str, key_b64: str, can_talk: bool) -> None:
        from livekit import rtc
        try:
            key = base64.b64decode(key_b64)
            room = rtc.Room(loop=self.loop)
            n.room = room
            self._wire(n, room)
            opts = rtc.RoomOptions(auto_subscribe=True, encryption=rtc.E2EEOptions(
                key_provider_options=rtc.KeyProviderOptions(shared_key=key)))
            await room.connect(url, token, opts)
            n.state = "connected"
            n.error = None
            if can_talk:
                n.source = rtc.AudioSource(RATE, 1, queue_size_ms=200, loop=self.loop)
                n.track = rtc.LocalAudioTrack.create_audio_track("mic", n.source)
                await room.local_participant.publish_track(n.track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
                n.track.mute()
            n.people = len(room.remote_participants) + 1
            for p in room.remote_participants.values():
                for pub in p.track_publications.values():
                    if pub.kind == rtc.TrackKind.KIND_AUDIO and not pub.muted:
                        n.talking[p.identity] = p.name or p.identity
        except Exception as e:  # noqa: BLE001
            n.state = "failed"
            n.error = str(e)[:200]
        self._dirty = True

    def _wire(self, n: Net, room) -> None:
        from livekit import rtc
        np = _np()

        def sid(identity: str) -> str:
            return f"{n.id}|{identity}"

        async def pump(identity: str, track) -> None:
            stream = rtc.AudioStream(track, sample_rate=RATE, num_channels=1)
            try:
                async for ev in stream:
                    self.mixer.push(sid(identity), "net:" + n.id, bytes(ev.frame.data.cast("B")))
            finally:
                await stream.aclose()

        @room.on("track_subscribed")
        def _sub(track, pub, participant):  # noqa: ARG001
            if track.kind == rtc.TrackKind.KIND_AUDIO:
                old = n.pumps.pop(participant.identity, None)
                if old:
                    old.cancel()
                n.pumps[participant.identity] = asyncio.ensure_future(pump(participant.identity, track))

        @room.on("track_unsubscribed")
        def _unsub(track, pub, participant):  # noqa: ARG001
            t = n.pumps.pop(participant.identity, None)
            if t:
                t.cancel()
            self.mixer.drop(sid(participant.identity))
            n.talking.pop(participant.identity, None)
            self._dirty = True

        def talk(participant, on: bool) -> None:
            was = participant.identity in n.talking
            if on:
                n.talking[participant.identity] = participant.name or participant.identity
            else:
                n.talking.pop(participant.identity, None)
            if was != on and self.rx_click and n.volume > 0:      # no click from a net muted for you (0.39.6)
                self.mixer.push("rxclick", "rx:" + n.id, _click(np, on), replace=True)
            self._dirty = True

        @room.on("track_muted")
        def _muted(participant, pub):
            if pub.kind == rtc.TrackKind.KIND_AUDIO and participant.identity != room.local_participant.identity:
                talk(participant, False)

        @room.on("track_unmuted")
        def _unmuted(participant, pub):
            if pub.kind == rtc.TrackKind.KIND_AUDIO and participant.identity != room.local_participant.identity:
                talk(participant, True)

        @room.on("participant_connected")
        def _joined(participant):  # noqa: ARG001
            n.people = len(room.remote_participants) + 1
            self._dirty = True

        @room.on("participant_disconnected")
        def _left(participant):
            n.people = len(room.remote_participants) + 1
            n.talking.pop(participant.identity, None)
            self.mixer.drop(sid(participant.identity))
            self._dirty = True

        @room.on("reconnecting")
        def _reconnecting():
            n.state = "reconnecting"
            self._dirty = True

        @room.on("reconnected")
        def _reconnected():
            n.state = "connected"
            self._dirty = True

        @room.on("disconnected")
        def _gone(reason=None):  # noqa: ARG001
            if n.state != "leaving":
                n.state = "disconnected"
            self._dirty = True

    async def _leave(self, n: Net) -> None:
        n.state = "leaving"
        for t in n.pumps.values():
            t.cancel()
        n.pumps.clear()
        self.mixer.drop_group("net:" + n.id)
        room, n.room = n.room, None
        if room is not None:
            try:
                await room.disconnect()
            except Exception:  # noqa: BLE001
                pass
        n.source = n.track = None

    def _set_pan(self, nid: str, pan) -> None:
        if pan in ("left", "right"):
            self.mixer.pans[nid] = pan
        else:
            self.mixer.pans.pop(nid, None)

    async def join(self, msg: dict) -> None:
        nid = str(msg["net"])
        old = self.nets.get(nid)
        if old and old.version == msg.get("version") and old.can_talk == bool(msg.get("can_talk")) \
                and old.state in ("connecting", "connected", "reconnecting") and not msg.get("force"):
            old.volume = float(msg.get("volume", old.volume))
            self.mixer.gains["net:" + nid] = old.volume
            self._set_pan(nid, msg.get("pan"))
            return
        if old:
            self.nets.pop(nid, None)
            await self._leave(old)
        n = Net(nid)
        n.version = str(msg.get("version", ""))
        n.can_talk = bool(msg.get("can_talk"))
        n.volume = float(msg.get("volume", 1.0))
        self.mixer.gains["net:" + nid] = n.volume
        self._set_pan(nid, msg.get("pan"))
        self.nets[nid] = n
        self._dirty = True
        n.task = asyncio.ensure_future(self._connect(n, str(msg["url"]), str(msg["token"]), str(msg["key"]), n.can_talk))

    async def leave(self, nid: str) -> None:
        n = self.nets.pop(nid, None)
        if n:
            await self._leave(n)
        self._dirty = True

    # ------------------------------------------------------------ talk buttons

    async def _buttons(self) -> None:
        from .pttinput import Inputs, Learner, part_ids, suppressed
        inputs = self.inputs = Inputs()
        if inputs.sdl_error:
            self.send({"op": "log", "text": "joysticks through winmm only (first 32 buttons): " + inputs.sdl_error})
        elif inputs.dinput_error:
            self.send({"op": "log", "text": "joysticks through SDL, DirectInput did not open: " + inputs.dinput_error})
        np = _np()
        while True:
            now = time.monotonic()
            inputs.tick()
            if self.learning is not None:
                if self.learning == "start":
                    self.learning = Learner(inputs)
                    seen = inputs.devices()
                    self.send({"op": "log", "text": f"learning a talk button: {len(seen)} stick(s) seen"
                               + (" through " + (inputs.via or "winmm"))
                               + ("; " + ", ".join(f"{d['name']} ({d['buttons']})" for d in seen) if seen else "")})
                got = self.learning.poll()
                if got is not None:
                    self.learning = None
                    self.send({"op": "learned", "binding": None if got.get("kind") == "cancel" else got})
            # While a talk button is being learned, nothing talks from the keyboard or stick.
            # A net can have several talk buttons (a direct send: the Direct button and the
            # person's own binding). Per net, the held one with most parts counts.
            held_b: dict = {}
            if self.learning is None:
                for nid in self.nets:
                    bl = self.bindings.get(nid)
                    bl = bl if isinstance(bl, list) else [bl] if bl else []
                    hb = [b for b in bl if inputs.held(b)]
                    if hb:
                        held_b[nid] = max(hb, key=lambda b: len(part_ids(b)))
            keys_held = set(held_b) - suppressed(held_b, set(held_b))
            if self.learning is None:
                for key, b in self.actions.items():
                    if inputs.held(b):
                        if key not in self._action_held:
                            self._action_held.add(key)
                            self.send({"op": "action", "key": key})
                    else:
                        self._action_held.discard(key)
                for key, b in self.holds.items():
                    # The VC channel's talk key (0.64.0) is a talk button: F9 is not it while Ctrl+F9 talks in Party.
                    down = inputs.held(b) and not (key == "vc" and any(part_ids(b) < part_ids(o) for o in held_b.values()))
                    if down != (key in self._hold_down):
                        (self._hold_down.add if down else self._hold_down.discard)(key)
                        self.send({"op": "hold", "key": key, "down": down})
            muted = self.mixer.deaf
            for nid, n in self.nets.items():
                held = nid in self.deck_down or nid in keys_held
                # Mute comms is silence both ways (0.30.2): a talk button sends nothing while muted.
                # Link is told once per press, so the window can show why.
                if held and muted:
                    if nid not in self._muted_press:
                        self._muted_press.add(nid)
                        self.send({"op": "muted_talk"})
                    held = False
                elif not held:
                    self._muted_press.discard(nid)
                if held:
                    self._held_at[nid] = now
                on = _sends(n.can_talk and n.track is not None and n.state == "connected", muted, held,
                            now - self._held_at.get(nid, -99.0), self.release_s)
                if on != n.talk_on:
                    n.talk_on = on
                    try:
                        if on:
                            n.track.unmute()
                        else:
                            n.track.mute()
                    except Exception:  # noqa: BLE001
                        pass
                    if self.click:
                        self.mixer.push("click", "fx:" + nid, _talk_sound(np, on), replace=True)
                    self._dirty = True
            await asyncio.sleep(0.01)

    # ------------------------------------------------------------ messages

    def handle(self, msg: dict) -> None:
        op = msg.get("op")
        try:
            if op == "config":
                self.click = bool(msg.get("click", True))
                self.rx_click = bool(msg.get("rx_click", self.click))
                self.release_s = max(0.0, min(1.0, float(msg.get("release_ms", 150)) / 1000))
                self.mixer.master = max(0.0, min(1.5, float(msg.get("voices", 0.85))))
                self.hear_self = bool(msg.get("hear_self", False))
                if not self.hear_self:
                    self.mixer.drop("self")
                noise = bool(msg.get("noise", True))
                inp, outp = msg.get("input") or None, msg.get("output") or None
                if inp != self.input_name or noise != self.noise or self._in_stream is None:
                    self.input_name, self.noise = inp, noise
                    self._open_input()
                if outp != self.output_name or self._out_stream is None:
                    self.output_name = outp
                    self._open_output()
                self._dirty = True
            elif op == "join":
                asyncio.ensure_future(self.join(msg))
            elif op == "leave":
                asyncio.ensure_future(self.leave(str(msg.get("net"))))
            elif op == "volume":
                nid = str(msg.get("net"))
                if nid in self.nets:
                    self.nets[nid].volume = float(msg.get("volume", 1.0))
                    self.mixer.gains["net:" + nid] = self.nets[nid].volume
                    self._set_pan(nid, msg.get("pan"))
            elif op == "bindings":
                self.bindings = {str(k): v for k, v in (msg.get("map") or {}).items()
                                 if isinstance(v, dict) or (isinstance(v, list) and all(isinstance(x, dict) for x in v))}
                self.actions = {str(k): v for k, v in (msg.get("actions") or {}).items() if isinstance(v, dict)}
                self.holds = {str(k): v for k, v in (msg.get("holds") or {}).items() if isinstance(v, dict)}
                self._hold_down &= set(self.holds)       # gone while it was held: counted from the start if it comes back
            elif op == "learn":
                self.learning = "start" if msg.get("on") else None
            elif op == "ptt":
                nid = str(msg.get("net"))
                if msg.get("down"):
                    self.deck_down.add(nid)
                else:
                    self.deck_down.discard(nid)
            elif op == "play":
                pcm = _read_wav(str(msg["path"]))
                if msg.get("ai"):
                    # A sentence of the 7Net AI's answer (0.23.0): queued behind the one before it,
                    # at the callouts' volume.
                    self.mixer.gains["fx:__ai"] = self.mixer.gains.get("callouts", 1.0)
                    self.mixer.push("ai", "fx:__ai", pcm, keep=True)
                elif msg.get("ui"):
                    # "Comms muted" / "Comms unmuted" (0.30.0): both ears, at the callouts' volume.
                    self.mixer.gains["fx:__ui"] = self.mixer.gains.get("callouts", 1.0)
                    self.mixer.push("ui", "fx:__ui", pcm, replace=True)
                elif msg.get("name"):
                    # The spoken name of the active channel (0.22.1): a source of its own, at the
                    # callouts' volume, in the ear the member chose for it.
                    self.mixer.gains["fx:__name"] = self.mixer.gains.get("callouts", 1.0)
                    self._set_pan("__name", msg.get("pan"))
                    self.mixer.push("name", "fx:__name", pcm, replace=True)
                else:
                    self.mixer.push("callout", "callouts", pcm, replace=True)
            elif op == "stop_sound":
                self.mixer.drop("callout")
            elif op == "loop":
                # A callout warning tone that repeats until it is taken away (0.32.0), under the
                # spoken callouts, at the callouts' volume.
                path = msg.get("path")
                self.mixer.set_loop("warn", "callouts", _read_wav(str(path)) if path else None)
            elif op == "stop_ai":
                self.mixer.drop("ai")
            elif op == "deafen":
                self.mixer.deaf = bool(msg.get("on"))
                if self.mixer.deaf:
                    for g in [g for g in set(self.mixer._group.values()) if g.startswith(("net:", "rx:"))]:
                        self.mixer.drop_group(g)        # nothing already waiting plays on
                self._dirty = True
            elif op == "tone":
                self.mixer.gains["fx:__ui"] = 1.0
                self.mixer.push("ui", "fx:__ui", _ui_tone(_np(), str(msg.get("kind")), float(msg.get("level") or 0)), replace=True)
            elif op == "devices":
                self._devices = self._list_devices()
                self._dirty = True
            elif op == "quit":
                if self._quit:
                    self._quit.set()
        except Exception as e:  # noqa: BLE001
            self.send({"op": "log", "text": f"{op}: {e}"})

    def state(self) -> dict:
        return {
            "op": "state",
            "level": round(self.level, 3),
            "deaf": self.mixer.deaf,
            "mic_error": self.mic_error,
            "out_error": self.out_error,
            "devices": self._devices,
            "joysticks": self.inputs.devices() if self.inputs else [],
            "callout_playing": self.mixer.busy("callout"),
            "tone_looping": self.mixer.busy("warn"),
            "ai_playing": self.mixer.busy("ai"),
            "nets": {nid: {
                "state": n.state, "error": n.error, "people": n.people, "me": n.talk_on, "can_talk": n.can_talk,
                "talking": sorted(set(n.talking.values())), "version": n.version,
                "talking_ids": {i: nm for i, nm in n.talking.items()},
            } for nid, n in self.nets.items()},
        }

    async def run(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._quit = asyncio.Event()
        self._mic_q = asyncio.Queue()
        threading.Thread(target=self._reader, name="voice-ipc", daemon=True).start()
        self._devices = self._list_devices()
        self.send({"op": "hello", "devices": self._devices})
        tasks = [asyncio.ensure_future(self._mic_pump()), asyncio.ensure_future(self._buttons())]
        last_level = -1.0
        last_sent = 0.0
        while not self._quit.is_set():
            try:
                await asyncio.wait_for(self._quit.wait(), STATE_EVERY)
            except asyncio.TimeoutError:
                pass
            now = time.monotonic()
            if self._dirty or abs(self.level - last_level) > 0.02 or now - last_sent > 2.0:
                self._dirty = False
                last_level = self.level
                last_sent = now
                self.send(self.state())
            self.level *= 0.9
        for t in tasks:
            t.cancel()
        for n in list(self.nets.values()):
            await self._leave(n)
        self._close_input()
        self._close_output()


def selftest(out_path) -> int:
    """For the build (--voice-selftest): the LiveKit library, its encryption and the sound
    library load inside the exe. Writes voice-test.json; exit 0 when LiveKit works."""
    result: dict = {"ok": False}
    try:
        from livekit import rtc

        async def go() -> None:
            src = rtc.AudioSource(RATE, 1)
            track = rtc.LocalAudioTrack.create_audio_track("test", src)
            await src.capture_frame(rtc.AudioFrame(b"\0\0" * FRAME, RATE, 1, FRAME))
            rtc.Room(loop=asyncio.get_running_loop())
            rtc.E2EEOptions(key_provider_options=rtc.KeyProviderOptions(shared_key=b"k" * 32))
            apm = rtc.AudioProcessingModule(noise_suppression=True, high_pass_filter=True)
            apm.process_stream(rtc.AudioFrame(b"\0\0" * FRAME, RATE, 1, FRAME))
            result["track"] = track.name

        asyncio.run(go())
        result["livekit"] = True
        result["click_bytes"] = len(_click(_np(), True))
        result["talk_sound_bytes"] = len(_talk_sound(_np(), True)) + len(_talk_sound(_np(), False))
        result["ui_tone_bytes"] = len(_ui_tone(_np(), "mute")) + len(_ui_tone(_np(), "level", 1.0))
        if sys.platform == "win32":             # SDL2 for the sticks must load inside the exe
            from .pttinput import Inputs
            ins = Inputs()
            if ins.sdl_error:
                raise RuntimeError("SDL2: " + ins.sdl_error)
            ins.tick()
            result["joysticks"] = len(ins.devices())
            result["sticks_via"] = ins.via             # 0.35.0: DirectInput, SDL only as the fallback
            result["dinput_error"] = ins.dinput_error
        try:
            import sounddevice as sd
            result["portaudio"] = sd.get_portaudio_version()[1]
            result["devices"] = len(sd.query_devices())
        except Exception as e:  # noqa: BLE001 - a runner without sound devices is fine
            result["sound_error"] = str(e)
        result["ok"] = True
    except Exception as e:  # noqa: BLE001
        result["error"] = f"{type(e).__name__}: {e}"
    try:
        out_path.write_text(json.dumps(result), encoding="utf-8")
    except OSError:
        pass
    return 0 if result["ok"] else 1


def main(port: int, secret: str) -> int:
    sock = socket.create_connection(("127.0.0.1", int(port)), timeout=10)
    sock.settimeout(None)
    sock.sendall((secret + "\n").encode())
    try:
        asyncio.run(Engine(sock).run())
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), sys.argv[2]))
