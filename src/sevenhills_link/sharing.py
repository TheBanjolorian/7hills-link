"""What the member has chosen under Telemetry (until 0.62.0: Sharing), and when no telemetry may leave this PC (0.57.0).

Off, Online or Full is kept on 7Net, so one choice holds for all of the member's PCs. Until 0.56.0 Off
only hid them: Link sent their ship and health all the same, for their own Live page. Now Off sends
none of it (decided 2026-12-27), and neither does any choice while the owner has stopped sharing for
everyone.

7Net is asked when Link starts and every half minute after. Until it has answered, the last answer
counts, which is kept in share.json; and with none there, on a new PC, no telemetry goes.

Home shows it as one switch, on or off, with Online only or Ship and health (full) beside it (0.62.0).
What the member had before Off is kept here, so that switching on again gives the same.
"""

from __future__ import annotations

import json
from pathlib import Path

MODES = ("off", "online", "full")


def mode_in(settings: dict | None) -> str | None:
    """The choice in 7Net's settings, or None when they hold none."""
    if not isinstance(settings, dict):
        return None
    if settings.get("share_mode") in MODES:
        return settings["share_mode"]
    return None if settings.get("share_org") is None else "full" if settings["share_org"] else "online"


class Choice:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.mode: str | None = None      # None: 7Net has never said
        self.on_mode = "online"           # what On means for this member: the last choice that was not Off
        self.paused = False               # the owner has stopped all sharing
        self.turning_off = False          # Off was pressed just now and 7Net has not answered yet
        try:
            kept = json.loads(self.path.read_text(encoding="utf-8"))
            if kept.get("mode") in MODES:
                self.mode, self.paused = kept["mode"], kept.get("paused") is True
                self.on_mode = self.mode if self.mode != "off" else "full" if kept.get("on") == "full" else "online"
        except (OSError, ValueError, AttributeError):
            pass

    def told(self, settings: dict | None, paused=None) -> None:
        """7Net's answer. One without a choice in it changes nothing."""
        mode = mode_in(settings)
        if mode is None:
            return
        if (mode, paused is True) == (self.mode, self.paused):
            return
        self.mode, self.paused = mode, paused is True
        if mode != "off":
            self.on_mode = mode
        try:
            self.path.write_text(json.dumps({"mode": self.mode, "paused": self.paused, "on": self.on_mode}), encoding="utf-8")
        except OSError:
            pass

    def forget(self) -> None:
        """The PC was unlinked: the next member to link it has their own choice."""
        self.mode, self.on_mode, self.paused, self.turning_off = None, "online", False, False
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def stopped(self) -> str | None:
        """Has somebody said no? "private": the member (Off). "paused": the owner, for everyone."""
        if self.turning_off or self.mode == "off":
            return "private"
        return "paused" if self.paused else None

    def held(self) -> str | None:
        """Why no telemetry may be sent now, in 7Net's words (telereason.py), or None when it may."""
        return self.stopped() or ("starting" if self.mode is None else None)


def shown(choice: Choice, linked: bool, may_full: bool = True) -> dict:
    """The Telemetry row on Home. `state`: on, off, paused, waiting (7Net has not said yet) or unlinked.
    `mode`: the choice itself. `on_mode`: what the switch chooses when it is turned on."""
    state = ("unlinked" if not linked else "paused" if choice.paused else "off" if choice.stopped()
             else "waiting" if choice.mode is None else "on")
    return {"state": state, "mode": choice.mode, "on_mode": choice.on_mode if may_full else "online"}


def place_only(loc: dict | None) -> dict | None:
    """A place without what the telemetry says the player is doing, and without the ship."""
    return {**loc, "state": None, "ship": None, "ship_src": None} if loc else loc
