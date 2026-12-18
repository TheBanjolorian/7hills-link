"""Bindings (0.39.0): a game action, or a short sequence of them, on a key or a stick button.

The game takes actions by name from other programs (TriggerGameAction, Star Citizen 5.0), whatever
the player's own key bindings are. A binding here is the member's own button: nothing is sent
unless they press it. Star Citizen's developer terms ask for exactly that ("commands that the
player deliberately initiates, including through a physical button"), and say actions are
heavily rate limited, so:

- one press runs one binding, and a second press while it runs is dropped;
- a sequence waits between its steps (PAUSE_S by default, never under MIN_PAUSE_S) and stops at
  the first step the game does not take;
- Emergency exit, Eject and Self destruct need the button held for HOLD_S and can never be a
  step in a sequence.

The button itself (a key or a stick button) is learned and read where the talk buttons are, in
the voice engine (voicenet.py, keys "game:<id>"), so stick buttons work while Voice is on.
Bindings are kept on this PC in bindings.json; the last presses in memory, for the window.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)

DANGEROUS = frozenset({"v_emergency_exit", "v_eject", "v_self_destruct"})
HOLD_S = 1.0            # how long a dangerous action's button must be held
PAUSE_S = 0.5           # between the steps of a sequence, until the game's own limit is measured
MIN_PAUSE_S = 0.3
MAX_PAUSE_S = 10.0
MAX_STEPS = 8
MIN_GAP_S = 0.25        # a press this soon after the last one is a bounce
LOG_KEEP = 50
_NAME = re.compile(r"^[A-Za-z0-9_]{2,80}$")


def clean(name: str, steps, pause_s=None, known: set[str] | None = None) -> tuple[dict | None, str | None]:
    """A binding as it is saved, or why not. `known`: the game's own list, when Link has it."""
    name = " ".join(str(name or "").split())[:40]
    actions = [str(s.get("action") if isinstance(s, dict) else s or "").strip() for s in (steps or [])]
    actions = [a for a in actions if a]
    if not name:
        return None, "Give it a name."
    if not actions:
        return None, "Choose an action."
    if len(actions) > MAX_STEPS:
        return None, f"At most {MAX_STEPS} steps."
    for a in actions:
        if not _NAME.match(a):
            return None, f"{a[:30]} is not an action name."
        if known and a not in known:
            return None, f"The game does not list {a}."
    if len(actions) > 1 and any(a in DANGEROUS for a in actions):
        return None, "Emergency exit, Eject and Self destruct cannot be part of a sequence."
    try:
        pause = float(pause_s) if pause_s is not None else PAUSE_S
    except (TypeError, ValueError):
        pause = PAUSE_S
    pause = max(MIN_PAUSE_S, min(MAX_PAUSE_S, pause))
    return {"name": name, "steps": actions, "pause_s": round(pause, 2)}, None


class Bindings:
    def __init__(self, stream, allowed, folder: Path | None = None, sleep=time.sleep, clock=time.time) -> None:
        self._stream = stream            # callable -> the GameStream, or None
        self._allowed = allowed          # callable -> may this member press now (switch on, rank)
        self._file = (folder or paths.data_dir()) / "bindings.json"
        self._sleep, self._clock = sleep, clock
        self._lock = threading.Lock()
        self._running = False
        self._last_press = 0.0
        self._down: dict[str, float] = {}
        self._timers: dict[str, threading.Timer] = {}
        self.items: dict[str, dict] = {}
        self.log: list[dict] = []
        self._actions: list[dict] = []
        self._actions_at = 0.0
        self._load()

    # ---------------------------------------------------------------- the list
    def _load(self) -> None:
        try:
            raw = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for bid, b in (raw.get("items") or {}).items() if isinstance(raw, dict) else []:
            item, err = clean((b or {}).get("name"), (b or {}).get("steps"), (b or {}).get("pause_s"))
            if item and re.match(r"^[a-z0-9]{4,16}$", str(bid)):
                self.items[str(bid)] = item

    def _save(self) -> None:
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"items": self.items}, indent=1), encoding="utf-8")
            tmp.replace(self._file)
        except OSError as e:
            log.warning("could not save the bindings: %s", e)

    def save(self, bid: str | None, name: str, steps, pause_s=None) -> tuple[str | None, str | None]:
        """Add a binding or change one. (its id, None) or (None, why not)."""
        known = {a["name"] for a in self._actions} or None
        item, err = clean(name, steps, pause_s, known)
        if not item:
            return None, err
        with self._lock:
            if bid not in self.items:
                bid = format(int(self._clock() * 1000) & 0xFFFFFFFFFF, "x")
            self.items[bid] = item
            self._save()
        return bid, None

    def remove(self, bid: str) -> None:
        with self._lock:
            if self.items.pop(str(bid), None) is not None:
                self._save()

    # ---------------------------------------------------------------- the game's own list
    def actions(self) -> list[dict]:
        """The actions the game lists (ListTriggerableActions), asked again at most once a minute."""
        s = self._stream()
        if s and s.can_trigger() and getattr(s, "connected", False) and (not self._actions or self._clock() - self._actions_at > 60):
            self._actions_at = self._clock()
            try:
                got = s.list_actions()
            except Exception as e:  # noqa: BLE001 - never break the window over a list
                log.info("bindings: the game's action list: %s", e)
                got = None
            if got:
                self._actions = got
                self._keep_list(got)
        return self._actions or self._kept_list()

    # The list as the game last gave it, kept for the picker while the game is not running. Only
    # shown: a name is checked against the list the running game gives (save), never against this.
    def _keep_list(self, got: list[dict]) -> None:
        try:
            f = self._file.with_name("game_actions.json")
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(got), encoding="utf-8")
            tmp.replace(f)
        except OSError as e:
            log.info("bindings: could not keep the game's action list: %s", e)

    def _kept_list(self) -> list[dict]:
        try:
            got = json.loads(self._file.with_name("game_actions.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [{"name": str(a["name"]), "category": str(a.get("category") or ""), "holdable": a.get("holdable") is True}
                for a in got if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"]][:2000] if isinstance(got, list) else []

    # ---------------------------------------------------------------- a press
    def on_key(self, bid: str, down: bool) -> None:
        """The member's button for a binding went down or up (from the voice engine)."""
        bid = str(bid)
        item = self.items.get(bid)
        if not item:
            return
        if not down:
            self._down.pop(bid, None)
            t = self._timers.pop(bid, None)
            if t:
                t.cancel()
            return
        if bid in self._down:
            return
        self._down[bid] = self._clock()
        if any(a in DANGEROUS for a in item["steps"]):
            t = threading.Timer(HOLD_S, self._held, args=(bid,))
            t.daemon = True
            self._timers[bid] = t
            t.start()
            return
        threading.Thread(target=self.run, args=(bid,), daemon=True, name="binding").start()

    def _held(self, bid: str) -> None:
        self._timers.pop(bid, None)
        if bid in self._down:
            self.run(bid)

    def run(self, bid: str) -> list[dict]:
        """Send the binding's steps now. Returns the rows it logged."""
        item = self.items.get(str(bid))
        if not item:
            return []
        now = self._clock()
        with self._lock:
            if self._running or now - self._last_press < MIN_GAP_S:
                return []
            self._running, self._last_press = True, now
        rows = []
        try:
            s = self._stream()
            if not self._allowed():
                rows.append(self._note(item, None, "OFF", "Bindings are switched off, or not available for your rank"))
                return rows
            if not s or not s.can_trigger():
                rows.append(self._note(item, None, "UNSUPPORTED", "The game is not taking actions"))
                return rows
            for i, action in enumerate(item["steps"]):
                if i:
                    self._sleep(item["pause_s"])
                r = s.trigger(action)
                rows.append(self._note(item, action, r.get("status"), r.get("error")))
                if not r.get("ok"):
                    break               # never push on after a step the game did not take
        finally:
            with self._lock:
                self._running = False
        return rows

    def _note(self, item: dict, action: str | None, status, error) -> dict:
        row = {"at": round(self._clock(), 1), "name": item["name"], "action": action, "status": str(status or ""), "error": error}
        self.log.insert(0, row)
        del self.log[LOG_KEEP:]
        if action:
            log.info("binding %s: %s -> %s", item["name"], action, status)
        return row

    def status(self, keys: dict[str, str] | None = None) -> dict:
        keys = keys or {}
        return {
            "items": [{"id": bid, **b, "key": keys.get(bid), "hold": any(a in DANGEROUS for a in b["steps"])}
                      for bid, b in sorted(self.items.items(), key=lambda kv: kv[1]["name"].lower())],
            "log": self.log[:20],
        }
