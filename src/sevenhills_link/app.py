"""The window (pywebview + a local HTML page in 7Net's look)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import re
import webbrowser

from . import __version__, api, cockpit, detect, edgekit, edgewin
from . import install as installer
from . import instance, passphrase, updater
from .bindwin import BindApi, BindingsWindow
from .core import Core
from .edgewin import EdgeWindow
from .paths import data_dir, resource
from .prefs import DEFAULTS, apply_startup
from .talkpane import TalkPane

SITE = "https://www.7hills.space"

# The org's channels, as on the 7Net public site (lib/cms.ts). Only these open from the window.
LINKS = {
    "site": SITE,
    "blueprints": SITE + "/blueprints",
    "game_settings": SITE + "/profile?tab=game",   # the member's settings backups
    "discord": "https://discord.gg/7hills",
    "youtube": "https://www.youtube.com/@7hillsindustries",
    "spotify": "https://open.spotify.com/artist/2Y8asDjzVsVYEUFS1xnyk9",
    "apple": "https://music.apple.com/us/artist/7hills-industries/1843073599",
    "rsi": "https://robertsspaceindustries.com/en/orgs/7HILLS",
    "deck_plugin": "https://github.com/TheBanjolorian/7hills-deck/releases/latest",
    # Settings › Your data and the (i) boxes on Home: what Link sends, the code of this very version.
    "data": SITE + "/wiki/what-link-sends",
    "code": "https://github.com/TheBanjolorian/7hills-link/tree/v" + __version__,
    "releases": "https://github.com/TheBanjolorian/7hills-link/releases/tag/v" + __version__,
}


class JsApi:
    """Methods the page calls through window.pywebview.api."""

    def __init__(self, core: Core, autostart: bool):
        self._core = core
        self._autostart = autostart
        self._window = None   # set once the window exists; needed for the file dialog
        self._path_error: str | None = None
        self._crashes: list[dict] = []   # as the page last got them
        self._install_error: str | None = None
        self._quit = None      # set by run_window
        self._cockpit: cockpit.Cockpit | None = None   # set by run_window
        self._bindings: BindingsWindow | None = None   # set by run_window
        self._bind_api: BindApi | None = None          # Assist › Bindings, made with the first call from it

    def status(self):
        s = self._core.status()
        s["autostarted"] = self._autostart
        s["edge"] = self._cockpit.status() if self._cockpit else None
        s["path_error"] = self._path_error
        s["install"] = {
            "offer": installer.needs_install(self._core.prefs.get("install_declined")),
            "installed": installer.is_installed_copy(),
            "packaged": installer.is_packaged(),
            "target": str(installer.install_dir()),
            "error": self._install_error,
        }
        return s

    def enable_telemetry(self):
        r = self._core.enable_telemetry()
        return {"result": r, "status": self.status()}

    # The game's telemetry passphrase (passphrase.py). The value never comes back to the page.
    def set_passphrase(self, text):
        err = self._core.set_passphrase(text)
        return {"error": err, "status": self.status()}

    def paste_passphrase(self):
        """Windows: take it straight from the clipboard, where the game puts it."""
        text = passphrase.read_clipboard()
        if text is None:
            return {"error": "clipboard", "status": self.status()}
        return self.set_passphrase(text)

    # Bindings (bindings.py, 0.39.0). The button of a binding is learned with voice_learn('game:<id>').
    def set_bindings(self, on):
        r = self._core.set_bindings(bool(on))
        return {"result": r, "status": self.status()}

    def bindings_save(self, bid, name, steps, pause_s=None):
        got, err = self._core.bindings.save(str(bid) if bid else None, name, list(steps or []), pause_s)
        return {"id": got, "error": err, "status": self.status()}

    def bindings_remove(self, bid):
        self._core.voice.unbind("game:" + str(bid))
        self._core.bindings.remove(str(bid))
        return self.status()

    def new_passphrase(self):
        r = self._core.new_passphrase()
        return {"result": r, "status": self.status()}

    def set_local_only(self):
        r = self._core.set_local_only()
        return {"result": r, "status": self.status()}

    def move_port(self):
        r = self._core.move_port()
        return {"result": r, "status": self.status()}

    def clear_passphrase(self):
        self._core.clear_passphrase()
        return self.status()

    def rescan(self):
        self._core.scan()
        self._core.ensure_stream()
        return self.status()

    # The game's shader cache (game/shaders.py). Read and cleared here, in the bridge's own thread.

    def shader_look(self):
        from .game import shaders
        return shaders.look([i.folder for i in self._core.installs])

    def shader_clear(self):
        from .game import shaders
        folders = [i.folder for i in self._core.installs]
        try:
            done = shaders.clear(folders)
        except shaders.Running:
            return {"error": "Close Star Citizen first. Its shaders are in use."}
        return {**done, "look": shaders.look(folders)}

    # Why the game crashed (game/crashes.py). Only reading; nothing of it is sent anywhere.

    def crashes_look(self):
        from .game import crashes
        running = {f.name.upper() for f in detect.running_game_folders()}
        out = crashes.look({i.channel: i.folder for i in self._core.installs}, running)
        self._crashes = out["crashes"]
        out["news"] = crashes.news(self._crashes, crashes.load_seen(data_dir() / "crash_seen.json"))
        return out

    def crash_seen(self):
        from .game import crashes
        if self._crashes:
            crashes.save_seen(data_dir() / "crash_seen.json", self._crashes[0]["at"])
        return {"ok": True}

    def crash_log(self, index):
        """The log of a crash in the list, in Notepad (Windows)."""
        try:
            subprocess.Popen(["notepad.exe", self._crashes[int(index)]["log"]])
        except (OSError, IndexError, ValueError, TypeError):
            return {"error": "Could not open the log."}
        return {"ok": True}

    def set_channel(self, channel):
        self._core.set_channel(str(channel))
        return self.status()

    # Stream Deck (deckfeed.py)
    def set_deck(self, on):
        self._core.set_deck(bool(on))
        return self.status()

    def set_ship_actions(self, on):
        r = self._core.set_ship_actions(bool(on))
        return {"result": r, "status": self.status()}

    def set_assist(self, on):
        r = self._core.set_assist(bool(on))
        return {"result": r, "status": self.status()}

    def set_crew_control(self, on):
        """Home → Ship control: "Let crew control my ship" (0.45.0), saved on 7Net."""
        self._core.set_crew_control(bool(on))
        return self.status()

    def widget_code(self):
        """The iCUE widget's key, to paste in the widget when it cannot read the file itself (widgetfeed.py)."""
        return self._core.deck.widget.key

    def deck_new_key(self):
        self._core.deck.new_key()
        return self.status()

    def start_link(self):
        return self._core.start_link()

    def open_link_page(self):
        link = self._core.link
        webbrowser.open(link["url"] if link else SITE + "/link")

    def unlink(self):
        self._core.unlink()
        return self.status()

    def set_share(self, patch):
        return self._core.set_share(dict(patch or {}))

    def update_now(self):
        self._core.updates.install()
        return self.status()

    def update_after_game(self):
        """0.34.2: install when Star Citizen has closed."""
        self._core.updates.after_game = True
        return self.status()

    def check_updates(self):
        self._core.updates.check_now()
        return self.status()

    def set_auto_update(self, on):
        self._core.updates.set_auto(bool(on))
        return self.status()

    def browse_game(self, channel):
        """Windows file dialog for StarCitizen.exe; the pick is used for that channel."""
        import webview
        start = ""
        inst = next((i for i in self._core.installs if i.channel == str(channel).upper()), None)
        if inst:
            start = str(inst.exe.parent)
        picked = self._window.create_file_dialog(webview.OPEN_DIALOG, directory=start, allow_multiple=False,
                                                 file_types=("Programs (*.exe)",))
        if picked:
            path = picked[0] if isinstance(picked, (list, tuple)) else picked
            self._path_error = self._core.set_game_path(str(channel), str(path))
        return self.status()

    def reset_game_path(self, channel):
        self._path_error = self._core.set_game_path(str(channel), None)
        return self.status()

    def set_read_profile(self, on):
        """Settings → Game: read the passphrase and the telemetry switches from the game's profile."""
        self._core.prefs.set("read_profile", bool(on))
        self._core._profile_cache = None
        if self._core.stream:
            self._core.stream.retry_now()
        return self.status()

    def set_pref(self, key, value):
        if str(key) == "blueprints":
            return self.set_blueprints(value)
        if str(key) == "blackbox":
            self._core.set_blackbox(bool(value))
            return self.status()
        if str(key) == "gamelog":
            self._core.set_logevents(bool(value))
            return self.status()
        if str(key) == "deck_feed":
            return self.set_deck(value)
        if str(key) == "ship_actions":
            return self.set_ship_actions(value)["status"]
        if str(key) == "assist":
            return self.set_assist(value)["status"]
        if str(key) == "assist_dropout":
            self._core.set_dropout(bool(value))
            return self.status()
        if str(key) in DEFAULTS:
            self._core.prefs.set(str(key), bool(value))
            if str(key) == "chat_tone":
                self._core.chats.set_notify(bool(value))
            if str(key) == "ai_sound":
                self._core.ai.set_sound(bool(value))
            if str(key) == "exact_position":
                self._core.tracker.share_position = bool(value) and self._core.may("exact_position")
            if str(key) == "edge_hide_capture" and self._cockpit:
                self._cockpit.window.apply_capture()
        return self.status()

    # ---------------------------------------------------------------- the game's settings (game/manager.py): Assist
    # What the bindings page asks for goes through bind() instead.
    # Each answers {"ok": ..., "error": text} or the result; errors from the engine become text
    # for the page, never an exception in the bridge.

    def _game(self, fn, *a, **kw):
        from .game import editor, ops, writer
        try:
            return {"ok": fn(*a, **kw)}
        except (ops.OpError, writer.Refused, editor.EditError, KeyError, ValueError, OSError) as e:
            return {"error": str(e)[:300]}
        except Exception as e:  # noqa: BLE001 - a 7Net or network error
            return {"error": getattr(e, "message", None) or str(e)[:300]}

    def game_view(self, channel, watch=None):
        g = self._core.game
        g.view_channel = str(channel or "LIVE").upper()
        if watch is not None:
            g.watch_sticks(bool(watch))
        return self.status()

    def game_watch(self, on):
        self._core.game.watch_sticks(bool(on))
        return {"ok": True}

    def game_pref(self, key, on):
        if str(key) == "game_change":
            self._core.game.set_may_change(bool(on))
        elif str(key) in ("game_backup", "game_cloud", "game_fill"):
            self._core.prefs.set(str(key), bool(on))
            if str(key) == "game_cloud":
                self._core.game._last_sync = 0
        return self.status()

    def game_backup_now(self, name=None):
        return self._game(self._core.game.backup_now, (name or "").strip() or None)

    def game_copy_targets(self, source):
        return self._game(self._core.game.copy_targets, str(source))

    def game_plan_copy(self, source, target, groups):
        return self._game(self._core.game.plan_copy, str(source), str(target), list(groups or []))

    def game_plan_restore(self, backup_id, target, groups):
        return self._game(self._core.game.plan_restore, str(backup_id), str(target), list(groups or []))

    def game_override(self, plan_id, source_instance, target_instance):
        return self._game(self._core.game.set_override, str(plan_id), int(source_instance), target_instance)

    def game_run_plan(self, plan_id, typed=None):
        return self._game(self._core.game.run_plan, str(plan_id), typed)

    def game_cloud_list(self, channel=None):
        return self._game(self._core.game.cloud_list, channel)

    def game_fetch_cloud(self, cloud_id):
        return self._game(self._core.game.fetch_cloud, str(cloud_id))

    def game_dismiss_moved(self, channel):
        self._core.game.dismiss_moved(str(channel))
        return self.status()

    def game_copy_text(self, text):
        """Put a console command on the clipboard (Windows)."""
        return {"ok": passphrase.write_clipboard(str(text)[:200])}

    # 0.34.2: the safety layer (game/guard.py, manager.py).
    def game_undo_write(self, write_id, keys=None):
        return self._game(self._core.game.undo_write, str(write_id), [str(k) for k in keys] if keys else None)

    def game_keep(self, channel):
        self._core.game.keep(str(channel))
        return self.status()

    def game_put_back(self, channel, actionmap, action, prefix, backup_id):
        return self._game(self._core.game.put_back, str(channel), str(actionmap), str(action), str(prefix), str(backup_id))

    def game_dismiss_watch(self, channel, key):
        self._core.game.dismiss_watch(str(channel), str(key))
        return self.status()

    # 0.35.0: the flight check, Put back from any backup, Known good, patch day, lock all.
    def game_flight_check(self, channel):
        return self._game(self._core.game.flight_check, str(channel))

    def game_backup_diff(self, channel, backup_id):
        return self._game(self._core.game.backup_diff, str(channel), str(backup_id))

    def game_put_back_lines(self, channel, backup_id, keys):
        return self._game(self._core.game.put_back_lines, str(channel), str(backup_id), [str(k) for k in (keys or [])])

    def game_set_known_good(self, channel, backup_id=None):
        return self._game(self._core.game.set_known_good, str(channel), str(backup_id) if backup_id else None)

    # 0.61.0: bindings that changed, and not from Link.
    def game_keep_changed(self, channel):
        self._core.game.keep_changed(str(channel))
        return self.status()

    def game_put_back_changed(self, channel, keys):
        return self._game(self._core.game.put_back_changed, str(channel), [str(k) for k in (keys or [])])

    def game_dismiss_patch_day(self, channel):
        self._core.game.dismiss_patch_day(str(channel))
        return self.status()

    def game_clear_reset(self, channel):
        self._core.game.pending.clear_reset(str(channel).upper())
        return self.status()

    # Voice callouts (voice.py)
    def set_callouts(self, on=None, volume=None, tone_volume=None):
        self._core.callouts.set(on=None if on is None else bool(on), volume=None if volume is None else float(volume),
                                tone_volume=None if tone_volume is None else float(tone_volume))
        if on:
            self._core.callouts.sync(force=True)
        return self.status()

    def set_whole_ship(self, on):
        self._core.callouts.set(whole_ship=bool(on))
        return self.status()

    def set_callout_family(self, family, on):
        self._core.callouts.set(family=str(family), family_on=bool(on))
        return self.status()

    def set_callout_key(self, key, on):
        self._core.callouts.set(key=str(key), key_on=bool(on))
        return self.status()

    def set_callout_pack(self, pack):
        """The voice the callouts speak with (0.44.0); its sounds are fetched from 7Net at once."""
        self._core.callouts.set(pack=str(pack or ""))
        self._core.callouts.sync(force=True)
        return self.status()

    def banner_test(self):
        r = self._core.banner.show("Quantanium 41 %", "Can break at 62 % power · about 148 000 aUEC", "gold", 5)
        return {"shown": bool(r.get("ok")), "error": r.get("error"), "status": self.status()}

    def open_fight(self):
        """Follow the fight in a window of Link's own, never the web browser."""
        if not self._cockpit:
            return {"error": "Not in this window"}
        return {"error": self._cockpit.window.popout("fight").get("error")}

    def kill_test(self, place):
        """SPLASH or DESTROYED with a made-up player, in one of the three places."""
        e = self._cockpit.status() if self._cockpit else {}
        full, floats = e.get("open") and e.get("mode") == "fill", (e.get("open") and e.get("mode") != "fill") or e.get("popouts")
        wrong = None
        if place == "edge" and not full:
            wrong = "Cockpit does not fill a screen now. Press the two frames in its top bar, then Fill this screen."
        elif place == "float" and not floats:
            wrong = "No Cockpit window floats now. Press the two frames in its top bar, then Floating window."
        return {"error": wrong or self._core.kill_test(str(place)), "status": self.status()}

    def callouts_seen(self):
        self._core.callouts.seen()
        return self.status()

    def callouts_sync(self):
        self._core.callouts.sync(force=True)
        return self.status()

    def callout_preview(self, key):
        return {"played": self._core.callouts.preview(str(key))}

    def callouts_test(self):
        return {"played": self._core.callouts.test(), "status": self.status()}

    # Voice nets (voicenet.py)
    def voice_on(self, on):
        self._core.voice.set_on(bool(on))
        return self.status()

    def voice_net_mute(self, net_id, on=None):
        """The speaker button on a channel row (0.39.6): mute that channel for you, or hear it again."""
        self._core.voice.set_silenced(str(net_id), None if on is None else bool(on), "Link")
        return self.status()

    def voice_net(self, net_id, on=None, volume=None, pan=None):
        self._core.voice.set_net(str(net_id), None if on is None else bool(on), None if volume is None else float(volume),
                                 None if pan is None else str(pan))
        return self.status()

    def voice_option(self, key, value):
        self._core.voice.set_option(str(key), value)
        return self.status()

    def voice_active(self, net_id):
        """A row's Active button on the Voice tab: the net the active talk button talks in."""
        self._core.voice.set_active(str(net_id or ""))
        return self.status()

    def voice_say(self, on):
        """The Say name tick: say the active channel's name when it changes."""
        self._core.voice.set_say(bool(on))
        return self.status()

    def voice_active_options(self, on=None, pan=None):
        """The Active channel row: the whole of it on or off, and the ear (left, both, right) for the
        talk in whichever net is active."""
        self._core.voice.set_active_options(None if on is None else bool(on), None if pan is None else str(pan))
        return self.status()

    def voice_pin(self, net_id, pin):
        """The PIN field on a net's row (five digits; 00000 is none). It never leaves this PC."""
        r = self._core.voice.set_pin(str(net_id or ""), pin)
        return {**self.status(), "pin_result": r}

    def voice_rooms(self):
        """The VC channels of Talk with who is in them (0.64.0), asked for while the Voice tab shows."""
        return self._core.vc_rooms()

    def voice_room(self, room):
        """A VC channel was pressed: the Talk tab here opens on it (0.65.0), or Cockpit where there is none."""
        side, room = self._cockpit, str(room or "")[:80]
        if side and side.pane and side.pane.possible():
            side.window.show_vc(room, edgewin.PANE)
        elif side:
            side.window.show_vc(room)
            side.show()
        return self.status()

    def talk_place(self, rect=None):
        """Where the empty part of the Talk tab is, [x, y, width, height] in pixels, or None while it is not seen."""
        pane = self._cockpit.pane if self._cockpit else None
        return pane.place(rect) if pane else None

    def voice_step(self, by):
        """The arrows on the Voice tab: as the Next and Previous keys."""
        self._core.voice.step_active(1 if int(by) > 0 else -1)
        return self.status()

    def voice_mode(self, mode):
        """Voice activation ("open") or push to talk ("ptt") in the VC channel."""
        self._core.voice.toggle_mode(str(mode))
        return self.status()

    def voice_learn(self, key=None):
        self._core.voice.learn(None if key is None else str(key))
        return self.status()

    def voice_clash(self, move):
        self._core.voice.resolve_clash(bool(move))
        return self.status()

    def voice_unbind(self, key):
        self._core.voice.unbind(str(key))
        return self.status()

    # Direct sends, own groups, Do not disturb and blocks (People panel in the Voice tab).
    # Each answers {"error": text or None, "status": ...}.
    def voice_tick(self, profile_id, on):
        self._core.voice.tick(str(profile_id), bool(on))
        return self.status()

    def voice_tick_only(self, ids):
        self._core.voice.tick_only(list(ids or []))
        return self.status()

    def voice_save_group(self, name, group_id=None):
        err = self._core.voice.save_group(str(name or "").strip(), str(group_id) if group_id else None)
        return {"error": err, "status": self.status()}

    def voice_add_binding(self, mode="send", name=""):
        return {"error": self._core.voice.add_binding(str(mode or "send"), str(name or "")), "status": self.status()}

    def voice_remove_binding(self, key):
        return {"error": self._core.voice.remove_binding(str(key)), "status": self.status()}

    def voice_delete_group(self, group_id):
        return {"error": self._core.voice.delete_group(str(group_id)), "status": self.status()}

    def voice_people_seen(self):
        """The Voice tab shows the People list."""
        self._core.voice.people_seen()

    def voice_talk_to(self, profile_id, down):
        """Hold to talk beside a name in People: said again while it is held."""
        return self._core.voice.talk_to(str(profile_id or ""), bool(down))

    def voice_dnd(self, on):
        return {"error": self._core.voice.set_dnd(bool(on)), "status": self.status()}

    def voice_block(self, profile_id, on):
        return {"error": self._core.voice.block(str(profile_id), bool(on)), "status": self.status()}

    # Talking to the 7Net AI (aivoice.py). The talk key is learned like the others:
    # voice_learn('ai:talk') and voice_unbind('ai:talk').
    def ai_open(self, on):
        self._core.ai.set_open(bool(on))
        return self.status()

    def ai_ask(self, text):
        r = self._core.ai.ask_typed(str(text or ""))
        return {**self.status(), "ai_result": r}

    def ai_stop(self):
        self._core.ai.cancel()
        self._core.ai.stop_answer()
        return self.status()

    # Chats and Dispatch asks (chat.py)
    def chat_open(self, key):
        r = self._core.chats.open_chat(str(key))
        return {**self.status(), "chat_result": r}

    def chat_close(self):
        self._core.chats.close_chat()
        return self.status()

    def chat_send(self, text):
        r = self._core.chats.send(str(text or ""))
        return {**self.status(), "chat_result": r}

    def chat_friend(self, friend_id, action):
        """The menu on a friend in the Chat tab: mute, unmute, hide, show, block, unblock."""
        r = self._core.chats.friend_set(str(friend_id or ""), str(action or ""))
        return {**self.status(), "chat_result": r}

    def chat_presence(self, status, dnd=None):
        """The status chooser in the Chats header (0.28.0): auto | dnd (+ length) | hidden | offline."""
        r = self._core.chats.set_presence(str(status or ""), str(dnd) if dnd else None)
        return {**self.status(), "chat_result": r}

    def open_share(self, share_id):
        """A shared spot or waypoint from a chat: opens 7Net's map with it in the browser."""
        sid = str(share_id or "")
        if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", sid):
            webbrowser.open(SITE + "/live?share=" + sid)

    def dispatch_answer(self, sos_id, answer):
        r = self._core.dispatch.answer(str(sos_id), str(answer))
        return {**self.status(), "dispatch_result": r}

    def set_blueprints(self, on):
        self._core.set_blueprints(bool(on))
        return self.status()

    def save_blackbox(self):
        """The "Save black box" button: sends the last 2 minutes now."""
        return {"saved": self._core.blackbox.save(), "status": self.status()}

    def read_old_blueprint_logs(self):
        self._core.blueprints.read_all()
        return self.status()

    def last_sent(self, whole=False):
        """What the newest upload held, for Settings › Your data. `whole`: the text itself too, as it went."""
        sent = api.last_ingest
        if not sent:
            return None
        body = sent["body"]
        frame = body.get("frame") or {}
        parts = [("ship", bool((frame.get("vehicle") or {}).get("state"))), ("body", bool((frame.get("actor") or {}).get("vitals"))),
                 ("place", bool(body.get("location")))]
        out = {"ago": round(max(0.0, time.time() - sent["at"]), 1), "bytes": len(json.dumps(body)), "parts": [k for k, on in parts if on]}
        if whole:
            out["text"] = json.dumps(body, indent=1, ensure_ascii=False)
        return out

    def own_copy(self):
        """The line that shows this program's own fingerprint in PowerShell, or None when it runs from source."""
        return "Get-FileHash '" + sys.executable.replace("'", "''") + "'" if installer.is_packaged() else None

    def open_link(self, key):
        url = LINKS.get(str(key))
        if url:
            webbrowser.open(url)

    def quit(self):
        if self._quit:
            threading.Thread(target=self._quit, daemon=True).start()

    def install_app(self, start_menu=True, desktop=True, remove_old=True):
        err = installer.install(bool(start_menu), bool(desktop), bool(remove_old), self._core.prefs.get("start_with_windows"))
        self._install_error = err
        if err is None:
            self.quit()   # the installed copy is starting; it waits for this one to close
        return self.status()

    def decline_install(self):
        self._core.prefs.set("install_declined", True)
        return self.status()

    def uninstall_app(self):
        installer.uninstall()
        self._core.prefs.set("start_with_windows", False)
        self.quit()

    # Cockpit (cockpit.py), Link's second window: www.7hills.space/edge.
    def show_edge(self, on=True):
        if self._cockpit:
            self._cockpit.show() if on else self._cockpit.hide()
        return self.status()

    # Assist › Bindings (0.50.0) is ui/bindings.html in a frame. A frame has no bridge of its own, so what the page
    # asks for comes through here, with its arguments as text: they are made in another page than this one's.
    def bind(self, name, args="[]"):
        if self._bind_api is None:
            self._bind_api = BindApi(self._core)
        fn = None if str(name).startswith("_") else getattr(self._bind_api, str(name), None)
        if not callable(fn):
            return {"error": "7Hills Link has no " + str(name)[:40]}
        return fn(*json.loads(args or "[]"))

    # The same page in a window of its own (bindwin.py, 0.48.0).
    def open_bindings(self):
        if self._bindings:
            self._bindings.open()
        return {"ok": bool(self._bindings and self._bindings.is_open), "error": self._bindings.error if self._bindings else None}

    def open_dashboard(self):
        webbrowser.open(SITE + "/live")


def run_window(updated_from: str | None = None, autostart: bool = False) -> int:
    import webview  # pywebview

    core = Core()
    # Keep the Windows Run entry in step with the setting and the exe's current path.
    apply_startup(core.prefs.get("start_with_windows"))

    # Served by pywebview's local http server.
    page = str(resource("ui", "index.html"))
    js_api = JsApi(core, autostart)
    # Where the member left it (0.48.0: it and Cockpit stand side by side), else in the middle.
    edgekit.dpi_aware()
    second = EdgeWindow(core)
    core.on_vc = second.tell_vc
    window = webview.create_window("7Hills Link", url=page, js_api=js_api, min_size=(760, 560), background_color="#0D0D0D",
                                   hidden=autostart, **cockpit.link_frame(second.link_place(), edgekit.monitors(), edgekit.scale()))

    # Is the window in the tray right now? An update that installs then starts the new version there too (0.35.2).
    in_tray = {"on": bool(autostart)}

    js_api._window = window

    from .tray import Tray, tray_status

    quitting = threading.Event()

    def tell_page(js: str) -> None:
        # From a thread of its own: a window event handler must not wait for the page.
        def run():
            try:
                window.evaluate_js(js)
            except Exception:
                pass
        threading.Thread(target=run, name="ui-tell", daemon=True).start()

    def ui_hidden(hidden: bool) -> None:
        """The page stops painting and asks for the state less often while nobody can see it."""
        tell_page("window.uiHidden && window.uiHidden(%s)" % ("true" if hidden else "false"))

    def show_window():
        try:
            window.show()
            window.restore()
        except Exception:
            pass
        in_tray["on"] = False
        ui_hidden(False)
        side.link_shown()

    def show_assist(part: str):
        """From the bindings window: what only this one has, Assist › Backup and the flight check."""
        show_window()
        tell_page("openAssist(%s)" % json.dumps(part))

    bindings = BindingsWindow(core, show_assist)
    js_api._bindings = bindings

    def quit_app():
        quitting.set()
        side.quit()
        bindings.close()
        tray.stop()
        core.stop()
        try:
            window.destroy()
        except Exception:
            os._exit(0)

    def toggle_mute():
        core.voice.toggle_mute("tray")

    def mute_callouts():
        core.callouts.set(on=not core.callouts.on)

    def go_online():
        # From the tray (0.32.1): status back to Online, off the tray's own thread.
        threading.Thread(target=lambda: core.chats.set_presence("auto"), name="tray-go-online", daemon=True).start()

    def toggle_voice():
        core.voice.set_on(not core.voice.p["on"])

    tray = Tray(show_window, lambda: webbrowser.open(SITE + "/live"), quit_app, toggle_mute, lambda: core.voice.deaf,
                extra=[("Mute callouts", mute_callouts, lambda: not core.callouts.on),
                       ("Hear the whole ship", lambda: core.callouts.set(whole_ship=not core.callouts.whole_ship),
                        lambda: core.callouts.whole_ship)],
                on_go_online=go_online, on_voice=toggle_voice,
                # Off the tray's own thread: a new window takes a moment.
                cockpit=("Cockpit", lambda: threading.Thread(target=side.toggle, name="tray-cockpit", daemon=True).start(),
                         lambda: second.is_open, lambda: core.linked and core.cockpit_open()))
    link = cockpit.LinkWindow(window, away=lambda: in_tray["on"])
    side = cockpit.Cockpit(core, second, link, notify=tray.notify)
    side.pane = TalkPane(core, second, window)
    js_api._cockpit = side
    core.on_kill_key = lambda: side.window.toggle_pop("fight")
    core.on_linked, core.on_unlinked = side.linked, side.unlinked
    # 0.34.2: Assist's watch tells through the tray (a flight control without its stick,
    # sticks in another order this session, a stick that dropped off USB).
    core.game._notify = tray.notify

    def tray_lamp():
        """Keeps the lamp on the tray's 7 and its status items up to date (0.32.1), every 2 seconds."""
        while not quitting.is_set():
            try:
                lamp, label, not_online = tray_status(core.chats.me_status, core.chats.me_until, bool(core.token),
                                                      bool(core.voice.p["on"]), core.voice.status().get("running", False))
                tray.refresh(lamp, label, not_online, bool(core.voice.p["on"]), bool(core.token),
                             (second.is_open, bool(core.linked) and core.cockpit_open()))
            except Exception:  # noqa: BLE001
                pass
            quitting.wait(2.0)

    if tray.available:
        threading.Thread(target=tray_lamp, name="tray-lamp", daemon=True).start()
    js_api._quit = quit_app
    instance.listen(show_window)   # a second start shows this window instead of running twice

    def to_tray() -> bool:
        return tray.can_hide and core.prefs.get("tray") and not quitting.is_set()

    def on_minimized(*_):
        ui_hidden(True)
        if to_tray():
            window.hide()
            in_tray["on"] = True

    def on_restored(*_):
        in_tray["on"] = False
        ui_hidden(False)

    def on_closing(*_):
        # With "Minimize to tray" on, the close button hides the window; Quit is in the tray menu.
        # Not when Windows shuts down: it closes every window then, and must not be held up.
        if to_tray() and not edgekit.shutting_down():
            window.hide()
            in_tray["on"] = True
            ui_hidden(True)
            return False
        side.pane.quit()         # before this window goes, and not after it
        return True

    window.events.minimized += on_minimized
    for name in ("restored", "shown", "maximized"):
        ev = getattr(window.events, name, None)
        if ev is not None:
            ev += on_restored
    window.events.closing += on_closing

    def on_closed(*_):
        # Closed for good ("Minimize to tray" is off, or Windows shuts down) it takes its other windows with
        # it: one left behind, perhaps a hidden one, would keep Link running with nothing to show.
        side.quit()
        bindings.close()
    window.events.closed += on_closed
    second.keep_link(window)

    def install(new_exe):
        # Hands the swap to a script and exits; the script starts the new version.
        if updater.install(new_exe, hidden=link.away() and tray.can_hide):
            quitting.set()
            side.before_update()
            tray.stop()
            core.stop()
            try:
                window.destroy()
            finally:
                os._exit(0)
    core.updates.install_hook = install

    def tray_title_loop():
        while not quitting.is_set():
            try:
                st = core.status()
                state = "game connected" if st.get("game_connected") else "game not running"
                tray.set_title(f"7Hills Link {st.get('version')} · {state}")
            except Exception:
                pass
            quitting.wait(5)

    def started():
        threading.Thread(target=core.run, name="core", daemon=True).start()
        tray.start()
        if autostart and not tray.can_hide:
            show_window()   # no tray to come back from: show the window after all
        threading.Thread(target=tray_title_loop, name="tray-title", daemon=True).start()
        if updated_from:
            threading.Thread(target=updater.cleanup, name="update-cleanup", daemon=True).start()
        side.start(autostart and tray.can_hide, was_up=side.was_up() if updated_from else False)

    # Not private: Cockpit stays signed in to www.7hills.space between starts.
    # Cookies and site storage stay in this folder on the PC, as in a browser profile.
    webview.start(started, http_server=True, private_mode=False, storage_path=str(data_dir() / "webview"))
    tray.stop()
    core.stop()
    return 0
