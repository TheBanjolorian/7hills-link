"""The player's contracts, followed live in Game.log, for the contract card (Edge v3, 0.34.0).

Decided 2026-12-14 (mockup "Contract card – /live and its states") and 2026-12-15: the card shows
the contract you work on, its objectives as the game gives them, and how it ended. Only you see
your contracts: 7Net keeps them where nobody else can read them (live_contracts), and a party
never sees them.

The game says all of it in its on-screen notices, which it also writes to Game.log:

    Added notification "Contract Accepted: <EM4>(XP +200)</EM4> Orange Lvl. Contract: Protect Fuel Tanks: " [12]
    Added notification "New Objective: Defend the tanks: " [13]
    Added notification "Objective Complete: Go to the outpost: " [14]
    Added notification "Contract Complete: Orange Lvl. Contract: Protect Fuel Tanks: " [15]
    Added notification "Awarded 23,500 aUEC: " [16]

The notices carry no contract id, so an objective belongs to the contract taken last that is
still running. `<EndMission>` has an id but no name; it only says that something ended.

What leaves the PC: snapshot(), sent with the place (location.py) whenever it changes. Nothing
else from these lines; the lines themselves go to 7Net only as before (gamelog.py).
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone

RE_NOTICE = re.compile(r'Added notification "([^"]*)')
RE_TS = re.compile(r"^<(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)")
RE_TAG = re.compile(r"</?EM\d>")
RE_CONTRACT = re.compile(r"^Contract (Accepted|Complete|Completed|Failed|Abandoned|Withdrawn|Shared):\s*(.*)$", re.I)
RE_OBJECTIVE = re.compile(r"^(New Objective|Objective Complete|Objective Failed|Objective Withdrawn|Objective Updated):\s*(.*)$", re.I)
RE_REWARD = re.compile(r"^Awarded ([\d,]+) aUEC", re.I)
RE_PREFIX = re.compile(r"^(?:\((?:XP \+\d+|BP)\)\s*)+")

ENDED = {"complete": "complete", "completed": "complete", "failed": "failed",
         "abandoned": "abandoned", "withdrawn": "withdrawn"}
SHOW_ENDED_S = 120.0     # an ended contract stays on the card this long, then the next running one
REWARD_WITHIN_S = 60.0   # "Awarded …" this soon after an ending belongs to that contract
MAX_OBJECTIVES = 8
MAX_KEPT = 12            # contracts kept in memory (a long session takes dozens)


def _clean(text: str) -> str:
    t = RE_TAG.sub("", text or "")
    t = re.sub(r"\s+", " ", t).strip()
    return t.rstrip(": ").strip()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts(line: str) -> float | None:
    m = RE_TS.match(line)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


class Contracts:
    """Fed every Game.log line (a listener of location.GameLogFollower)."""

    def __init__(self, clock=time.time) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        """A new Game.log: a new game session. Contracts from before are not known any more."""
        with getattr(self, "_lock", threading.Lock()):
            self._list: list[dict] = []
            self.started_at: float | None = None     # the first line of this Game.log
            self.joined_at: float | None = None      # the last server join
            self._last_ts: float | None = None

    def on_new_log(self) -> None:
        """Called by location.GameLogFollower when the game starts a new Game.log."""
        self.reset()

    # ------------------------------------------------------------ reading

    def feed(self, line: str) -> None:
        ts = _ts(line)
        if ts is None:
            return
        with self._lock:
            if self.started_at is None:
                self.started_at = ts
            self._last_ts = ts
            if "<Join PU>" in line:
                self.joined_at = ts
                return
            if "Added notification" not in line:
                return
            m = RE_NOTICE.search(line)
            if not m:
                return
            self._notice(ts, _clean(m.group(1)))

    def _notice(self, ts: float, text: str) -> None:
        m = RE_CONTRACT.match(text)
        if m:
            status, name = m.group(1).lower(), RE_PREFIX.sub("", _clean(m.group(2))).strip()[:120]
            if not name:
                return
            if status == "accepted":
                self._list = [c for c in self._list if not (c["name"] == name and c["status"] == "active")]
                self._list.append({"name": name, "status": "active", "taken": ts, "ended": None,
                                   "objectives": [], "reward": None})
                del self._list[:-MAX_KEPT]
            elif status in ENDED:
                c = self._find(name)
                if c is None:       # taken before this Game.log began: still worth showing how it ended
                    c = {"name": name, "status": "active", "taken": None, "ended": None, "objectives": [], "reward": None}
                    self._list.append(c)
                    del self._list[:-MAX_KEPT]
                c["status"], c["ended"] = ENDED[status], ts
            return
        m = RE_OBJECTIVE.match(text)
        if m:
            kind = m.group(1).lower()
            what = _clean(m.group(2))[:120]
            c = self._current()
            if c is None or not what:
                return
            state = ("new" if kind == "new objective" else kind.split()[-1].replace("updated", "new"))
            objs = c["objectives"]
            for o in objs:
                if o["text"] == what:
                    o["state"] = state
                    break
            else:
                objs.append({"text": what, "state": state})
                del objs[:-MAX_OBJECTIVES]
            return
        m = RE_REWARD.match(text)
        if m:
            done = [c for c in self._list if c["status"] == "complete" and c["ended"] and ts - c["ended"] <= REWARD_WITHIN_S and c["reward"] is None]
            if done:
                done[-1]["reward"] = int(m.group(1).replace(",", ""))

    def _find(self, name: str) -> dict | None:
        for c in reversed(self._list):
            if c["name"] == name and c["status"] == "active":
                return c
        return None

    def _current(self) -> dict | None:
        for c in reversed(self._list):
            if c["status"] == "active":
                return c
        return None

    # ------------------------------------------------------------ what the card shows

    def snapshot(self, now: float | None = None) -> dict | None:
        """The contract the card shows, or None. Game.log's times come from this PC's clock (UTC),
        so an ending is compared with the clock: one read from an old part of the log is long gone."""
        with self._lock:
            if not self._list:
                return None
            t = now if now is not None else self.clock()
            running = [c for c in self._list if c["status"] == "active"]
            recent = [c for c in self._list if c["status"] != "active" and c["ended"] and t - c["ended"] <= SHOW_ENDED_S]
            c = recent[-1] if recent else (running[-1] if running else None)
            if c is None:
                return None
            others = [x["name"] for x in running if x is not c][-3:]
            return {
                "name": c["name"],
                "status": c["status"],
                "taken": _iso(c["taken"]) if c["taken"] else None,
                "ended": _iso(c["ended"]) if c["ended"] else None,
                "objectives": [dict(o) for o in c["objectives"]],
                "reward": c["reward"],
                "active": len(running),
                "others": others,
            }

    def session(self) -> dict:
        """When this game session began and when the player last joined a server (for Edge's bottom bar)."""
        with self._lock:
            return {"started": _iso(self.started_at) if self.started_at else None,
                    "joined": _iso(self.joined_at) if self.joined_at else None}
