"""Bindings that changed, and not from Link (0.61.0): a patch, another program, a reset, or the player in the game.

Per channel Link keeps the bindings the player last knew of (game/known_bindings.json): as they were when Link first
saw them, with what Link itself has written since and what the player said yes to. manager.changed() compares the
game's file with it. Kept beside the backups and not taken from them, so it works with backups off too."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from .paths import sub


class Known:
    """channel -> guard.rebinds() of the bindings the player knows of."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (sub("game") / "known_bindings.json")
        self.lock = threading.RLock()
        self.turn = 0                 # goes up with every change, for what is worked out from it
        self.of: dict[str, dict[tuple, tuple]] = {}
        try:
            for ch, lines in json.loads(self.path.read_text(encoding="utf-8")).items():
                self.of[ch] = {tuple(k.split("|")): tuple(v) for k, v in lines.items()}
        except (OSError, ValueError, TypeError, AttributeError):
            self.of = {}

    def get(self, channel: str) -> dict[tuple, tuple] | None:
        with self.lock:
            rb = self.of.get(channel)
            return None if rb is None else dict(rb)

    def set(self, channel: str, rb: dict | None) -> None:
        """None forgets the channel: the next look at the game's file is taken as known."""
        with self.lock:
            if rb is None:
                self.of.pop(channel, None)
            else:
                self.of[channel] = dict(rb)
            self.turn += 1
            tmp = self.path.with_suffix(".tmp")
            try:
                tmp.write_text(json.dumps({ch: {"|".join(k): list(v) for k, v in x.items()} for ch, x in self.of.items()}), encoding="utf-8")
                tmp.replace(self.path)
            except OSError:           # kept in memory, and asked again after a restart at worst
                pass

    def wrote(self, channel: str, old: dict, new: dict) -> None:
        """Link wrote: only those lines are known now. What somebody else changed before that is still told."""
        with self.lock:
            rb = self.get(channel)
            if rb is None:
                return
            for k in set(old) | set(new):
                if old.get(k) != new.get(k):
                    if k in new:
                        rb[k] = new[k]
                    else:
                        rb.pop(k, None)
            self.set(channel, rb)
