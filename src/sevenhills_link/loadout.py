"""What the player wears and carries, followed in Game.log, for Edge's On foot tab (0.43.0).

Decided 2026-12-21 (mockup "7Hills Link Edge – On foot v2 + Blueprints"): Edge shows the
loadout as a field of slots with the item names from the game files, the weapons with their
figures, grenades, pens and spare magazines, and the weight of it all. Only you see it: 7Net keeps
it where nobody else can read it (live_loadouts), as with the contract card.

The game writes one line each time an item lands in a port on the player (checked in Costas's
LIVE logs 2026-12-20/21):

    <AttachmentReceived> Player[NAME] Attachment[<class>_<id>, <class>, <id>] Status[persistent] Port[<port>] …

An item keeps its id while it moves on the body (drawn, holstered, helmet off and on), so the
last port an id was seen in is where it is. What leaves the body:

    <StoreItem> Request[n] store '<class>_<id>' [<id>] by '<player>' …     put in a storage
    <OnInventoryStoreItem> Entity[<class>_<id> - Class(…) …] Inventory[…]  put in a storage
    Port[inventory_pocket] / any port this module does not follow          moved off the body

Not in the log at all: an item dropped on the ground, a pen used, a grenade thrown, food eaten.
So a grenade, pen or food item that goes to the hand has left its pocket, and is no longer shown
in the hand after HAND_USED_S. A dropped gun stays shown until something else takes its place.
At a new body (Port[Body_ItemPort] with a new id: a respawn) and at a death everything from
before is forgotten; the spawn burst that follows fills the slots again.

The helmet: on the head = Armor_Helmet, on the hip = helmethook_attach, in the left hand for
~2.5 s while it goes on or off (weapon_attach_hand_left).

What leaves the PC: snapshot(), the class names per slot and the pocket counts, sent with the
place (location.py) whenever they change, like the contract card. No ids, no lines.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone

RE_TS = re.compile(r"^<(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)")
RE_ATTACH = re.compile(r"<AttachmentReceived> Player\[([^\]]+)\] Attachment\[[^,\]]*, ([^,\]]+), (\d+)\].*?Port\[([^\]]+)\]")
RE_STORE = re.compile(r"<StoreItem> Request\[\d+\] store '[^']*' \[(\d+)\]")
RE_STORE_ENTITY = re.compile(r"<OnInventoryStoreItem> Entity\[\S+?_(\d+) - Class\(")
RE_DEAD = re.compile(r"<\[ActorState\] Dead>.*Actor '([^']+)'")

# The ports Edge shows as slots. Back slots are wep_stocked_<n>, utility slots utility_attach_<n>.
SLOT_PORTS = {
    "weapon_attach_hand_right": "hand",
    "weapon_attach_hand_left": "hand_left",
    "wep_sidearm": "sidearm",
    "Armor_Helmet": "helmet",
    "helmethook_attach": "helmet_hook",
    "Armor_Torso": "torso",
    "Armor_Arms": "arms",
    "Armor_Legs": "legs",
    "Armor_Undersuit": "undersuit",
    "backpack": "backpack",
}
RE_BACK = re.compile(r"^wep_stocked_(\d+)$")
RE_UTILITY = re.compile(r"^utility_attach_(\d+)$")
# Pocket ports, counted by what is in them (the oxyPen slots held MedPens in Costas's log).
RE_POCKET = re.compile(r"^(magazine|grenade|medPen|oxyPen)_attach_\d+$")
POCKET_KIND = {"magazine": "mag", "grenade": "grenade", "medPen": "pen", "oxyPen": "pen"}

# Things that are used up in the hand and leave no line: grenades, pens, food and drink.
USED_IN_HAND = ("_gren_", "consumable", "_food_", "_drink_", "bottle")
HAND_USED_S = 20.0
MAX_POCKET_ROWS = 24


def _ts(line: str) -> float | None:
    m = RE_TS.match(line)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slot_of(port: str) -> str | None:
    """The slot a port is shown as, or None for ports Edge does not show (pockets included)."""
    if port in SLOT_PORTS:
        return SLOT_PORTS[port]
    m = RE_BACK.match(port)
    if m:
        return "back" + m.group(1)
    m = RE_UTILITY.match(port)
    if m:
        return "utility" + m.group(1)
    return None


def pocket_of(port: str) -> str | None:
    m = RE_POCKET.match(port)
    return POCKET_KIND[m.group(1)] if m else None


def used_in_hand(cls: str) -> bool:
    c = cls.lower()
    return any(h in c for h in USED_IN_HAND)


class Loadout:
    """Fed every Game.log line (a listener of location.GameLogFollower)."""

    def __init__(self, clock=time.time) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        """A new Game.log: a new game session, nothing known."""
        with getattr(self, "_lock", threading.Lock()):
            self._items: dict[str, dict] = {}     # id -> {cls, slot | pocket, ts}
            self._player: str | None = None
            self._body: str | None = None
            self._changed: float | None = None
            self._last_ts: float | None = None

    def on_new_log(self) -> None:
        self.reset()

    # ------------------------------------------------------------ reading

    def feed(self, line: str) -> None:
        if "<AttachmentReceived>" not in line and "Store" not in line and "<[ActorState] Dead>" not in line:
            return
        ts = _ts(line)
        if ts is None:
            return
        with self._lock:
            self._last_ts = ts
            m = RE_ATTACH.search(line)
            if m:
                self._attach(ts, m.group(1), m.group(2), m.group(3), m.group(4))
                return
            m = RE_STORE.search(line) or RE_STORE_ENTITY.search(line)
            if m:
                if self._items.pop(m.group(1), None) is not None:
                    self._changed = ts
                return
            m = RE_DEAD.search(line)
            if m and self._player and m.group(1) == self._player and self._items:
                self._items.clear()
                self._changed = ts

    def _attach(self, ts: float, player: str, cls: str, item_id: str, port: str) -> None:
        if port == "Body_ItemPort":
            # The player's body. A new one is a respawn: what the old body held is gone, except
            # what the spawn burst already attached in this same second.
            self._player = player
            if self._body is not None and item_id != self._body:
                self._items = {k: v for k, v in self._items.items() if v["ts"] >= ts - 1}
                self._changed = ts
            self._body = item_id
            return
        if self._player and player != self._player:
            return
        slot, pocket = slot_of(port), pocket_of(port)
        had = self._items.pop(item_id, None)
        if slot is None and pocket is None:
            # Off the body (inventory_pocket), into a weapon (a loaded magazine, a sight) or a port
            # Edge does not show.
            if had is not None:
                self._changed = ts
            return
        if slot is not None:
            # One item per slot: what was there before has moved on, or was dropped.
            for k in [k for k, v in self._items.items() if v.get("slot") == slot]:
                del self._items[k]
        self._items[item_id] = {"cls": cls, "slot": slot, "pocket": pocket, "ts": ts}
        self._changed = ts

    # ------------------------------------------------------------ what Edge shows

    def snapshot(self, now: float | None = None) -> dict | None:
        """{slots: {slot: class}, helmet, pockets: [{kind, class, n}], at}, or None before anything
        is known. Game.log's times come from this PC's clock, as `now` does."""
        with self._lock:
            if not self._items:
                return None
            t = now if now is not None else self.clock()
            slots: dict[str, str] = {}
            counts: dict[tuple[str, str], int] = {}
            for v in sorted(self._items.values(), key=lambda v: v["ts"]):
                if v["slot"]:
                    if v["slot"] in ("hand", "hand_left") and used_in_hand(v["cls"]) and t - v["ts"] > HAND_USED_S:
                        continue
                    slots[v["slot"]] = v["cls"]
                else:
                    key = (v["pocket"], v["cls"])
                    counts[key] = counts.get(key, 0) + 1
            helmet = None
            hand_left = slots.get("hand_left", "")
            if "helmet" in hand_left.lower():
                helmet = "swapping"
            elif "helmet" in slots:
                helmet = "on"
            elif "helmet_hook" in slots:
                helmet = "hip"
            pockets = [{"kind": k, "class": c, "n": n} for (k, c), n in sorted(counts.items())][:MAX_POCKET_ROWS]
            return {"slots": slots, "helmet": helmet, "pockets": pockets,
                    "at": _iso(self._changed) if self._changed else None}
