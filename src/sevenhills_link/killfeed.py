"""Who took whom, the moment the game writes it (0.60.0): SPLASH, and who destroyed you.

Game.log says when a ship is destroyed and whom the game credits. 7Net gets those lines about every
half minute (gamelog.py), which is too late for a pop-up, so this reads the same lines as they come
and says at once:

    win    you destroyed a player's ship, or the game names somebody you killed on foot
    loss   your ship was destroyed, the ship you were aboard was, or a player killed you
    died   you died and the game does not say who did it

What the game gives: the credited killer's name, the ship's class, and only a NUMBER for the ship's
owner. The name behind a number is learnt from other lines ("aboard", about ten seconds later), and
7Net knows many. Never the weapon or the killer's ship. NPC ships you destroy are not shown.

The pop-up over the game (overlay.py) comes first, from the log alone. Then one short message goes to
7Net (POST /api/link/kill) while "Share game log events" is on: it answers with the player's name and
org, and shows the same on the member's own Cockpit and Live. With that switch off nothing is sent and
the pop-up says what the log says. Lines older than FRESH_S only teach names: opening Link in the
middle of a game shows nothing that already happened.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Callable

from .gamelog import Picker, _seconds
from .log import log

FRESH_S = 90.0          # an older line is history (Link read the log from the top)
HOLD_S = 3.0            # a kill or a death on foot waits this long for a line that explains it
SAME_S = 20.0           # a crime this close to a ship you destroyed is that ship's pilot
ABOARD_S = 40.0         # "aboard" comes about ten seconds after the ship
CORPSE_S = 30.0         # a body becomes a corpse about this long after the death
EXPLAINED_S = 150.0     # a death this soon after a loss or a crash belongs to it
LATE_NAME_S = 120.0     # a name learnt this long after the kill is still sent

_DESTROYED = re.compile(
    r"^<Vehicle Destroyed> Vehicle '([^']+)' \[(\d+)\] class '([^']+)' \(owner player \[(\d+)\], driver \[(\d+)\]\) "
    r"destroyed: reason \[([A-Za-z]+)\] level \[(\d)\] -> \[(\d)\](?: flags \[\d+\])? killer '([^']*)' \[(\d+)\]")
_ABOARD = re.compile(r"Moving zone hosted child id = (\d+) name = ([A-Za-z0-9_\-]+) to unblock removal of parent id = (\d+) ")
_JOIN = re.compile(r"^<Join PU>.*?shard\[([^\]]+)\]")
_BODY = re.compile(r"^<AttachmentReceived> Player\[([^\]]+)\] Attachment\[body_[A-Za-z0-9_]*?_(\d+),")
_CORPSE = re.compile(r"Item 'body_[A-Za-z0-9_]*?_(\d+) - Class")
_DEAD = re.compile(r"^<\[ActorState\] Dead>.*?Actor '([^']+)' \[(\d+)\](?: ejected from zone '([^']+)')?")
_MISSION = re.compile(r"^<EndMission>.*?Player\[([^\]]+)\] PlayerId\[(\d+)\]")
_NOTICE = re.compile(r'Added notification "(.*)$')
_CRIME = re.compile(r"^Crime Committed: (Homicide|Murder|Manslaughter)\b.*?\| against ([A-Za-z0-9_-]{2,60})[:\s]*(?:\"|$)", re.I)
_CRIME_ON_ME = re.compile(r"^([A-Za-z0-9_-]{2,60}) committed (?:Homicide|Murder|Manslaughter)\b.*? against you", re.I)
_EM = re.compile(r"</?EM\d>")
_SHIP_ZONE = re.compile(r"^(?!OOC_)[A-Z]{3,5}_[A-Za-z0-9_]+_\d{9,}$")
# The same rules as 7Net's isPlayerName and isGameObject (lib/gamelog/intel.mjs).
_NPC = re.compile(r"^(PU_|AIModule|addon_|NPC_)|_AI_|_\d{6,}$", re.I)
_OBJECT = re.compile(r"^GPI_|_Openable_|^Openable_|^Powerable_", re.I)
_NAME = re.compile(r"^[A-Za-z0-9_-]{2,60}$")


def is_player(name: str | None) -> bool:
    return bool(name and _NAME.match(name) and name.lower() not in ("none", "unknown") and not _NPC.search(name) and not _OBJECT.search(name))


def view(ev: dict, card: dict | None = None) -> dict:
    """The words of the pop-up: {"word", "line", "org", "text", "tone"}. `card` is 7Net's answer."""
    from .widgetfeed import ship_name
    c = card or {}
    org = c.get("org") if isinstance(c.get("org"), dict) else {}
    name = c.get("other") or ev.get("other")
    sym, org_name = org.get("symbol"), org.get("name")
    ship = ship_name(ev.get("ship"))
    foot = ev["how"] == "foot"
    if ev["kind"] == "win":
        if c.get("ours"):
            return {"word": "BLUE ON BLUE", "line": str(name or "A member"), "org": sym, "tone": "blue",
                    "text": "You killed them on foot" if foot else f"You destroyed their {ship or 'ship'}"}
        if not name:
            return {"word": "SPLASH", "line": f"You destroyed {_a(ship)}", "org": None, "tone": "green",
                    "text": "Player · owner not named by the game yet"}
        return {"word": "SPLASH", "line": f"You {'killed' if foot else 'destroyed'} {name}", "org": sym, "tone": "green",
                "text": " · ".join(x for x in ("Player", org_name, "on foot" if foot else ship) if x)}
    if ev["kind"] == "died":
        return {"word": "KILLED", "line": "The game does not say who", "org": None, "tone": "red", "text": "On foot"}
    mine = f"your {ship}" if ship and ev.get("mine", True) else f"the {ship} you were aboard" if ship else "your ship"
    if ev.get("npc"):
        return {"word": "DESTROYED", "line": "by an NPC", "org": None, "tone": "red", "text": mine[0].upper() + mine[1:]}
    blue = bool(c.get("ours"))
    return {"word": "BLUE ON BLUE" if blue else "KILLED" if foot else "DESTROYED",
            "line": f"by {name}" if not blue else f"{'Killed' if foot else 'Destroyed'} by {name}", "org": sym, "tone": "blue" if blue else "red",
            "text": " · ".join(x for x in ("Player", org_name if not blue else None, "on foot" if foot else mine) if x)}


def _a(ship: str | None) -> str:
    if not ship:
        return "a ship"
    return ("an " if ship[0].lower() in "aeiou" else "a ") + ship


class KillFeed:
    """Feed it Game.log lines (feed). `show(event_id, view)` draws or redraws the pop-up; `send(event)`
    asks 7Net and returns its card, or None when nothing may be sent."""

    def __init__(self, handle: Callable[[], str | None], show: Callable[[str, dict, bool], None],
                 send: Callable[[dict], dict | None], clock: Callable[[], float] = time.time) -> None:
        self._handle, self._show, self._send, self._clock = handle, show, send, clock
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last: dict | None = None
        self.count = 0
        self.ids: dict[str, str] = {}          # player id -> name, across the logs of one start
        self._me: set[str] = set()             # my own player ids
        self.on_new_log()

    def on_new_log(self) -> None:
        with self._lock:
            self._picker = Picker()
            self._bodies: set[str] = set()
            self._seen: dict[str, dict] = {}   # vehicle id -> its event
            self._others: dict[str, dict] = {} # ships others lost, in case I was aboard
            self._held: list[dict] = []        # kills and deaths on foot waiting for an explanation
            self._events: list[dict] = []      # the last ones shown
            self._crash_at = 0.0
            self._shard: str | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="killfeed", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(0.5):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - never end this thread
                log.warning("killfeed: round failed", exc_info=True)

    # ---------------------------------------------------------------- lines

    def feed(self, line: str) -> None:
        with self._lock:
            for item in self._picker.feed(line):
                self._item(item["raw"], _seconds(item["at"]), item["at"])

    def _is_me(self, name: str | None, pid: str | None = None) -> bool:
        me = (self._handle() or "").lower()
        if name and me and name.lower() == me:
            if pid and pid != "0":
                self._me.add(pid)
            return True
        return bool(pid and pid in self._me)

    def _learn(self, pid: str, name: str) -> None:
        if pid == "0" or not is_player(name):
            return
        self._is_me(name, pid)
        if self.ids.get(pid) == name:
            return
        self.ids[pid] = name
        while len(self.ids) > 5000:
            self.ids.pop(next(iter(self.ids)))
        for ev in self._events:
            if ev["kind"] == "win" and ev["other_id"] == pid and (not ev["other"] or ev.get("guess")) and self._clock() - ev["t"] < LATE_NAME_S:
                same, ev["other"], ev["guess"] = ev["other"] == name, name, False
                if not same:
                    self._ask(ev)                # same id: 7Net and the pages fill in the name

    def _item(self, raw: str, t: float, at: str) -> None:
        fresh = self._clock() - t < FRESH_S
        if (m := _DESTROYED.match(raw)):
            return self._destroyed(m, t, at, fresh)
        if raw.startswith("<CEntity::OnOwnerRemoved") and (m := _ABOARD.search(raw)):
            pid, name, vid = m.groups()
            self._learn(pid, name)
            lost = self._others.get(vid)
            if lost and self._is_me(name, pid) and t - lost["t"] < ABOARD_S:
                del self._others[vid]
                self._announce(lost)
            return
        if (m := _JOIN.match(raw)):
            self._shard = m.group(1)[:120]
            return
        if (m := _BODY.match(raw)):
            if self._is_me(m.group(1)):
                self._bodies.add(m.group(2))
            return
        if (m := _MISSION.match(raw)):
            self._learn(m.group(2), m.group(1))
            return
        if raw.startswith("<FatalCollision>"):
            if "PlayerPilot: 1" in raw:
                self._crash_at = max(self._crash_at, t)
            return
        if (m := _DEAD.match(raw)):
            if self._is_me(m.group(1), m.group(2)) and fresh and not _SHIP_ZONE.match(m.group(3) or ""):
                self._hold(self._event("died", "foot", t, at))
            return
        if "CSCActorCorpseUtils" in raw:
            m = _CORPSE.search(raw)
            if m and m.group(1) in self._bodies and fresh:
                self._hold(self._event("died", "foot", t - CORPSE_S, at))
            return
        if (m := _NOTICE.search(raw)) and fresh:
            text = _EM.sub("", m.group(1)).strip()
            if (c := _CRIME.match(text)) and is_player(c.group(2)) and not self._is_me(c.group(2)):
                self._hold({**self._event("win", "foot", t, at), "other": c.group(2)})
            elif (c := _CRIME_ON_ME.match(text)) and is_player(c.group(1)) and not self._is_me(c.group(1)):
                self._hold({**self._event("loss", "foot", t, at), "other": c.group(1)})

    def _event(self, kind: str, how: str, t: float, at: str) -> dict:
        return {"id": f"{kind}-{how}-{round(t)}", "t": t, "at": at, "kind": kind, "how": how, "other": None, "other_id": None,
                "npc": False, "ship": None, "reason": None, "vehicle_id": None, "mine": True, "owner_id": None, "shard": self._shard}

    def _destroyed(self, m: re.Match, t: float, at: str, fresh: bool) -> None:
        _, vid, cls, owner, driver, reason, _, _, killer, kid = m.groups()
        if is_player(killer):
            self._learn(kid, killer)
        if vid in self._seen:
            return                              # disabled first, destroyed later: said once
        by_me = self._is_me(killer, kid)
        my_ship = self._is_me(self.ids.get(owner), owner) or self._is_me(self.ids.get(driver), driver)
        # Nobody, the ship itself, a door or a machine: no one took it.
        itself = killer.lower() == cls.lower() or killer.lower().startswith(cls.lower() + "_")
        nobody = kid == "0" or killer.lower() in ("", "none", "unknown") or itself or bool(_OBJECT.search(killer))
        if my_ship and (nobody or by_me):
            self._crash_at = max(self._crash_at, t)
            self._seen[vid] = {}
            return
        if nobody or not fresh:
            return
        ev = {**self._event("win" if by_me else "loss", "ship", t, at), "id": f"{'win' if by_me else 'loss'}-{vid}", "vehicle_id": vid, "ship": cls, "reason": reason}
        if by_me:
            if owner == "0":
                return                          # an NPC's ship
            ev["other_id"], ev["other"] = owner, self.ids.get(owner)
            self._announce(ev)
            return
        ev["npc"] = not is_player(killer)
        ev["other"], ev["other_id"] = (None, None) if ev["npc"] else (killer, kid)
        if my_ship:
            self._announce(ev)
            return
        # Somebody else's ship: mine to know about only if the game says I was aboard.
        self._others[vid] = {**ev, "mine": False, "owner_id": owner}
        for old in [k for k, v in self._others.items() if t - v["t"] > ABOARD_S]:
            del self._others[old]

    # ---------------------------------------------------------------- showing

    def _hold(self, ev: dict) -> None:
        for h in self._held + self._events:
            if h["kind"] == ev["kind"] and h["how"] == "foot" and abs(h["t"] - ev["t"]) < 60 and (h["other"] or "").lower() == (ev["other"] or "").lower():
                return                          # the same notice twice, or the death and its corpse
        self._held.append({**ev, "until": self._clock() + HOLD_S})

    def tick(self) -> None:
        with self._lock:
            now = self._clock()
            due = [h for h in self._held if h["until"] <= now]
            self._held = [h for h in self._held if h["until"] > now]
            due.sort(key=lambda h: h["kind"] == "died")      # who did it before "does not say who"
            for h in due:
                if not self._explained(h):
                    h.pop("until")
                    self._announce(h)

    def _explained(self, h: dict) -> bool:
        if h["kind"] == "died":
            return abs(h["t"] - self._crash_at) < EXPLAINED_S or any(e["kind"] == "loss" and abs(h["t"] - e["t"]) < EXPLAINED_S for e in self._events)
        for e in self._events:
            if e["how"] == "ship" and e["kind"] == h["kind"] and abs(h["t"] - e["t"]) < SAME_S:
                if h["kind"] == "win" and not e["other"]:
                    # The game only numbered the owner; the crime names somebody who was in that ship. Shown
                    # until the owner's own name is known, and never taken for that number's name.
                    e["other"], e["guess"] = h["other"], True
                    self._ask(e)
                return True
        return False

    def _announce(self, ev: dict) -> None:
        if ev["vehicle_id"]:
            self._seen[ev["vehicle_id"]] = ev
        self._events = [e for e in self._events if ev["t"] - e["t"] < 600][-30:] + [ev]
        self.count += 1
        self.last = ev
        log.info("killfeed: %s (%s)", ev["kind"], ev["how"])   # no names in the log file
        self._show(ev["id"], view(ev), True)
        self._ask(ev)

    def _ask(self, ev: dict) -> None:
        body = {k: ev[k] for k in ("id", "at", "kind", "how", "other", "other_id", "npc", "ship", "reason", "vehicle_id", "mine", "owner_id", "shard")}
        threading.Thread(target=self._answer, args=(dict(ev), body), name="killfeed-ask", daemon=True).start()

    def _answer(self, ev: dict, body: dict) -> None:
        try:
            card = self._send(body)
        except Exception as e:  # noqa: BLE001 - the pop-up is already up, 7Net's part is extra
            log.info("killfeed: 7Net: %s", e)
            return
        if not isinstance(card, dict):
            return
        pid = card.get("player_id")
        if isinstance(pid, str) and pid.isdigit():
            with self._lock:
                self._me.add(pid)
        self._show(ev["id"], view(ev, card), False)
