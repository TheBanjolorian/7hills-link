"""Two short tones the client makes itself (0.20.0): a new chat message and a Dispatch ask.
Written once as small WAV files under the data folder and played by the callout player
(voice.Player), so they follow the headphones chosen for voice."""
from __future__ import annotations

import array
import math
import sys
import wave
from pathlib import Path

from .paths import data_dir

RATE = 24000
#          (Hz, seconds on, seconds of silence after)
TONES = {
    "chat": [(880.0, 0.06, 0.04), (1320.0, 0.08, 0.0)],
    "channel": [(1040.0, 0.05, 0.0)],
    # The 7Net AI took the question (aivoice.py).
    "heard": [(880.0, 0.11, 0.0)],
    # The AI talk key was pressed with no questions left in the 24 hours: two low notes, falling.
    "empty": [(440.0, 0.09, 0.05), (330.0, 0.16, 0.0)],
    "dispatch": [(700.0, 0.12, 0.05), (900.0, 0.12, 0.05), (1200.0, 0.2, 0.0)],
    # A stick dropped off USB during play (game/devwatch.py, 0.34.2): three notes, falling.
    "lost": [(880.0, 0.12, 0.06), (660.0, 0.12, 0.06), (440.0, 0.3, 0.0)],
}
LEVEL = 0.32


def samples(name: str) -> array.array:
    out = array.array("h")
    for hz, on, gap in TONES[name]:
        n = int(RATE * on)
        for i in range(n):
            fade = min(1.0, i / (RATE * 0.005), (n - i) / (RATE * 0.012))     # no clicks at the edges
            out.append(int(32767 * LEVEL * fade * math.sin(2 * math.pi * hz * i / RATE)))
        out.extend([0] * int(RATE * gap))
    return out


def tone_file(name: str, folder: Path | None = None) -> tuple[Path, float]:
    """The WAV of a tone (made on first use) and its length in seconds."""
    folder = folder or (data_dir() / "tones")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}-v1.wav"
    a = samples(name)
    if not path.exists():
        if sys.byteorder == "big":
            a.byteswap()
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(a.tobytes())
    return path, len(a) / RATE
