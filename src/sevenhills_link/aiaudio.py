"""Sound for talking to the 7Net AI when the voice engine is not the one doing it (aivoice.py).

  find_device()   the microphone or headphones picked on the Voice tab, by name, else the
                  Windows default: the same rule as the voice engine's
  MicFeed         the microphone as 16 kHz mono 16-bit blocks handed to a callback (the Azure
                  recognizer's push stream), so the AI listens on the microphone picked for the nets
  Player          plays WAV files one after the other on the headphones, for the answer when
                  Voice is off and the engine is not running

Everything here is opened only while the AI talk key is held or an answer is being read.
"""
from __future__ import annotations

import logging
import queue
import threading
import wave

log = logging.getLogger(__name__)

MIC_RATE = 16000


def resample(samples, rate: int, to: int):
    """A float or int16 numpy array of mono samples at `rate`, as int16 at `to`."""
    import numpy as np
    a = np.asarray(samples, dtype=np.float32)
    if rate != to and len(a):
        n = max(1, int(len(a) * to / rate))
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a)
    return np.clip(a, -32768, 32767).astype(np.int16)


def find_device(name: str | None, kind: str, sd=None):
    """(index, info) of the input or output device with this name, else the default one."""
    if sd is None:
        import sounddevice as sd
    devices = list(sd.query_devices())
    apis = list(sd.query_hostapis())
    # The engine lists the devices of one host API (WASAPI when it is there): look there first,
    # so the name means the same device here.
    order = sorted(range(len(apis)), key=lambda i: 0 if "WASAPI" in str(apis[i].get("name", "")) else 1)
    if name:
        for h in order:
            for idx in apis[h].get("devices", []):
                d = devices[idx]
                if d.get("name") == name and d.get(f"max_{kind}_channels", 0) > 0:
                    return idx, d
    idx = sd.default.device[0 if kind == "input" else 1]
    if idx is None or idx < 0:
        for h in order:
            idx = apis[h].get(f"default_{kind}_device", -1)
            if idx is not None and idx >= 0:
                break
    return idx, devices[idx]


class MicFeed:
    """The microphone, as 16 kHz mono 16-bit bytes to `write`, until close()."""

    def __init__(self, name: str | None, write, sd=None) -> None:
        if sd is None:
            import sounddevice as sd
        idx, info = find_device(name, "input", sd)
        self._write = write
        self._rate = MIC_RATE
        try:
            self._stream = sd.InputStream(device=idx, samplerate=MIC_RATE, channels=1, dtype="int16",
                                          blocksize=MIC_RATE // 10, callback=self._block)
        except Exception:  # noqa: BLE001
            # The device does not open at 16 kHz (WASAPI gives its own rate): take its rate and convert.
            self._rate = int(info.get("default_samplerate") or 48000)
            self._stream = sd.InputStream(device=idx, samplerate=self._rate, channels=1, dtype="int16",
                                          blocksize=self._rate // 10, callback=self._block)
        self._stream.start()

    def _block(self, indata, frames, when, status) -> None:
        try:
            mono = indata[:, 0]
            self._write((mono if self._rate == MIC_RATE else resample(mono, self._rate, MIC_RATE)).tobytes())
        except Exception:  # noqa: BLE001
            pass

    def close(self) -> None:
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:  # noqa: BLE001
            pass


class Player:
    """Plays WAV files in the order given, on the headphones picked on the Voice tab."""

    def __init__(self, output=lambda: None, sd=None) -> None:
        self._output = output           # the device name, read when a file starts
        self._sd = sd
        self._q: queue.Queue = queue.Queue()
        self._gen = 0
        self._busy = False
        self._lock = threading.Lock()

    def play(self, path: str) -> None:
        with self._lock:
            self._q.put((self._gen, str(path)))
            start, self._busy = not self._busy, True
        if start:
            threading.Thread(target=self._run, name="ai-play", daemon=True).start()

    def stop(self) -> None:
        """Drop what is waiting and end what is playing."""
        self._gen += 1

    def playing(self) -> bool:
        return self._busy

    def _run(self) -> None:
        while True:
            try:
                gen, path = self._q.get(timeout=0.3)
            except queue.Empty:
                with self._lock:
                    if self._q.empty():
                        self._busy = False
                        return
                continue
            if gen != self._gen:
                continue
            try:
                self._one(gen, path)
            except Exception as e:  # noqa: BLE001
                log.warning("ai voice: playing %s: %s", path, e)

    def _one(self, gen: int, path: str) -> None:
        sd = self._sd
        if sd is None:
            import sounddevice as sd
        with wave.open(path, "rb") as w:
            ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(n)
        if width != 2:
            raise ValueError("not 16-bit")
        idx, _ = find_device(self._output(), "output", sd)
        step = max(1, rate // 10) * ch * 2          # a tenth of a second at a time, so Stop is quick
        with sd.RawOutputStream(device=idx, samplerate=rate, channels=ch, dtype="int16") as out:
            for at in range(0, len(raw), step):
                if gen != self._gen:
                    return
                out.write(raw[at:at + step])
