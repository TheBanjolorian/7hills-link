"""Bindings a patch has left behind.

The game keeps a binding under the section (action map) its action belongs to. When a patch moves an action to
another section, the player's line in actionmaps.xml is still about the old one: it does nothing, and the game does
not say so. 5.0 did this to the door and port commands (from the cockpit and the ground vehicle to the seats) and to
the two that change remote turret.

The game's own list (catalogue.py) tells where every action is now, as long as it comes from the same version as the
game in the folder. With a list from 4.10 beside a game from 5.0 nothing is said about any line: what is not in that
list may be new.

A binding is one line for each action and device type. line() is that line where the game has the action now, so an
old line and the new one that takes its place are the same line to everything that shows, changes or undoes them.
"""

from __future__ import annotations

MOVED, GONE = "moved", "gone"


class Places:
    """Where the game has every action, in one channel. pairs: {(action map, action): its row in the game's list}.
    listed, game: the versions ("5.0") of that list and of the game in the folder."""

    def __init__(self, pairs: dict | None = None, listed: str | None = None, game: str | None = None) -> None:
        self.pairs, self.listed, self.game = pairs or {}, listed or "", game or ""
        self.sure = bool(self.pairs and self.game) and self.listed == self.game
        self._maps: dict[str, list[str]] = {}
        for actionmap, action in self.pairs:
            self._maps.setdefault(action, []).append(actionmap)

    @property
    def other(self) -> bool:
        """The list comes from another version of the game than the one in the folder."""
        return bool(self.pairs and self.listed and self.game) and self.listed != self.game

    def old(self, actionmap: str, action: str) -> str:
        """"" when the game has the action there, or Link cannot tell. MOVED: it is in one other section now. GONE: the
        game has no such action, or has it in several others, and then none of them is where this one went."""
        if not self.sure or (actionmap, action) in self.pairs:
            return ""
        return MOVED if len(self._maps.get(action, ())) == 1 else GONE

    def home(self, actionmap: str, action: str) -> str:
        """The section the action is in now: another one only when it has moved."""
        return self._maps[action][0] if self.old(actionmap, action) == MOVED else actionmap

    def line(self, key: tuple) -> tuple[str, str, str]:
        """(section, action, device type) of a line, where the game has the action now."""
        return self.home(key[0], key[1]), key[1], key[2]

    def words(self, actionmap: str, action: str) -> str:
        old = self.old(actionmap, action)
        return f"Moved, does nothing in {self.game}" if old == MOVED else f"Not in {self.game}, does nothing" if old else ""

    # ---- a file's bindings. rb: guard.rebinds(), {(section, action, device type): (input, press type, taps)}

    def left(self, rb: dict, line: tuple) -> list[tuple]:
        """The old lines of this one."""
        return [k for k in rb if self.old(k[0], k[1]) == MOVED and self.line(k) == tuple(line)]

    def counting(self, rb: dict) -> dict:
        """Without what has moved: those lines do nothing."""
        return {k: v for k, v in rb.items() if self.old(k[0], k[1]) != MOVED}

    def today(self, rb: dict) -> dict:
        """As it would be written now: what has moved stands where the game has it, unless something is there already."""
        out = self.counting(rb)
        for k, v in rb.items():
            out.setdefault(self.line(k), v)
        return out

    def shown(self, bindings: list) -> list[tuple]:
        """(binding, old()) for each of a file's bindings, once. Left out: an old line when the action has a line of its
        own where the game has it now, and the second of two that say the same (the doors of a ship and of a ground
        vehicle are one action since 5.0)."""
        def line(b):
            return self.line((b.actionmap, b.action, (b.input or "")[:2].lower()))
        have = {line(b) for b in bindings if not self.old(b.actionmap, b.action)}
        out, seen = [], set()
        for b in bindings:
            old = self.old(b.actionmap, b.action)
            if old == MOVED:
                k = (line(b), (b.input or "").lower())
                if k[0] in have or k in seen:
                    continue
                seen.add(k)
            out.append((b, old))
        return out
