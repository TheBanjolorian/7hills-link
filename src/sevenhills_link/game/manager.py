"""The Game tab's engine: settings backups (moved here from 7Bind), copy and restore, the
joystick view and the binding editor. Runs in its own thread inside 7Hills Link.

When a channel's game closes (and its files have settled):
  1. the settings are backed up (when "Back up when the game closes" is on),
  2. the first session after an editor write is checked: if the game threw the bindings away,
     the player is told and offered Restore of the backup taken before the write,
  3. editor changes that waited for the game to close are written (with a backup first).
Backups are uploaded to 7Net with the PC key (POST /api/bind/backups), once a minute.
"""

from __future__ import annotations

import json
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .. import detect
from . import actionmaps, backup, editor, export, gamefiles, joysticks, ops, version, writer
from .catalogue import Catalogue
from .paths import sub
from .store import Store, decode

TICK = 2.0
SETTLE = 4.0
SYNC_EVERY = 60.0
PLAN_TTL = 1800
PRESS_SHOWN_S = 4.0


def _same(a, b) -> bool:
    try:
        return str(Path(a)).lower() == str(Path(b)).lower()
    except Exception:  # noqa: BLE001
        return False


class GameSettings:
    def __init__(self, *, token, installs, prefs, on_refused, owner, telemetry_ok, base: str, user_agent: str,
                 api_module) -> None:
        self._token = token            # () -> device key or None
        self._installs = installs      # () -> list[detect.Install]
        self.prefs = prefs             # Link's Prefs: game_backup, game_cloud
        self._on_refused = on_refused
        self._owner = owner            # () -> handle for the bindings sheet
        self._telemetry_ok = telemetry_ok   # (channel) -> bool | None
        self.api = api_module
        self.lock = threading.RLock()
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
                r = self.api.upload_backup(token, meta, self.store.blob(meta["id"]))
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
        s, t = self.install(source), self.install(target)
        if not s or not t:
            raise ops.OpError("Channel not installed")
        files = gamefiles.read_channel(s.folder)
        if not files:
            raise ops.OpError(f"{s.channel} has no settings to copy yet. Start the game once.")
        plan = ops.make_plan("copy", f"{s.channel} (now)", s.channel, files, t, list(self._installs()), groups)
        return self._keep(plan)

    def plan_restore(self, backup_id: str, target: str, groups: list[str]) -> dict:
        t = self.install(target)
        meta = self.store.get(backup_id)
        if not t or not meta:
            raise ops.OpError("Backup or channel not found")
        files = self.store.files(backup_id)
        label = meta.get("name") or {"version_snapshot": "Version snapshot", "before_restore": "Before restore"}.get(meta.get("kind"), "Automatic")
        plan = ops.make_plan("restore", f"{label} · {meta.get('channel')} · {meta.get('created_at', '')[:16].replace('T', ' ')}",
                             meta.get("channel", ""), files, t, list(self._installs()), groups, backup_id)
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
        confirmation = writer.confirm(typed or "", plan.target_channel) if plan.mode == "restore" else None
        self.busy = True
        try:
            r = ops.execute(plan, self.store, confirmation)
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
        out = export.write_exports(files, meta or {}, self._owner())
        export.open_path(out["html"])
        return out

    # ---------------------------------------------------------------- joysticks

    def watch_sticks(self, on: bool) -> None:
        self.live.watch(on)

    def sticks(self, channel: str) -> dict:
        channel = channel.upper()
        prof = self.profile(channel)
        game = joysticks.game_sticks(prof)
        live = self.live.sticks if self.live.want else []
        m = joysticks.match(live, game)
        plugged = set(m.values())
        last = self.live.last if self.live.want else None
        pressed_js = None
        if last and time.time() - last["at"] < PRESS_SHOWN_S:
            pressed_js = m.get(last["sdl"])
        known = (self.known_order.get(channel) or {})
        moved = {x["key"]: x["was"] for x in known.get("moved") or []}
        out = []
        for s in game:
            key = joysticks.stick_key(s)
            out.append({**s, "key": key, "nick": self.choices.nicks.get(key, ""), "lock": self.choices.locks.get(key),
                        "plugged": (s["js"] in plugged) if self.live.want and not self.live.error else None,
                        "pressed": last["input"] if pressed_js == s["js"] else None,
                        "was": moved.get(key)})
        current = {s["key"]: s["js"] for s in out}
        locks = {k: v for k, v in self.choices.locks.items() if k in current}
        return {"channel": channel, "sticks": out, "swaps": joysticks.swap_commands(current, locks),
                "moved": [x for x in out if x["was"]], "live_error": self.live.error,
                "unmatched": [st for st in live if st["sdl"] not in m]}

    def pressed_input(self, channel: str) -> dict | None:
        """The last stick input, as the game names it (js4_button14), for the editor."""
        last = self.live.last
        if not last or time.time() - last["at"] > 30:
            return None
        game = joysticks.game_sticks(self.profile(channel))
        js = joysticks.match(self.live.sticks, game).get(last["sdl"])
        if js is None:
            return {"unknown": True, "at": last["at"]}
        g = next((s for s in game if s["js"] == js), {})
        return {"input": f"js{js}_{last['input']}", "js": js, "kind": last["kind"], "device": g.get("name"),
                "nick": self.choices.nicks.get(joysticks.stick_key(g), ""), "at": last["at"]}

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

    def uses(self, channel: str, inp: str) -> list[dict]:
        """What this input does now in the channel: the player's bindings plus the game's defaults
        the player has not changed."""
        channel = channel.upper()
        prof = self.profile(channel)
        inp_l = (inp or "").lower()
        out = []
        mine = set()
        if prof:
            for b in prof.active:
                if b.input.lower() == inp_l:
                    mine.add((b.actionmap, b.action))
                    out.append({"actionmap": b.actionmap, "action": b.action, "label": actionmaps.action_label(b.action),
                                "press": b.activation or b.press, "source": "mine"})
        prefix = inp_l[:2]
        key = inp_l.split("_", 1)[1] if "_" in inp_l else ""
        changed = {(b.actionmap, b.action) for b in prof.bindings if (b.input or "").lower()[:2] == prefix} if prof else set()
        for a in self.catalogue.default_users(channel, prefix, key):
            if (a["map"], a["name"]) in changed or (a["map"], a["name"]) in mine:
                continue
            if prefix == "js" and not inp_l.startswith("js1_"):
                continue    # the game's joystick defaults are for js1
            out.append({"actionmap": a["map"], "action": a["name"], "label": a.get("label") or a["name"],
                        "press": a.get("mode") or "", "source": "default"})
        return out

    def add_change(self, channel: str, actionmap: str, action: str, inp: str, mode: str | None = None,
                   multitap: int | None = None, replace: bool = False) -> dict:
        channel = channel.upper()
        c = editor.Change(actionmap, action, inp, mode or None, int(multitap) if multitap else None,
                          label=actionmaps.action_label(action))
        editor.validate(c, self._modes(channel))
        if replace:
            for u in self.uses(channel, inp):
                if (u["actionmap"], u["action"]) == (actionmap, action):
                    continue
                unbound = f"{inp.split('_', 1)[0]}_ "
                off = editor.Change(u["actionmap"], u["action"], unbound, label=u["label"], note="removed")
                self.pending.add(channel, off)
        self.pending.add(channel, c)
        return self.editor_status(channel)

    def unbind(self, channel: str, actionmap: str, action: str, prefix_instance: str) -> dict:
        channel = channel.upper()
        c = editor.Change(actionmap, action, f"{prefix_instance}_ ", label=actionmaps.action_label(action), note="removed")
        editor.validate(c, None)
        self.pending.add(channel, c)
        return self.editor_status(channel)

    def undo(self, channel: str, change_id: str | None = None) -> dict:
        self.pending.undo(channel.upper(), change_id)
        return self.editor_status(channel)

    def drop_waiting(self, channel: str) -> dict:
        self.pending.drop_waiting(channel.upper())
        return self.editor_status(channel)

    def save(self, channel: str) -> dict:
        channel = channel.upper()
        inst = self.install(channel)
        if not inst:
            raise ops.OpError("Channel not installed")
        if writer.is_live(inst.folder) and not self.live_unlocked():
            raise writer.Refused("LIVE is locked. Unlock it from the warning first.")
        # Prove the changes apply cleanly to the file as it is now, before keeping them.
        data = (inst.folder / gamefiles.ACTIONMAPS).read_bytes()
        changes = list(self.pending.draft.get(channel) or [])
        editor.apply(data, self.pending.waiting(channel) + changes)
        self.pending.save(channel)
        if self.game_running(channel):
            self.log(f"{channel}: {len(changes)} change(s) saved, written when the game closes")
            return {"written": False, "waiting": True, **self.editor_status(channel)}
        self._write_waiting(channel)
        return {"written": True, "waiting": False, **self.editor_status(channel)}

    def _write_waiting(self, channel: str) -> None:
        changes = self.pending.waiting(channel)
        inst = self.install(channel)
        if not changes or not inst or self.game_running(channel):
            return
        try:
            data = (inst.folder / gamefiles.ACTIONMAPS).read_bytes()
            new = editor.apply(data, changes)
            before = backup.backup_channel(self.store, inst.channel, inst.folder, kind="before_restore", force=True)
            ops._safety_copy(inst.folder, inst.channel)
            # The player's Save (with LIVE unlocked) is the consent; the write may come later.
            permit = writer.unlock_live(True) if writer.is_live(inst.folder) else None
            writer.write_files(inst.folder, {gamefiles.ACTIONMAPS: new}, permit=permit)
            n = len(actionmaps.parse(new).active)
            self.pending.written(channel, changes, n, (before.get("backup") or {}).get("id"))
            self.pending.edit_error = None
            self.log(f"{channel}: {len(changes)} binding change(s) written")
            self._last_sync = 0
        except (editor.EditError, writer.Refused, OSError, ET.ParseError) as e:
            self.log(f"{channel}: changes not written ({str(e)[:100]})")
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
            "reset": after.get("reset"),
            "error": self.pending.edit_error,
            "catalogue": self.catalogue.info(channel),
            "catalogue_error": self.catalogue.error,
            "modes": self.catalogue.modes(channel),
        }

    def search(self, channel: str, query: str) -> list[dict]:
        channel = channel.upper()
        prof = self.profile(channel)
        mine: dict[tuple, list] = {}
        if prof:
            for b in prof.bindings:
                mine.setdefault((b.actionmap, b.action), []).append(b.input)
        out = []
        for a in self.catalogue.search(channel, query):
            out.append({"actionmap": a["map"], "action": a["name"], "label": a.get("label") or a["name"],
                        "where": " › ".join(x for x in (a.get("category"), a.get("map_label")) if x),
                        "mode": a.get("mode") or "", "defaults": a.get("defaults") or {},
                        "mine": mine.get((a["map"], a["name"]), []), "axis": bool(a.get("axis"))})
        return out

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
        now_running = {f.name.upper() for f in detect.running_game_folders()}
        due = []
        with self.lock:
            for ch in self.running - now_running:
                self.closed_at[ch] = self._due[ch] = time.time()
                self.log(f"Star Citizen {ch} closed")
            for ch in now_running - self.running:
                self._due.pop(ch, None)
            self.running = now_running
            for ch, t in list(self._due.items()):
                if time.time() - t >= SETTLE:
                    due.append(ch)
                    self._due.pop(ch, None)
        for ch in due:
            self._on_closed(ch)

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
        last_cat = 0.0
        while not self._stop.wait(TICK):
            try:
                self._watch()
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
        self.live.watch(False)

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

    def status(self) -> dict:
        with self.lock:
            backups = self.store.list()
            prof = self.profile(self.view_channel)
            return {
                "prefs": {"backup": self.prefs.get("game_backup"), "cloud": self.prefs.get("game_cloud")},
                "channels": self.channel_cards(),
                "view_channel": self.view_channel,
                "busy": self.busy,
                "cloud": {"state": self.cloud_state, "error": self.cloud_error,
                          "pending": len(self.store.pending_upload())},
                "backups": [dict(m, what=backup.describe(m)) for m in backups[:100]],
                "backup_count": len(backups),
                "events": self.events[:8],
                "groups": gamefiles.GROUPS,
                "conflicts": actionmaps.conflicts(prof) if prof else [],
                "joysticks": self.sticks(self.view_channel),
                "editor": self.editor_status(self.view_channel),
            }
