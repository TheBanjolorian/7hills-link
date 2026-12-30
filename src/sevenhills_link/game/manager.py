"""The engine behind Assist: settings backups (moved here from 7Bind), copy and restore, the joysticks
and the bindings, changed through one check (layout.py, guard.py). Runs in its own thread inside 7Hills Link.

When a channel's game closes (and its files have settled):
  1. the settings are backed up (when "Back up when the game closes" is on),
  2. the first session after an editor write is checked: if the game threw the bindings away,
     the player is told and offered Restore of the backup taken before the write,
  3. editor changes that waited for the game to close are written (with a backup first).
Backups are uploaded to 7Net with the PC key (POST /api/bind/backups), once a minute, without the
passphrase to the game's telemetry (private.py, 0.47.1).

The safety layer (0.34.2, after the editor took Pitch off a stick on 2026-12-15):
- every write of actionmaps.xml goes through guard.py and is logged (game/writes.jsonl, link.log),
- Last change with Undo, "Keep or undo?" after the first session, Put back for a single binding,
- the watch: a flight control that lost its stick, sticks the game numbered differently this
  session (Game.log), bindings that go nowhere, a stick that drops off USB during play, and
  7Hills Link's own talk buttons that the game also uses.

0.35.0: the sticks are read through DirectInput, shared, with the game's own axis names
(joysticks.py, dinput.py); the flight check and the limiter check (flight.py); Put back from any
backup, Known good and patch day (putback.py); Joystick Gremlin's state on the vJoy card
(gremlin.py).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from .. import detect
from . import (actionmaps, backup, changed, devwatch, editor, export, flight, gamefiles, gremlin, guard, joysticks, keycaps, keyfind, moved, ops,
               press, putback, version, writer)
from .catalogue import Catalogue, mode_label
from .paths import sub
from .store import Store, decode

TICK = 2.0
SETTLE = 4.0
SYNC_EVERY = 60.0
PLAN_TTL = 1800
PRESS_SHOWN_S = 4.0
MAY_NOT = "Link does not change your bindings: that is off under Assist, Backup"
WATCH_BACKUPS = 40          # how far back the watch looks for a flight control's last stick
_JOY_LINE = re.compile(r"Connected joystick(\d+):\s*(.*?)\s*\{([0-9A-Fa-f-]{8,})\}")

log = logging.getLogger("game")


def _same(a, b) -> bool:
    try:
        return str(Path(a)).lower() == str(Path(b)).lower()
    except Exception:  # noqa: BLE001
        return False


class GameSettings:
    def __init__(self, *, token, installs, prefs, on_refused, owner, telemetry_ok, base: str, user_agent: str,
                 api_module, notify=None, tone=None, link_buttons=None, link_keys=None, seated=None) -> None:
        self._token = token            # () -> device key or None
        self._installs = installs      # () -> list[detect.Install]
        self.prefs = prefs             # Link's Prefs: game_backup, game_cloud
        self._on_refused = on_refused
        self._owner = owner            # () -> handle for the bindings sheet
        self._telemetry_ok = telemetry_ok   # (channel) -> bool | None
        self.api = api_module
        self._notify = notify          # (title, text) -> None: the tray's notification (0.34.2)
        self._tone = tone              # (name) -> None: a tone through the callout player
        self._link_buttons = link_buttons   # () -> 7Hills Link's own stick buttons (voice, AI)
        self._link_keys = link_keys         # () -> the same on the keyboard and the mouse (0.53.0)
        self._seated = seated          # () -> True when the player sits in a ship's own seat (0.35.0)
        self.lock = threading.RLock()
        self.change_lock = threading.RLock()     # held while bindings are written (set_may_change)
        self.store = Store()
        self.catalogue = Catalogue(base, user_agent)
        self.pending = editor.Pending()
        self.choices = joysticks.Choices()
        self.live = joysticks.LiveSticks()
        self.permit: writer.EditPermit | None = None
        self.running: set[str] = set()
        self.closed_at: dict[str, float] = {}     # channel -> when its game last closed
        self._due: dict[str, float] = {}          # channel -> closed, files not settled yet
        self.busy = False
        self.events: list[dict] = []
        self.plans: dict[str, ops.Plan] = {}
        self.cloud_state = "off"
        self.cloud_error: str | None = None
        self.view_channel = "LIVE"
        self._last_sync = 0.0
        self._profiles: dict[str, tuple] = {}     # channel -> (mtime, Profile|None)
        self._order_path = sub("game") / "order.json"
        try:
            self.known_order: dict[str, dict] = json.loads(self._order_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.known_order = {}
        self._stop = threading.Event()
        actionmaps.LABEL_SOURCE = lambda a: self.catalogue.label(self.view_channel, a)
        # 0.34.2: the write log, the watch and what the game said about the sticks this session.
        self.writes = WriteLog(sub("game") / "writes.jsonl")
        self._watch_path = sub("game") / "watch.json"
        try:
            self.dismissed: dict[str, dict] = json.loads(self._watch_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.dismissed = {}
        self._watch_cache: dict[str, tuple] = {}
        self.log_channel: str | None = None          # whose Game.log the follower reads
        self.session_devices: list[dict] = []        # [{"js", "name", "key"}] from that Game.log
        self._session_seen = 0.0
        self._session_told: str | None = None
        self.lost = devwatch.LostSticks()
        self.lost_since: dict[tuple, float] = {}
        self._started_at: dict[str, float] = {}
        self._start_told: set[str] = set()
        # 0.35.0
        self.pins = putback.Pins()
        self.known_bindings = changed.Known()     # 0.61.0: what the player knows of (changed())
        self._changed_cache: dict[str, tuple] = {}
        self._filled: set[str] = set()            # new channels fill_new() has tried
        self.gremlin = gremlin.Status()
        self._known_cache: dict[str, tuple] = {}
        self._places: dict[str, tuple] = {}       # channel -> (what it was made from, moved.Places)
        # 0.44.0: press anything and see what it does (keyfind.py), here and on the Edge screen.
        self._find_channel = "LIVE"
        self._find_watch = False
        self.finder = keyfind.KeyFinder(stick=lambda since: self._stick_since(since))

    # ---------------------------------------------------------------- helpers

    def log(self, text: str) -> None:
        with self.lock:
            self.events.insert(0, {"at": time.strftime("%d %b %H:%M"), "text": text})
            del self.events[30:]

    def install(self, channel: str) -> detect.Install | None:
        return next((i for i in self._installs() if i.channel == str(channel).upper()), None)

    def profile(self, channel: str) -> actionmaps.Profile | None:
        inst = self.install(channel)
        if not inst:
            return None
        p = inst.folder / gamefiles.ACTIONMAPS
        try:
            mt = p.stat().st_mtime
        except OSError:
            return None
        cached = self._profiles.get(inst.channel)
        if cached and cached[0] == mt:
            return cached[1]
        try:
            prof = actionmaps.parse(p.read_bytes())
        except (OSError, ET.ParseError):
            prof = None
        self._profiles[inst.channel] = (mt, prof)
        return prof

    def game_running(self, channel: str) -> bool:
        return str(channel).upper() in self.running

    # ---------------------------------------------------------------- may Link change the bindings (0.61.0)

    def may_change(self) -> bool:
        """Off (Assist → Backup): Link never writes the player's bindings and asks nothing about them. Another
        program looks after them. They are still shown, and backed up when that is on."""
        return self.prefs.get("game_change") is not False

    def _must_change(self) -> None:
        if not self.may_change():
            raise ops.OpError(MAY_NOT)

    def set_may_change(self, on: bool) -> None:
        if bool(on) == self.may_change():
            return
        with self.change_lock:                    # a write that has begun is finished first
            self.prefs.set("game_change", bool(on))
            held = self.pending.hold()
            for ch in list(self.known_bindings.of) if on else ():     # what the other program did meanwhile is no news
                self.known_bindings.set(ch, None)
        self.pending.edit_error = None
        self.lock_live()
        self.log("Link may change your bindings" if on else "Link does not change your bindings any more"
                 + (f" · {held} waiting change(s) are not saved any more" if held else ""))

    # ---------------------------------------------------------------- the safety check (0.34.2)

    def lookup(self, channel: str):
        ch = str(channel).upper()
        return lambda name: self.catalogue.action(ch, name)

    def places(self, channel: str) -> moved.Places:
        """Where the game has every action now, for the bindings a patch has left behind (moved.py)."""
        ch = str(channel).upper()
        inst, listed, pairs = self.install(ch), self.catalogue.info(ch) or {}, self.catalogue.pairs.get(ch)
        folder, stamp = inst.folder if inst else None, []
        for name in version.FILES if inst else ():
            try:
                stamp.append((folder / name).stat().st_mtime_ns)
            except OSError:
                stamp.append(None)
        made = (str(folder), tuple(stamp), listed.get("build"), listed.get("version"))
        kept = self._places.get(ch)
        if kept and kept[0] == made and kept[1].pairs is pairs:
            return kept[1]
        p = moved.Places(pairs, version.short(listed.get("build") or listed.get("version")),
                         version.game_build(folder)["version"] if inst else None)
        self._places[ch] = (made, p)
        return p

    def kinds(self, channel: str, now: bool = True):
        """How each binding is pressed, from the game's own list (press.py), or None while Link has no list.
        "" for one that does nothing any more, unless now is False: bindings from another version of the game."""
        ch = str(channel).upper()
        if not self.catalogue.has(ch):
            return None
        of, at = press.kinds_from(lambda am, act: self.catalogue.entry(ch, am, act)), self.places(ch)
        return (lambda am, act, mode=None, taps=None: "" if at.old(am, act) else of(am, act, mode, taps)) if now else of

    def label_of(self, channel: str):
        ch = str(channel).upper()
        return lambda am, act: self.catalogue.label(ch, act) or actionmaps.action_label(act)

    def _assess(self, channel: str, old: bytes, new: bytes, changes=None, mode: str = "edit") -> guard.Report:
        return guard.assess(old, new, lookup=self.lookup(channel), label_of=self.label_of(channel),
                            changes=changes, mode=mode, idle=self.places(channel).old)

    def _current(self, channel: str) -> bytes:
        inst = self.install(channel)
        if not inst:
            raise ops.OpError("Channel not installed")
        return (inst.folder / gamefiles.ACTIONMAPS).read_bytes()

    def _log_write(self, channel: str, kind: str, rows, old: bytes | None, new: bytes | None,
                   backup_id: str | None) -> dict | None:
        """One entry in game/writes.jsonl and a line in link.log for every write of bindings."""
        try:
            ra = guard.rebinds(actionmaps.parse(old)) if old else {}
            rb = guard.rebinds(actionmaps.parse(new)) if new else {}
        except ET.ParseError:
            ra, rb = {}, {}
        self.known_bindings.wrote(channel, ra, rb)
        lines, at = [], self.places(channel)
        for r in rows or []:
            k = (r.actionmap, r.action, r.prefix)
            if ra.get(k) == rb.get(k):
                continue
            lines.append({"actionmap": r.actionmap, "action": r.action, "prefix": r.prefix, "label": r.label,
                          "flight": r.flight, "before": list(ra[k]) if k in ra else None,
                          "after": list(rb[k]) if k in rb else None,
                          "before_label": r.before_label, "after_label": r.after_label})
        # An old line (moved.py) goes with the one that took its place where the game has the action now, or with the other old
        # one that said the same. To the player that is one line.
        tells: dict[tuple, dict] = {}
        for x in sorted(lines, key=lambda x: bool(at.old(x["actionmap"], x["action"]))):
            line, was = at.line((x["actionmap"], x["action"], x["prefix"])), (x["before"] or [""])[0]
            if at.old(x["actionmap"], x["action"]):
                to = tells.get(line) or tells.setdefault((*line, was.lower()), x)
            else:
                to = tells[line] = x
            if to is not x:
                x["with"] = "|".join((to["actionmap"], to["action"], to["prefix"]))
                if to["before"] is None and actionmaps.parse_input(was)[2]:
                    to["before_label"] = guard.label_input(was) + ", old place"
        if not lines:
            return None
        entry = {"id": uuid.uuid4().hex[:12], "at": time.time(), "channel": channel, "kind": kind,
                 "backup": backup_id, "lines": lines}
        self.writes.append(entry)
        told = self._told(entry)
        shown = "; ".join(f"{x['label']}: {x['before_label']} -> {x['after_label']}" for x in told[:12])
        log.info("bindings written %s (%s, backup %s): %s%s", channel, kind, backup_id, shown,
                 f" (+{len(told) - 12} more)" if len(told) > 12 else "")
        return entry

    def _lines(self, channel: str, changes: list) -> int:
        """How many bindings these are to the player: an old line that goes along with the new one is not one of its own."""
        at = self.places(channel)
        return len({at.line((c.actionmap, c.action, c.prefix)) for c in changes})

    @staticmethod
    def _told(entry: dict) -> list[dict]:
        """The lines of a write as the player knows them: without the old ones that went along with another."""
        return [x for x in entry["lines"] if not x.get("with")]

    def _write_changes(self, channel: str, changes: list, kind: str) -> tuple[bytes, str | None, dict | None]:
        """Check, back up, write and log. Raises when the check says no."""
        inst = self.install(channel)
        if not inst:
            raise ops.OpError("Channel not installed")
        data = (inst.folder / gamefiles.ACTIONMAPS).read_bytes()
        new = editor.apply(data, changes)
        rep = self._assess(inst.channel, data, new, changes)
        gp = guard.approve(rep, {a for c in changes for a in (c.acks or [])})
        before = backup.backup_channel(self.store, inst.channel, inst.folder, kind="before_restore", force=True)
        ops._safety_copy(inst.folder, inst.channel)
        # The player's Save (with LIVE unlocked), Undo or Put back is the consent; the write may come later.
        permit = writer.unlock_live(True) if writer.is_live(inst.folder) else None
        writer.write_files(inst.folder, {gamefiles.ACTIONMAPS: new}, permit=permit, guard=gp)
        bid = (before.get("backup") or {}).get("id")
        entry = self._log_write(inst.channel, kind, rep.rows, data, new, bid)
        self._watch_cache.pop(inst.channel, None)
        return new, bid, entry

    def apply_now(self, channel: str, changes: list, kind: str) -> dict:
        """Undo and Put back: written now, or when the game closes if it runs."""
        channel = channel.upper()
        self._must_change()
        if not changes:
            return {"written": False, "waiting": False, "nothing": True}
        if self.game_running(channel):
            self.pending.add_waiting(channel, changes)
            self.log(f"{channel}: {self._lines(channel, changes)} binding(s) to put back, written when the game closes")
            return {"written": False, "waiting": True}
        with self.change_lock:
            self._must_change()
            _new, _bid, entry = self._write_changes(channel, changes, kind)
        self._last_sync = 0
        self.log(f"{channel}: {kind} · {self._lines(channel, changes)} binding(s) written")
        return {"written": True, "waiting": False, "write": entry["id"] if entry else None}

    def check(self, channel: str) -> dict:
        """Check before saving: every waiting and unsaved change against the file as it is now."""
        channel = channel.upper()
        allc = self.pending.waiting(channel) + list(self.pending.draft.get(channel) or [])
        if not allc:
            return {"rows": [], "issues": [], "infos": [], "stops": 0, "confirms": 0, "missing": []}
        old = self._current(channel)
        rep = self._assess(channel, old, editor.apply(old, allc), allc)
        have = {a for c in allc for a in (c.acks or [])}
        from dataclasses import asdict
        return rep.as_dict() | {"missing": [asdict(i) for i in rep.missing(have)]}

    def keep(self, channel: str) -> None:
        self.pending.keep(channel.upper())

    def undo_write(self, write_id: str, keys: list[str] | None = None) -> dict:
        e = self.writes.get(str(write_id))
        if not e:
            raise ops.OpError("That change is not in the log any more")
        sel = [x for x in e["lines"] if not keys or (x.get("with") or f"{x['actionmap']}|{x['action']}|{x['prefix']}") in keys]
        changes = []
        for x in sel:
            b = x.get("before")
            if b is None:
                inp = (x.get("after") or [None])[0] or f"{x['prefix']}1_ "
                changes.append(editor.Change(x["actionmap"], x["action"], inp, remove=True, label=x["label"],
                                             note="undo", acks=[guard.ALL]))
            else:
                changes.append(editor.Change(x["actionmap"], x["action"], b[0], b[1], b[2], label=x["label"],
                                             note="undo", acks=[guard.ALL]))
        r = self.apply_now(e["channel"], changes, "undo")
        if not keys:
            self.pending.keep(e["channel"])
        return r

    def put_back(self, channel: str, actionmap: str, action: str, prefix: str, backup_id: str) -> dict:
        """One binding back from a backup. An input it takes back from another action gets that
        action's value from the same backup."""
        channel = channel.upper()
        files = self.store.files(str(backup_id))
        if gamefiles.ACTIONMAPS not in files:
            raise ops.OpError("That backup has no bindings")
        rb_b = guard.rebinds(actionmaps.parse(files[gamefiles.ACTIONMAPS]))
        rb_n = guard.rebinds(actionmaps.parse(self._current(channel)))
        lab = self.label_of(channel)
        changes: list = []

        def to(k: tuple, val, label: str) -> None:
            if val is None:
                if k in rb_n:
                    changes.append(editor.Change(k[0], k[1], rb_n[k][0], remove=True, label=label, note="putback",
                                                 acks=[guard.ALL]))
            elif rb_n.get(k) != tuple(val):
                changes.append(editor.Change(k[0], k[1], val[0], val[1], val[2], label=label, note="putback",
                                             acks=[guard.ALL]))

        key = (actionmap, action, prefix)
        want = rb_b.get(key)
        to(key, want, guard.FLIGHT.get((actionmap, action), (lab(actionmap, action),))[0])
        if want and actionmaps.parse_input(want[0] or "")[2]:
            for k, v in rb_n.items():
                if k != key and (v[0] or "").lower() == (want[0] or "").lower() and rb_b.get(k) != v:
                    to(k, rb_b.get(k), lab(k[0], k[1]))
        return self.apply_now(channel, changes, "putback")

    # ---------------------------------------------------------------- the watch (0.34.2)

    def flight_watch(self, channel: str) -> list[dict]:
        """Flight controls that had a stick and have none now, with the newest backup that had it."""
        channel = str(channel).upper()
        inst = self.install(channel)
        if not inst or not self.may_change():
            return []
        try:
            mt = (inst.folder / gamefiles.ACTIONMAPS).stat().st_mtime
        except OSError:
            return []
        items = self.store.list(channel)
        good = self.pins.good.get(channel)
        if good:                                  # 0.35.0: Known good is the one to compare with
            items = [b for b in items if b["id"] == good] or items
        sig = (mt, len(items), items[0]["id"] if items else None, good,
               json.dumps(self.dismissed.get(channel) or {}, sort_keys=True), self.catalogue.has(channel))
        cached = self._watch_cache.get(channel)
        if cached and cached[0] == sig:
            return cached[1]
        out: list[dict] = []
        prof = self.profile(channel)
        if prof is not None:
            rb = guard.rebinds(prof)
            lk = self.lookup(channel)
            missing = [m for m in guard.FLIGHT if not guard.effective(rb, lk, (m[0], m[1], "js"))]
            found: dict[tuple, tuple] = {}
            for meta in items[:WATCH_BACKUPS] if missing else []:
                if len(found) == len(missing):
                    break
                try:
                    data = self.store.files(meta["id"]).get(gamefiles.ACTIONMAPS)
                    rbb = guard.rebinds(actionmaps.parse(data)) if data else None
                except Exception:  # noqa: BLE001 - a broken backup is skipped
                    rbb = None
                if not rbb:
                    continue
                for m in missing:
                    if m not in found:
                        eff = guard.effective(rbb, lk, (m[0], m[1], "js"))
                        if eff:
                            found[m] = (meta, eff)
            dis = self.dismissed.get(channel) or {}
            for m in missing:
                if m not in found:
                    continue
                meta, eff = found[m]
                key = f"{m[0]}|{m[1]}|js"
                if dis.get(key) == eff:
                    continue
                out.append({"key": key, "actionmap": m[0], "action": m[1], "prefix": "js",
                            "label": guard.FLIGHT[m][0], "was": eff, "was_label": guard.label_input(eff),
                            "backup": meta["id"], "until": meta.get("last_seen_at") or meta.get("created_at")})
        self._watch_cache[channel] = (sig, out)
        return out

    def dismiss_watch(self, channel: str, key: str) -> None:
        channel = channel.upper()
        w = next((x for x in self.flight_watch(channel) if x["key"] == key), None)
        if not w:
            return
        self.dismissed.setdefault(channel, {})[key] = w["was"]
        try:
            self._watch_path.write_text(json.dumps(self.dismissed), encoding="utf-8")
        except OSError:
            pass
        self._watch_cache.pop(channel, None)

    def last_write(self, channel: str) -> dict | None:
        items = self.writes.list(str(channel).upper())
        if not items:
            return None
        e = items[0]
        told = self._told(e)
        return {"id": e["id"], "at": e["at"], "kind": e["kind"], "n": len(told), "backup": e.get("backup"), "lines": told[:60]}

    def keep_card(self, channel: str) -> dict | None:
        """'You flew one session with the N bindings saved at …': once, after the first session."""
        a = self.pending.after.get(str(channel).upper()) or {}
        if not self.may_change() or not a.get("checked") or a.get("kept") or a.get("reset") or not a.get("write"):
            return None
        e = self.writes.get(a["write"])
        if not e:
            return None
        return {"write": e["id"], "at": e["at"], "n": len(self._told(e))}

    # Game.log: the order the game gave the sticks this session ("Connected joystick0: …").

    def set_log_channel(self, channel: str | None) -> None:
        with self.lock:
            channel = channel.upper() if channel else None
            if channel != self.log_channel:
                self.log_channel = channel
                self.session_devices = []
                self._session_told = None

    def on_new_log(self) -> None:
        with self.lock:
            self.session_devices = []
            self._session_told = None

    def feed_log_line(self, line: str) -> None:
        if "Connected joystick" not in line:
            return
        m = _JOY_LINE.search(line)
        if not m:
            return
        js = int(m.group(1)) + 1
        with self.lock:
            self.session_devices = [d for d in self.session_devices if d["js"] != js] + \
                [{"js": js, "name": m.group(2).strip(), "key": m.group(3).upper()}]
            self._session_seen = time.time()

    def session_order(self, channel: str | None = None) -> dict | None:
        with self.lock:
            devs = list(self.session_devices)
            ch = self.log_channel
        if not devs or not ch or (channel and channel.upper() != ch):
            return None
        current = {d["key"]: d["js"] for d in devs}
        locks = {k: v for k, v in self.choices.locks.items() if k in current}
        known = (self.known_order.get(ch) or {}).get("order") or {}
        return {
            "channel": ch,
            "devices": sorted(devs, key=lambda d: d["js"]),
            "swaps": joysticks.swap_commands(current, locks),
            "wrong": [{"name": d["name"], "js": d["js"], "want": locks[d["key"]]} for d in devs
                      if d["key"] in locks and locks[d["key"]] != d["js"]],
            "moved": [{"name": d["name"], "js": d["js"], "was": known[d["key"]]} for d in devs
                      if d["key"] not in locks and d["key"] in known and known[d["key"]] != d["js"]],
        }

    # Sticks that drop off USB while the game runs.

    def _stick_name(self, vp: tuple[int, int]) -> tuple[str, int | None, list[str]]:
        prof = self.profile(self.log_channel or self.view_channel)
        for s in joysticks.game_sticks(prof):
            if (s["vendor"], s["product"]) == vp:
                labels = sorted({actionmaps.action_label(b.action) for b in (prof.active if prof else [])
                                 if b.kind == "joystick" and b.instance == s["js"]})
                return s["name"], s["js"], labels
        return f"Controller {vp[0]:04X}:{vp[1]:04X}", None, []

    def lost_list(self) -> list[dict]:
        out = []
        for vp, at in sorted(self.lost.lost.items(), key=lambda kv: kv[1]):
            name, js, labels = self._stick_name(vp)
            out.append({"name": name, "js": js, "since": at, "bindings": len(labels), "labels": labels[:6]})
        return out

    def _tell(self, title: str, text: str) -> None:
        if self._notify:
            try:
                self._notify(title, text)
            except Exception:  # noqa: BLE001
                pass

    # 7Hills Link's own buttons (voice, AI) against the game's bindings.

    def _link_inputs(self, channel: str) -> list[dict]:
        if not self._link_buttons:
            return []
        try:
            items = list(self._link_buttons() or [])
        except Exception:  # noqa: BLE001
            return []
        game = joysticks.game_sticks(self.profile(channel))
        out = []
        for it in items:
            ids = (int(it["vid"]), int(it["pid"])) if it.get("vid") else joysticks.ids_from_sdl_guid(it.get("guid"))
            js = None
            if ids:
                cands = [g for g in game if (g["vendor"], g["product"]) == ids]
                if len(cands) > 1:
                    named = [g for g in cands if (g["name"] or "").strip().lower() == (it.get("device") or "").strip().lower()]
                    cands = named or cands[:1]
                js = cands[0]["js"] if cands else None
            out.append({**it, "js": js, "input": f"js{js}_button{int(it['button'])}" if js and it.get("button") else None})
        return out

    def link_keys(self) -> list[dict]:
        """7Hills Link's own keys and mouse buttons, each with the input as the game would write it ("lctrl+f9")."""
        try:
            items = list(self._link_keys() or []) if self._link_keys else []
        except Exception:  # noqa: BLE001
            return []
        out = []
        for it in items:
            keys = [keyfind.vk_name(v) for v in it.get("vks") or []]
            if keys and all(keys):          # a key the game has no name for is not on the drawing either
                out.append({"key": it["key"], "name": it.get("name") or it["key"], "input": "+".join(keys)})
        return out

    def link_buttons(self, channel: str) -> list[dict]:
        out = []
        for it in self._link_inputs(channel):
            game_uses = [u["label"] for u in self.uses(channel, it["input"], link=False) if not u.get("idle")] if it["input"] else []
            out.append({"key": it["key"], "name": it.get("name") or it["key"],
                        "label_js": f"JS{it['js']} B{int(it['button'])}" if it["js"] else None, "game": game_uses})
        return out

    def edge_warnings(self) -> list[dict]:
        """For the Edge window's bar (edgewin.edge_status)."""
        out = []
        ch = sorted(self.running)[0] if self.running else self.view_channel
        for w in self.flight_watch(ch):
            out.append({"level": "caution", "text": f"{w['label']} is on no stick",
                        "sub": f"It was on {w['was_label']}. See 7Hills Link › Game."})
        so = self.session_order(ch) if ch in self.running else None
        if so and so["swaps"]:
            out.append({"level": "caution", "text": "Sticks in another order this session",
                        "sub": ", ".join(f"{d['name']} is JS{d['js']}" for d in so["wrong"]) or None,
                        "cmd": so["swaps"][0]["command"], "more": len(so["swaps"]) - 1})
        if self.live.active() and self.live.via == "dinput" and self._seated_now():
            for lim in flight.limiters(self, ch):
                out.append({"level": "caution", "text": f"{lim['label']} at {lim['pct']} %",
                            "sub": f"{lim['input']} · {lim['why']}"})
        for x in self.lost_list():
            more = f" and {x['bindings'] - 3} more" if x["bindings"] > 3 else ""
            out.append({"level": "warning", "text": f"{x['name']} disconnected",
                        "sub": (", ".join(x["labels"][:3]) + more + " are on it. " if x["labels"] else "")
                        + "Plug it back in. If it stays dead, the game may need a restart."})
        return out

    # ---------------------------------------------------------------- backups

    def backup(self, channel: str, kind: str = "auto", name: str | None = None, force: bool = False) -> dict:
        inst = self.install(channel)
        if not inst:
            return {"result": "missing", "backup": None}
        r = backup.backup_channel(self.store, inst.channel, inst.folder, kind=kind, name=name, force=force)
        if r["result"] == "saved":
            b = r["backup"]
            self.log(f"{inst.channel} backed up · {backup.describe(b)}" if b.get("kind") != "version_snapshot"
                     else f"{inst.channel} {b.get('game_version') or ''} found · version snapshot saved")
            self._last_sync = 0
        return r

    def backup_now(self, name: str | None = None) -> list[dict]:
        out = []
        for inst in list(self._installs()):
            if inst.channel in self.running:
                continue
            out.append({"channel": inst.channel, **self.backup(inst.channel, "manual", name, force=True)})
        return out

    def _on_closed(self, channel: str) -> None:
        inst = self.install(channel)
        if not inst:
            return
        if self.prefs.get("game_backup"):
            try:
                self.backup(channel)
            except Exception as e:  # noqa: BLE001
                self.log(f"{channel} backup failed: {str(e)[:80]}")
        after = self.pending.after.get(channel)
        if after and not after.get("checked") and after.get("at", 0) < self.closed_at.get(channel, 0):
            reset = editor.reset_check(after, gamefiles.read_channel(inst.folder))
            self.pending.mark_checked(channel, reset)
            if reset:
                self.log(f"{channel}: {reset['why']}. Restore is ready.")
        self._note_order(channel)
        self._write_waiting(channel)
        self._watch_cache.pop(channel, None)
        self._look_changed(channel)

    def _look_changed(self, channel: str) -> None:
        """Also for a channel nobody looks at: what it has now is known from here, and a change is in the log."""
        try:
            told = self.changed(channel)
        except Exception as e:  # noqa: BLE001 - the backup and the rest go on
            log.warning("changed bindings %s: %s", channel, e)
            return
        if told:
            self.log(f"{channel}: {told['n']} binding(s) changed, and not from Link")

    def _note_order(self, channel: str) -> None:
        prof = self.profile(channel)
        sticks = joysticks.game_sticks(prof)
        if not sticks:
            return
        now = {joysticks.stick_key(s): s["js"] for s in sticks}
        with self.lock:
            known = self.known_order.get(channel) or {}
            if not known:
                self.known_order[channel] = {"order": now, "moved": []}
            else:
                old = known.get("order") or {}
                moved = [{"key": k, "was": old[k], "now": n} for k, n in now.items() if k in old and old[k] != n]
                if moved:
                    known["moved"] = moved
                    self.log(f"{channel}: {len(moved)} stick(s) came up with new numbers")
                known["order"] = now
            try:
                self._order_path.write_text(json.dumps(self.known_order), encoding="utf-8")
            except OSError:
                pass

    def dismiss_moved(self, channel: str) -> None:
        with self.lock:
            k = self.known_order.get(channel.upper())
            if k:
                k["moved"] = []
                try:
                    self._order_path.write_text(json.dumps(self.known_order), encoding="utf-8")
                except OSError:
                    pass

    # ---------------------------------------------------------------- cloud

    def _sync(self) -> None:
        token = self._token()
        if not token or not self.prefs.get("game_cloud"):
            self.cloud_state = "off"
            return
        for meta in self.store.pending_upload():
            try:
                r = self.api.upload_backup(token, *self.store.for_upload(meta["id"]))
                self.store.update(meta["id"], cloud={"id": r.get("id") or meta["id"], "at": time.time()})
                self.cloud_state, self.cloud_error = "ok", None
            except self.api.ApiError as e:
                if e.status == 401:
                    self._on_refused(e)
                    self.cloud_state, self.cloud_error = "error", "This PC is not linked to 7Net"
                elif e.status in (404, 405, 501):
                    self.cloud_state, self.cloud_error = "unavailable", "7Net does not take backups right now. They are kept on this PC and sent later."
                else:
                    self.cloud_state, self.cloud_error = "error", e.message[:160]
                return
            except OSError as e:
                self.cloud_error = str(e)[:160]
                return
        self.cloud_state = "ok"

    def cloud_list(self, channel: str | None = None) -> list[dict]:
        token = self._token()
        if not token:
            return []
        try:
            items = self.api.list_backups(token, channel)
        except self.api.ApiError:
            return []
        local = {m.get("id") for m in self.store.list()}
        for it in items:
            it["local"] = it.get("id") in local
        return items

    def fetch_cloud(self, cloud_id: str) -> dict:
        token = self._token()
        if not token:
            raise ops.OpError("Link this PC to 7Net first")
        meta = self.store.add_blob(self.api.download_backup(token, cloud_id))
        self.store.update(meta["id"], cloud={"id": cloud_id, "at": time.time()})
        return meta

    # ---------------------------------------------------------------- copy / restore

    def plan_copy(self, source: str, target: str, groups: list[str]) -> dict:
        self._must_change()
        s, t = self.install(source), self.install(target)
        if not s or not t:
            raise ops.OpError("Channel not installed")
        files = gamefiles.read_channel(s.folder)
        if not files:
            raise ops.OpError(f"{s.channel} has no settings to copy yet. Start the game once.")
        if "characters" in groups:
            files |= gamefiles.read_characters(s.folder)
        plan = ops.make_plan("copy", f"{s.channel} (now)", s.channel, files, t, list(self._installs()), groups)
        plan.lookup = self.lookup(t.channel)
        a, b = version.short(version.game_build(s.folder)["version"]), version.short(version.game_build(t.folder)["version"])
        return self._keep(plan) | {"versions": [a, b] if a and b and a != b else None}

    def copy_targets(self, source: str) -> list[dict]:
        """Where the source can be copied to, and what is there now."""
        source, out = str(source).upper(), []
        prof = self.profile(source)
        for inst in self._installs():
            if inst.channel == source:
                continue
            have, at = self.profile(inst.channel), self.places(inst.channel)
            n = len(putback.diff(at.counting(guard.rebinds(have)), at.today(guard.rebinds(prof)), None,
                                 self.lookup(inst.channel) if self.catalogue.has(inst.channel) else None)) if have and prof else None
            out.append({"channel": inst.channel, "running": self.game_running(inst.channel), "new": gamefiles.is_new(inst.folder), "differ": n})
        return sorted(out, key=lambda x: (x["channel"] == "LIVE", detect.CHANNELS.index(x["channel"]) if x["channel"] in detect.CHANNELS else 99))

    def fill_new(self) -> list[str]:
        """"Fill a new channel from LIVE by itself" (0.61.0): a channel the game has never run in gets LIVE's settings.
        One that has settings is never touched, and never LIVE. Tried once per channel while Link runs."""
        live = self.install("LIVE")
        if not self.prefs.get("game_fill") or not self.may_change() or not live or gamefiles.is_new(live.folder):
            return []
        done = []
        for inst in list(self._installs()):
            if inst.channel == "LIVE" or inst.channel in self._filled or self.game_running(inst.channel) or not gamefiles.is_new(inst.folder):
                continue
            self._filled.add(inst.channel)
            try:
                self.run_plan(self.plan_copy("LIVE", inst.channel, [*gamefiles.DEFAULT_GROUPS, "characters"])["id"])
            except (ops.OpError, writer.Refused, guard.Refused, OSError, ET.ParseError) as e:
                self.log(f"{inst.channel} not filled from LIVE: {str(e)[:100]}")
                continue
            done.append(inst.channel)
            self._tell(f"{inst.channel} has your settings from LIVE", "Your bindings, game settings and characters are in place for the first start.")
        return done

    def plan_restore(self, backup_id: str, target: str, groups: list[str]) -> dict:
        self._must_change()
        t = self.install(target)
        meta = self.store.get(backup_id)
        if not t or not meta:
            raise ops.OpError("Backup or channel not found")
        files = self.store.files(backup_id)
        label = meta.get("name") or {"version_snapshot": "Version snapshot", "before_restore": "Before restore"}.get(meta.get("kind"), "Automatic")
        plan = ops.make_plan("restore", f"{label} · {meta.get('channel')} · {meta.get('created_at', '')[:16].replace('T', ' ')}",
                             meta.get("channel", ""), files, t, list(self._installs()), groups, backup_id)
        plan.lookup = self.lookup(t.channel)
        return self._keep(plan)

    def _keep(self, plan: ops.Plan) -> dict:
        now = time.time()
        with self.lock:
            for k in [k for k, p in self.plans.items() if now - p.created > PLAN_TTL]:
                self.plans.pop(k, None)
            self.plans[plan.id] = plan
        return plan.as_dict()

    def set_override(self, plan_id: str, source_instance: int, target_instance) -> dict:
        plan = self.plans[plan_id]
        plan.overrides[int(source_instance)] = None if target_instance in (None, "", "skip") else int(target_instance)
        return plan.as_dict()

    def run_plan(self, plan_id: str, typed: str | None = None) -> dict:
        plan = self.plans.get(plan_id)
        if not plan:
            raise ops.OpError("This step expired. Start again.")
        confirmation = writer.confirm(typed or "", plan.target_channel) if plan.needs_word else None
        self.busy = True
        try:
            with self.change_lock:
                self._must_change()
                r = ops.execute(plan, self.store, confirmation)
            self._log_write(plan.target_channel, plan.mode, r.pop("guard_rows", []), r.pop("old_actionmaps", None),
                            r.pop("new_actionmaps", None), r.get("before_restore"))
            self._watch_cache.pop(plan.target_channel, None)
        finally:
            self.busy = False
        self.plans.pop(plan_id, None)
        self.pending.clear_reset(plan.target_channel)
        self.log(f"{'Copied' if plan.mode == 'copy' else 'Restored'} {plan.source_label} into {plan.target_channel}")
        self._last_sync = 0
        return r

    def export_sheet(self, backup_id: str | None, channel: str | None = None) -> dict:
        if backup_id:
            meta = self.store.get(backup_id)
            files = self.store.files(backup_id)
        else:
            inst = self.install(channel or "LIVE")
            if not inst:
                raise ops.OpError("Channel not installed")
            v = version.game_build(inst.folder)
            meta = {"channel": inst.channel, "game_version": v["version"], "game_build": v["build"],
                    "created_at": time.strftime("%Y-%m-%dT%H:%M")}
            files = gamefiles.read_channel(inst.folder)
        ch = str((meta or {}).get("channel") or "LIVE")
        at = self.places(ch)
        now = (meta or {}).get("game_version") == at.game       # a backup from before a patch is as it was then
        out = export.write_exports(files, meta or {}, self._owner(), self.kinds(ch, now), at.words if now else None)
        export.open_path(out["html"])
        return out

    # ---------------------------------------------------------------- joysticks

    def watch_sticks(self, on: bool, who: str = "game") -> None:
        self.live.watch(on, who)

    def sticks(self, channel: str) -> dict:
        channel = channel.upper()
        prof = self.profile(channel)
        game = joysticks.game_sticks(prof)
        live = self.live.sticks if self.live.want else []
        m = joysticks.match(live, game)
        plugged = set(m.values())
        # 0.34.2: per stick, the newest button or hat of the last few seconds, else the newest axis,
        # so a press is not hidden by an axis that moves on another stick (or on the same one).
        shown: dict[int, dict] = {}
        if self.live.want:
            now = time.time()
            for ev in list(self.live.events):
                js_n = m.get(ev["dev"]) if now - ev["at"] < PRESS_SHOWN_S else None
                if js_n is None:
                    continue
                cur = shown.get(js_n)
                if cur is None or ev["kind"] != "axis" or cur["kind"] == "axis":
                    shown[js_n] = ev
        known = (self.known_order.get(channel) or {})
        moved = {x["key"]: x["was"] for x in known.get("moved") or []}
        watching = self.live.want and not self.live.error
        named_axes = self.live.via == "dinput"        # 0.35.0: the game's own axis names
        lk = self.lookup(channel) if self.catalogue.has(channel) else None
        lab = self.label_of(channel)
        on_js: dict[int, list[str]] = {}
        axes_on: dict[int, list[str]] = {}
        wrong: dict[int, list[dict]] = {}
        for b in (prof.active if prof else []):
            if b.kind == "joystick" and b.instance is not None:
                on_js.setdefault(b.instance, []).append(actionmaps.action_label(b.action))
                if guard.is_axis(b.input):
                    axes_on.setdefault(b.instance, []).append(lab(b.actionmap, b.action))
                    entry = lk(b.action) if lk else None
                    if entry is not None and guard.takes_axis(entry) is False:
                        wrong.setdefault(b.instance, []).append(
                            {"input": guard.label_input(b.input), "label": lab(b.actionmap, b.action)})
        dev_of = {js: dev for dev, js in m.items()}
        talk: dict[int, list[int]] = {}
        for it in self._link_inputs(channel):
            if it.get("js") and it.get("button"):
                talk.setdefault(it["js"], []).append(int(it["button"]))
        grem = self.gremlin_status() if any(g.get("virtual") for g in game) else None
        out = []
        for s in game:
            key = joysticks.stick_key(s)
            ev = shown.get(s["js"])
            pressed = ev["input"] if ev else None
            kind = ev.get("kind") if ev else None
            # What the press does in the game. 0.35.0: axes too, when DirectInput gives their names.
            does = [u["label"] for u in self.uses(channel, f"js{s['js']}_{pressed}")] \
                if pressed and (kind in ("button", "hat") or (kind == "axis" and named_axes)) else []
            value = None
            if pressed and kind == "axis" and named_axes:
                v = (self.live.axes.get(dev_of.get(s["js"])) or {}).get(pressed)
                value = None if v is None else int(round((v + 1) / 2 * 100))
            is_plugged = (s["js"] in plugged) if watching else None
            row = {**s, "key": key, "nick": self.choices.nicks.get(key, ""), "lock": self.choices.locks.get(key),
                   "plugged": is_plugged, "pressed": pressed, "pressed_kind": kind, "does": does,
                   "named_axes": named_axes, "value": value,
                   "dead": sorted(set(on_js.get(s["js"], [])))[:8] if is_plugged is False else [],
                   "was": moved.get(key), "axes_bound": sorted(set(axes_on.get(s["js"], [])))[:6],
                   "wrong_axis": wrong.get(s["js"], [])[:3], "talk": _ranges(sorted(set(talk.get(s["js"], []))))}
            if s.get("virtual"):
                row["feeds"] = sorted(set(on_js.get(s["js"], [])))[:4]
                if grem:
                    me = (dev_of.get(s["js"]) or "")
                    row["gremlin"] = {"running": grem.get("running"), "errors": grem.get("errors"),
                                      "vjoy_missing": grem.get("vjoy_missing"),
                                      "this_vjoy": me if isinstance(me, str) and me.startswith("{") else None}
            out.append(row)
        # Bindings on a JS number with no device behind it go nowhere.
        devs = {s["js"] for s in game}
        for n in sorted(k for k in on_js if k not in devs):
            labels = sorted(set(on_js[n]))
            out.append({"js": n, "name": "No device", "guid": None, "vendor": None, "product": None,
                        "bindings": len(on_js[n]), "virtual": False, "key": f"GHOST{n}", "nick": "", "lock": None,
                        "plugged": None, "pressed": None, "pressed_kind": None, "does": [], "dead": labels[:8],
                        "ghost": True, "was": None})
        current = {s["key"]: s["js"] for s in out if not s.get("ghost")}
        locks = {k: v for k, v in self.choices.locks.items() if k in current}
        running = channel in self.running
        return {"channel": channel, "sticks": out, "swaps": joysticks.swap_commands(current, locks),
                "moved": [x for x in out if x["was"]], "live_error": self.live.error,
                "unmatched": [st for st in live if st["dev"] not in m],
                "session": self.session_order(channel) if running else None,
                "lost": self.lost_list() if running else []}

    def pressed_input(self, channel: str, since: float | None = None, kinds: list | None = None) -> dict | None:
        """(0.35.0: kinds may include "axis" when DirectInput reads the sticks: a new binding waits
        for an axis when the action takes one.)"""
        if kinds and "axis" in kinds and self.live.via != "dinput":
            kinds = [k for k in kinds if k != "axis"]
        return self._pressed_input(channel, since, kinds)

    def _pressed_input(self, channel: str, since: float | None = None, kinds: list | None = None) -> dict | None:
        """The last stick input, as the game names it (js4_button14). With `since` (0.34.2, a new binding
        waits for one press): the FIRST input after that moment of those kinds."""
        if since is not None:
            ev = self.live.first_since(float(since), set(kinds or ("button", "hat")))
            if not ev:
                return None
            last = ev
        else:
            last = self.live.last
            if not last or time.time() - last["at"] > 30:
                return None
        game = joysticks.game_sticks(self.profile(channel))
        js = joysticks.match(self.live.sticks, game).get(last["dev"])
        if js is None:
            return {"unknown": True, "at": last["at"]}
        g = next((s for s in game if s["js"] == js), {})
        return {"input": f"js{js}_{last['input']}", "js": js, "kind": last["kind"], "device": g.get("name"),
                "nick": self.choices.nicks.get(joysticks.stick_key(g), ""), "at": last["at"]}

    # ---------------------------------------------------------------- press and see (0.44.0)

    def _stick_since(self, since: float) -> dict | None:
        r = self._pressed_input(self._find_channel, since, ["button", "hat"])
        return {k: r.get(k) for k in ("input", "device", "nick", "unknown")} if r else None

    def find_press(self, channel: str, on: bool = True) -> dict:
        """One listening for a key, a mouse button or a stick button, and what the first press does.
        Called again and again by the page while it shows: {state, left, input, label, uses}."""
        f = self.finder
        if not on:
            f.stop()
        elif f.state in ("idle", "timeout") or (f.state == "found" and time.time() - (f.found or {}).get("at", 0) > keyfind.SHOW_S):
            self._find_channel = str(channel or "LIVE").upper()
            if not self._find_watch:
                self._find_watch = True
                self.live.watch(True, "find")
            f.start()
        if f.state != "listening" and self._find_watch:
            self._find_watch = False
            self.live.watch(False, "find")
        out: dict = {"state": f.state, "left": max(0, round(f.until - time.time())) if f.state == "listening" else 0}
        if f.found:
            inp = f.found.get("input")
            out.update({"input": inp, "kind": f.found.get("kind"), "device": f.found.get("nick") or f.found.get("device"),
                        "unknown": bool(f.found.get("unknown"))})
            if inp:
                out["label"] = self._input_words(inp)
                out["uses"] = [{**u, "mode": mode_label(u["actionmap"]) if u.get("actionmap") else ""} for u in self.uses(self._find_channel, inp)]
        return out

    def find_again(self, channel: str) -> dict:
        self.finder.stop()
        return self.find_press(channel, True)

    @staticmethod
    def _input_words(inp: str) -> str:
        """"kb1_lalt+n" -> "Left Alt + N", "js4_button7" -> "JS4 B7"."""
        prefix, _, key = str(inp).partition("_")
        if prefix.startswith("js"):
            return prefix.upper() + " " + key.replace("button", "B").replace("_", " ")
        words = {"lalt": "Left Alt", "ralt": "Right Alt", "lctrl": "Left Ctrl", "rctrl": "Right Ctrl", "lshift": "Left Shift", "rshift": "Right Shift",
                 **{"np_" + str(i): "Num " + str(i) for i in range(10)}, "np_add": "Num +", "np_subtract": "Num -", "np_multiply": "Num *",
                 "np_divide": "Num /", "np_period": "Num .", "np_enter": "Num Enter", "mouse2": "Right mouse button", "mouse3": "Middle mouse button",
                 "mouse4": "Mouse 4", "mouse5": "Mouse 5", "pgup": "Page Up", "pgdn": "Page Down", "capslock": "Caps Lock"}
        return " + ".join(words.get(k) or (k.upper() if len(k) <= 3 else k.capitalize()) for k in key.split("+") if k)

    def clashes(self, channel: str) -> list[dict]:
        """The player's own binds with two or more actions on one press, in words, for the Edge screen.
        Two actions that never work at the same time (on foot and in the ship) are no clash."""
        prof, kinds = self.profile(channel), self.kinds(channel)
        out = []
        for c in actionmaps.conflicts(prof, kinds) if prof else []:
            here = [b for b in prof.active if b.input.lower() == c["input"].lower() and b.action in c["actions"]]
            maps = sorted({b.actionmap for b in here})
            out.append({"input": c["input"], "label": self._input_words(c["input"]), "press": c["press"] or "",
                        "actions": c["labels"], "modes": [mode_label(m) for m in maps],
                        # With the game's list only what one press really does together is in here (0.48.0).
                        "same_mode": kinds is not None or len(maps) < len(here)})
        return sorted(out, key=lambda c: (not c["same_mode"], c["input"]))

    # ---------------------------------------------------------------- editor

    def unlock_live(self, acknowledged: bool) -> None:
        self.permit = writer.unlock_live(acknowledged)
        self.log("LIVE unlocked for the binding editor")

    def lock_live(self) -> None:
        if self.permit:
            self.permit.revoke()
        self.permit = None

    def live_unlocked(self) -> bool:
        return bool(self.permit and self.permit.valid)

    def _modes(self, channel: str) -> set[str] | None:
        return self.catalogue.mode_names(channel) if self.catalogue.has(channel) else set()

    def uses(self, channel: str, inp: str, link: bool = True) -> list[dict]:
        """What this input does now in the channel: the player's bindings plus the game's defaults
        the player has not changed, and (0.34.2) 7Hills Link's own talk buttons on it."""
        channel = channel.upper()
        prof = self.profile(channel)
        inp_l = (inp or "").lower()
        here = keycaps.spot(inp_l)          # a mouse button can stand as "kb1_mouse4" and as "mo1_mouse4"
        out = []
        mine = set()
        if prof:
            at = self.places(channel)
            for b, old in at.shown(prof.bindings):
                if not b.removed and keycaps.spot(b.input) == here:
                    mine.add((b.actionmap, b.action))
                    said = f" ({at.words(b.actionmap, b.action).lower()})" if old else ""
                    out.append({"actionmap": b.actionmap, "action": b.action, "label": actionmaps.action_label(b.action) + said,
                                "press": b.activation or b.press, "source": "mine"} | ({"idle": True} if old else {}))
        prefix = inp_l[:2]
        key = inp_l.split("_", 1)[1] if "_" in inp_l else ""
        both = ("kb", "mo") if prefix in ("kb", "mo") else (prefix,)
        changed = {(b.actionmap, b.action, (b.input or "").lower()[:2]) for b in prof.bindings} if prof else set()
        for dev, a in [(d, a) for d in both for a in self.catalogue.default_users(channel, d, key)]:
            if (a["map"], a["name"], dev) in changed or (a["map"], a["name"]) in mine:
                continue
            if prefix == "js" and not inp_l.startswith("js1_"):
                continue    # the game's joystick defaults are for js1
            out.append({"actionmap": a["map"], "action": a["name"], "label": a.get("label") or a["name"],
                        "press": a.get("mode") or "", "source": "default"})
        if link:
            for it in self._link_inputs(channel):
                if it.get("input") and keycaps.spot(it["input"]) == here:
                    out.append({"actionmap": "", "action": "", "label": "7Hills Link · " + (it.get("name") or it["key"]),
                                "press": "hold", "source": "link"})
        return out

    def drop_waiting(self, channel: str) -> dict:
        self.pending.drop_waiting(channel.upper())
        return self.editor_status(channel)

    def save(self, channel: str, acks: list | None = None) -> dict:
        channel = channel.upper()
        self._must_change()
        inst = self.install(channel)
        if not inst:
            raise ops.OpError("Channel not installed")
        if writer.is_live(inst.folder) and not self.live_unlocked():
            raise writer.Refused("LIVE is locked. Unlock it from the warning first.")
        # Prove the changes apply cleanly to the file as it is now, and pass the check, before keeping them.
        data = (inst.folder / gamefiles.ACTIONMAPS).read_bytes()
        changes = list(self.pending.draft.get(channel) or [])
        allc = self.pending.waiting(channel) + changes
        rep = self._assess(channel, data, editor.apply(data, allc), allc)
        if rep.stops:
            raise editor.EditError("Stopped: " + "; ".join(i.text for i in rep.stops[:3]))
        extra = [str(a) for a in (acks or [])]
        miss = rep.missing({a for c in allc for a in (c.acks or [])} | set(extra))
        if miss:
            raise editor.EditError("Needs your yes first: " + "; ".join(i.text for i in miss[:3]))
        if extra:
            for c in changes:     # kept with the changes: the write after the game closes checks again
                c.acks = sorted(set(c.acks or []) | set(extra))
        self.pending.save(channel)
        if self.game_running(channel):
            self.log(f"{channel}: {self._lines(channel, changes)} change(s) saved, written when the game closes")
            return {"written": False, "waiting": True, **self.editor_status(channel)}
        self._write_waiting(channel)
        return {"written": True, "waiting": False, **self.editor_status(channel)}

    def _write_waiting(self, channel: str) -> None:
        changes = self.pending.waiting(channel)
        inst = self.install(channel)
        if not changes or not inst or self.game_running(channel) or not self.may_change():
            return
        try:
            notes = {c.note for c in changes}
            kind = "putback" if notes == {"putback"} else "undo" if notes <= {"undo", "putback"} else "editor"
            with self.change_lock:
                if not self.may_change():             # turned off just now
                    return
                new, bid, entry = self._write_changes(channel, changes, kind)
            n = len(actionmaps.parse(new).active)
            self.pending.written(channel, changes, n, bid, (entry or {}).get("id") if kind == "editor" else None)
            self.pending.edit_error = None
            self.log(f"{channel}: {self._lines(channel, changes)} binding change(s) written")
            self._last_sync = 0
        except (editor.EditError, writer.Refused, OSError, ET.ParseError) as e:
            self.log(f"{channel}: changes not written ({str(e)[:100]})")
            log.warning("bindings not written %s: %s", channel, e)
            self.pending.edit_error = str(e)[:200]

    def editor_status(self, channel: str | None = None) -> dict:
        channel = (channel or self.view_channel).upper()
        after = self.pending.after.get(channel) or {}
        return {
            "channel": channel,
            "live_unlocked": self.live_unlocked(),
            "game_running": self.game_running(channel),
            "draft": [c.as_dict() for c in self.pending.draft.get(channel) or []],
            "waiting": [c.as_dict() for c in self.pending.waiting(channel)],
            "reset": after.get("reset") if self.may_change() else None,
            "error": self.pending.edit_error,
            "catalogue": self.catalogue.info(channel),
            "catalogue_error": self.catalogue.error,
            "modes": self.catalogue.modes(channel),
        }

    # ---------------------------------------------------------------- 7Bind

    def import_7bind(self) -> int:
        """Once: copy 7Bind's backups on this PC into Link's store. Nothing in 7Bind's folder is
        changed or deleted. Backups 7Bind already uploaded keep their cloud mark."""
        flag = sub("game") / "imported-7bind.json"
        if flag.exists():
            return 0
        import os
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) / "7Bind" / "backups" if base else Path.home() / ".7bind" / "backups"
        n = 0
        if root.is_dir():
            try:
                index = {m.get("id"): m for m in json.loads((root / "index.json").read_text(encoding="utf-8"))}
            except (OSError, ValueError, TypeError):
                index = {}
            for p in sorted(root.glob("*.json.gz")):
                try:
                    blob = p.read_bytes()
                    meta, _files = decode(blob)
                    if not meta.get("id") or self.store.get(meta["id"]):
                        continue
                    self.store.add_blob(blob)
                    cloud = (index.get(meta["id"]) or {}).get("cloud")
                    if cloud:
                        self.store.update(meta["id"], cloud=cloud)
                    n += 1
                except Exception:  # noqa: BLE001 - one bad file must not stop the rest
                    continue
        try:
            flag.write_text(json.dumps({"at": time.time(), "imported": n}), encoding="utf-8")
        except OSError:
            pass
        if n:
            self.log(f"{n} backup(s) moved over from 7Bind")
        return n

    # ---------------------------------------------------------------- loop

    def _watch(self) -> None:
        now_running = {f.name.upper() for f in detect.recent_game_folders()}
        due = []
        now = time.time()
        with self.lock:
            for ch in self.running - now_running:
                self.closed_at[ch] = self._due[ch] = now
                self._started_at.pop(ch, None)
                self.log(f"Star Citizen {ch} closed")
            for ch in now_running - self.running:
                self._due.pop(ch, None)
                self._started_at[ch] = now
                self._start_told.discard(ch)
            self.running = now_running
            for ch, t in list(self._due.items()):
                if now - t >= SETTLE:
                    due.append(ch)
                    self._due.pop(ch, None)
        for ch in due:
            self._on_closed(ch)
        self._watch_play(now)

    def _watch_play(self, now: float) -> None:
        """While the game runs (0.34.2): tell once at the start what the watch found, and watch for
        a stick that drops off USB. 0.35.0: read the limiter levers a few times a second."""
        if not self.running:
            self.lost.reset()
            if self.live.slow:
                self.live.watch_slow(False)
            return
        ch = sorted(self.running)[0]
        want_slow = flight.has_limiter_lever(self, ch)
        if want_slow != self.live.slow:
            self.live.watch_slow(want_slow)
        for ch in sorted(self.running):
            if ch in self._start_told or now - self._started_at.get(ch, now) < 20:
                continue
            self._start_told.add(ch)
            for w in self.flight_watch(ch):
                self._tell(f"{w['label']} has no stick in {ch}",
                           f"It was on {w['was_label']}. To fly with it now, bind it in the game under "
                           f"Keybindings › Flight – Movement, or Put back in 7Hills Link › Game after the game closes.")
            so = self.session_order(ch)
            if so and so["swaps"]:
                self._tell("Your sticks came up in another order",
                           "In the game's console (~) paste: " + " , then ".join(c["command"] for c in so["swaps"]))
        gone, back = self.lost.feed(devwatch.present(), now)
        for vp in gone:
            name, _js, labels = self._stick_name(vp)
            log.warning("stick lost during play: %s (%04X:%04X)", name, vp[0], vp[1])
            self.log(f"{name} disconnected")
            if self._tone:
                try:
                    self._tone("lost")
                except Exception:  # noqa: BLE001
                    pass
            self._tell(f"{name} disconnected", (", ".join(labels[:3]) + " are on it. " if labels else "")
                       + "Plug it back in. If it stays dead, the game may need a restart.")
        for vp in back:
            name, _js, _labels = self._stick_name(vp)
            log.info("stick back: %s", name)
            self.log(f"{name} is back")

    def run(self) -> None:
        try:
            self.import_7bind()
        except Exception as e:  # noqa: BLE001
            self.log(f"7Bind import failed: {str(e)[:80]}")
        self.running = {f.name.upper() for f in detect.running_game_folders()}
        for inst in list(self._installs()):
            if inst.channel in self.running:
                continue
            if self.prefs.get("game_backup"):
                try:
                    self.backup(inst.channel)
                except Exception as e:  # noqa: BLE001
                    self.log(f"{inst.channel} backup failed: {str(e)[:80]}")
            self._note_order(inst.channel)
            self._write_waiting(inst.channel)
            self._look_changed(inst.channel)
        last_cat = last_fill = 0.0
        while not self._stop.wait(TICK):
            try:
                self._watch()
                if time.time() - last_fill > 20:
                    last_fill = time.time()
                    self.fill_new()
                if time.time() - self._last_sync >= SYNC_EVERY:
                    self._last_sync = time.time()
                    self._sync()
                if time.time() - last_cat > 600:
                    last_cat = time.time()
                    for inst in list(self._installs()):
                        if inst.channel in ("LIVE", "PTU"):
                            self.catalogue.refresh(inst.channel)
            except Exception as e:  # noqa: BLE001 - the loop must survive anything
                self.log(f"Error: {str(e)[:100]}")

    def start(self) -> None:
        threading.Thread(target=self.run, name="game-settings", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self.live.stop()

    # ---------------------------------------------------------------- status

    def channel_cards(self) -> list[dict]:
        out = []
        by = {i.channel: i for i in self._installs()}
        for ch in detect.CHANNELS:
            inst = by.get(ch)
            if not inst:
                continue
            out.append({"channel": ch, "running": ch in self.running, "latest": self.store.latest(ch),
                        "game": version.game_build(inst.folder), "path": str(inst.folder),
                        "telemetry_ok": self._telemetry_ok(ch)})
        return out

    # ---------------------------------------------------------------- 0.35.0: flight check, Put back, Gremlin

    def _seated_now(self) -> bool:
        if not self._seated:
            return False
        try:
            return bool(self._seated())
        except Exception:  # noqa: BLE001
            return False


    def gremlin_status(self) -> dict | None:
        return self.gremlin.get()


    def flight_check(self, channel: str) -> dict:
        return {"channel": channel.upper(), "rows": flight.rows(self, channel),
                "reading": self.live.active() and not self.live.error, "via": self.live.via}


    def _rebinds_of(self, data: bytes | None) -> dict:
        try:
            return guard.rebinds(actionmaps.parse(data)) if data else {}
        except ET.ParseError:
            return {}


    def backup_diff(self, channel: str, backup_id: str) -> dict:
        """The Put back page: the lines that differ between a backup and the channel now."""
        channel = channel.upper()
        meta = self.store.get(str(backup_id))
        if not meta:
            raise ops.OpError("That backup is not on this PC")
        files = self.store.files(meta["id"])
        if gamefiles.ACTIONMAPS not in files:
            raise ops.OpError("That backup has no bindings")
        # As this version of the game has them: what it has moved since the backup goes where it is now (moved.py), and an
        # old line in the file as it is counts for nothing.
        at = self.places(channel)
        back = at.today(self._rebinds_of(files[gamefiles.ACTIONMAPS]))
        now = at.counting(self._rebinds_of(self._current(channel)))
        rows = putback.diff(now, back, self.label_of(channel), self.lookup(channel) if self.catalogue.has(channel) else None)
        return {"channel": channel, "backup": dict(meta, what=backup.describe(meta)), "rows": rows,
                "known_good": self.pins.good.get(channel) == meta["id"], "game_running": self.game_running(channel)}


    def put_back_lines(self, channel: str, backup_id: str, keys: list[str]) -> dict:
        """Writes the ticked lines back as the backup had them (and what goes with them)."""
        channel = channel.upper()
        d, at = self.backup_diff(channel, backup_id), self.places(channel)
        back = at.today(self._rebinds_of(self.store.files(d["backup"]["id"]).get(gamefiles.ACTIONMAPS)))
        changes = putback.changes(d["rows"], [str(k) for k in keys], back)
        now = self._rebinds_of(self._current(channel))
        changes += [editor.Change(k[0], k[1], f"{k[2]}1_ ", remove=True, label=c.label, note="putback", acks=[guard.ALL])
                    for c in changes for k in at.left(now, (c.actionmap, c.action, c.prefix))]
        if not changes:
            return {"written": False, "waiting": False, "nothing": True}
        return self.apply_now(channel, changes, "putback")


    def set_known_good(self, channel: str, backup_id: str | None) -> dict:
        channel = channel.upper()
        if backup_id and not self.store.get(str(backup_id)):
            raise ops.OpError("That backup is not on this PC")
        self.pins.set_good(channel, backup_id)
        self._watch_cache.pop(channel, None)
        self._known_cache.pop(channel, None)
        self.log(f"{channel}: Known good {'set' if backup_id else 'taken away'}")
        return {"known_good": self.known_good(channel)}


    def known_good(self, channel: str) -> dict | None:
        """The pinned backup and how many bindings differ from it now."""
        channel = channel.upper()
        bid = self.pins.good.get(channel)
        meta = self.store.get(bid) if bid else None
        if not meta or not self.may_change():
            return None
        inst = self.install(channel)
        try:
            mt = (inst.folder / gamefiles.ACTIONMAPS).stat().st_mtime if inst else None
        except OSError:
            mt = None
        sig = (bid, mt, self.places(channel))
        cached = self._known_cache.get(channel)
        if cached and cached[0] == sig:
            return cached[1]
        try:
            n = len(self.backup_diff(channel, bid)["rows"])
        except Exception:  # noqa: BLE001
            n = None
        val = {"backup": bid, "at": meta.get("created_at"), "game_version": meta.get("game_version"),
               "what": backup.describe(meta), "n": n}
        self._known_cache[channel] = (sig, val)
        return val


    def patch_day(self, channel: str) -> dict | None:
        """After a new game build: what the patch took away, compared with the last session on the old
        build. Once per build, until looked at or dismissed. Only actions the new build still has."""
        channel = channel.upper()
        inst = self.install(channel)
        if not inst or not self.may_change():
            return None
        build = version.game_build(inst.folder).get("build")
        if not build or self.pins.patch_seen.get(channel) == build:
            return None
        items = self.store.list(channel)
        prev = next((b for b in items if b.get("game_build") and b.get("game_build") != build), None)
        if not prev or not any(b.get("game_build") == build for b in items):
            return None
        try:
            d = self.backup_diff(channel, prev["id"])
        except Exception:  # noqa: BLE001
            return None
        cat_ok = self.places(channel).sure
        rows = [r for r in d["rows"] if r["status"] == "back" and (not cat_ok or r.get("exists") is not False)]
        if not rows:
            return None
        return {"backup": prev["id"], "from_version": prev.get("game_version"), "to_version": version.short(build),
                "build": build, "n": len(rows), "catalogue_current": cat_ok}


    # Bindings that changed, and not from Link (0.61.0, changed.py).

    def changed(self, channel: str) -> dict | None:
        """The bindings that are not as the player last knew them: {"n", "rows"}, or None. Told while the game is
        closed, once per change: until they are put back or kept. A patch or a reset has its own card first."""
        channel = str(channel).upper()
        if not self.may_change() or channel in self.running or channel in self._due:
            return None
        prof = self.profile(channel)
        if prof is None:
            return None
        known = self.known_bindings.get(channel)
        if known is None:
            self.known_bindings.set(channel, guard.rebinds(prof))
            return None
        if (self.pending.after.get(channel) or {}).get("reset") or self.pending.waiting(channel) or self.patch_day(channel):
            return None
        at, cat = self.places(channel), self.catalogue.has(channel)
        sig = (prof, self.known_bindings.turn, at, cat)
        cached = self._changed_cache.get(channel)
        if cached and all(a is b or (isinstance(a, int) and a == b) for a, b in zip(cached[0], sig)):
            return cached[1]
        rows = putback.diff(at.counting(guard.rebinds(prof)), at.today(known), self.label_of(channel), self.lookup(channel) if cat else None)
        rows = [r for r in rows if not (at.sure and r.get("exists") is False)]      # the game has no such action any more
        rows.sort(key=lambda r: (not r["flight"], r["label"].lower()))
        val = {"n": len(rows), "rows": rows} if rows else None
        self._changed_cache[channel] = (sig, val)
        return val

    def keep_changed(self, channel: str, keys: list[str] | None = None) -> None:
        """They are fine as they are now: all of them, or these. Not told again, nor by the watch."""
        channel = channel.upper()
        prof, known = self.profile(channel), self.known_bindings.get(channel)
        if prof is None or known is None:
            return
        at = self.places(channel)
        now, back = at.counting(guard.rebinds(prof)), at.today(known)
        for k in {tuple(x.split("|")) for x in keys} if keys is not None else set(now) | set(back):
            if k in now:
                back[k] = now[k]
            else:
                back.pop(k, None)
        self.known_bindings.set(channel, back)
        for w in self.flight_watch(channel):
            if keys is None or w["key"] in keys:
                self.dismiss_watch(channel, w["key"])

    def put_back_changed(self, channel: str, keys: list[str]) -> dict:
        """The ticked ones as they were, and what goes with them. The others are kept."""
        channel = channel.upper()
        self._must_change()
        told = self.changed(channel)
        if not told:
            raise ops.OpError("The bindings have changed again. Look at the list once more.")
        at = self.places(channel)
        back, now = at.today(self.known_bindings.get(channel) or {}), self._rebinds_of(self._current(channel))
        changes = putback.changes(told["rows"], [str(k) for k in keys], back)
        if not changes:
            raise ops.OpError("Tick the bindings to put back first")
        ours = {f"{c.actionmap}|{c.action}|{c.prefix}" for c in changes}
        changes += [editor.Change(k[0], k[1], f"{k[2]}1_ ", remove=True, label=c.label, note="putback", acks=[guard.ALL])
                    for c in list(changes) for k in at.left(now, (c.actionmap, c.action, c.prefix))]
        r = self.apply_now(channel, changes, "putback")
        self.keep_changed(channel, [x["key"] for x in told["rows"] if x["key"] not in ours])
        return r

    def dismiss_patch_day(self, channel: str) -> None:
        channel = channel.upper()
        pd = self.patch_day(channel)
        if pd:                                    # what it told of is answered; the rest changed() still tells
            self.keep_changed(channel, [r["key"] for r in self.backup_diff(channel, pd["backup"])["rows"] if r["status"] == "back"])
        inst = self.install(channel)
        build = version.game_build(inst.folder).get("build") if inst else None
        if build:
            self.pins.seen_patch(channel, build)


    def lock_all(self, channel: str) -> int:
        """Locks every stick that is not locked to the number it has now."""
        n = 0
        for st in self.sticks(channel)["sticks"]:
            if st.get("ghost") or st.get("lock") or not st.get("guid"):
                continue
            self.choices.set_lock(st["key"], st["js"])
            n += 1
        return n

    def status(self) -> dict:
        with self.lock:
            backups = self.store.list()
            prof = self.profile(self.view_channel)
            return {
                "prefs": {"backup": self.prefs.get("game_backup"), "cloud": self.prefs.get("game_cloud"),
                          "change": self.may_change()},
                "channels": self.channel_cards(),
                "view_channel": self.view_channel,
                "busy": self.busy,
                "cloud": {"state": self.cloud_state, "error": self.cloud_error,
                          "pending": len(self.store.pending_upload())},
                "backups": [dict(m, what=backup.describe(m)) for m in backups[:100]],
                "backup_count": len(backups),
                "events": self.events[:8],
                "groups": gamefiles.GROUPS, "copy_groups": gamefiles.COPY_GROUPS,
                "conflicts": actionmaps.conflicts(prof, self.kinds(self.view_channel)) if prof else [],
                "joysticks": self.sticks(self.view_channel),
                "editor": self.editor_status(self.view_channel),
                # 0.34.2: the safety layer.
                "watch": self.flight_watch(self.view_channel),
                "last_write": self.last_write(self.view_channel),
                "keep": self.keep_card(self.view_channel),
                "link_buttons": self.link_buttons(self.view_channel),
                # 0.35.0
                "known_good": self.known_good(self.view_channel),
                "patch_day": self.patch_day(self.view_channel),
                "changed": self.changed(self.view_channel),        # 0.61.0
                "reader": {"via": self.live.via, "dinput_error": self.live.dinput_error},
            }


def _ranges(nums: list[int]) -> list[str]:
    """[40, 42, 53, 54, 55] -> ["B40", "B42", "B53–B55"]"""
    out: list[str] = []
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(f"B{nums[i]}" if j - i < 2 else f"B{nums[i]}–B{nums[j]}")
        if 0 < j - i < 2:
            out.extend(f"B{n}" for n in nums[i + 1:j + 1])
        i = j + 1
    return out


class WriteLog:
    """Every write of bindings Link made (0.34.2): one JSON object per line in game/writes.jsonl,
    oldest first, the last 200 kept. Read for Last change, Undo and Keep or undo."""

    KEEP = 200

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.lock = threading.Lock()

    def _read(self) -> list[dict]:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def append(self, entry: dict) -> None:
        with self.lock:
            items = self._read() + [entry]
            items = items[-self.KEEP:]
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(x) + "\n" for x in items), encoding="utf-8")
            tmp.replace(self.path)

    def list(self, channel: str | None = None) -> list[dict]:
        with self.lock:
            items = self._read()
        return [x for x in reversed(items) if channel is None or x.get("channel") == channel]

    def get(self, write_id: str) -> dict | None:
        return next((x for x in self.list() if x.get("id") == write_id), None)
