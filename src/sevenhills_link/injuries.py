"""The player's injuries, followed in Game.log, for Edge's On foot tab (0.44.0).

The telemetry has health as one number and nothing about where you are hurt. The game says it in
its on-screen notices, which it also writes to Game.log (checked in Costas's LIVE logs 2026-12-21):

    Added notification "Severe Injury Detected - Torso - Tier 1 Treatment Required : " [151]

Six parts are seen: Head, Torso, Left arm, Right arm, Left leg, Right leg. Minor needs Tier 3,
Moderate Tier 2, Severe Tier 1: the tier the notice names is kept as it is.

When an injury goes:
- a new body. `<AttachmentReceived> … Port[Body_ItemPort]` comes at every respawn, also when the
  body keeps its id and when the log has no `<[ActorState] Dead>` line (seen 2026-11-21: a severe
  injury at 01:50:29, the body again at 01:51:17, no death line between them);
- `clear()`: the member taps Healed on Edge. No line has been seen for an injury a bed treated.

What leaves the PC: nothing by itself. Edge reads it over the bridge, and it goes along with a
medical beacon only when the member sends one.
"""

from __future__ import annotations

import re
import threading

from .loadout import RE_ATTACH, _iso, _ts

RE_INJURY = re.compile(r'Added notification "(Minor|Moderate|Severe) Injury Detected - ([A-Za-z ]+?) - Tier (\d) Treatment Required', re.I)

PARTS = {"head": "head", "torso": "torso", "left arm": "left_arm", "right arm": "right_arm",
         "left leg": "left_leg", "right leg": "right_leg"}


class Injuries:
    """Fed every Game.log line (a listener of location.GameLogFollower)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._parts: dict[str, dict] = {}

    def reset(self) -> None:
        with self._lock:
            self._parts = {}

    def on_new_log(self) -> None:
        self.reset()

    def feed(self, line: str) -> None:
        if "Port[Body_ItemPort]" in line:
            if RE_ATTACH.search(line):
                self.reset()
            return
        if "Injury Detected" not in line:
            return
        m = RE_INJURY.search(line)
        ts = _ts(line)
        part = PARTS.get(m.group(2).strip().lower()) if m else None
        if not part or ts is None:
            return
        with self._lock:
            self._parts[part] = {"severity": m.group(1).lower(), "tier": int(m.group(3)), "at": _iso(ts)}

    def clear(self, part: str | None = None) -> None:
        """Healed: one part, or all of them."""
        with self._lock:
            if part is None:
                self._parts = {}
            else:
                self._parts.pop(str(part), None)

    def snapshot(self) -> dict:
        """{parts: {part: {severity, tier, at}}, tier}: `tier` is the best bed any of them needs."""
        with self._lock:
            parts = {k: dict(v) for k, v in self._parts.items()}
        return {"parts": parts, "tier": min((v["tier"] for v in parts.values()), default=None)}
