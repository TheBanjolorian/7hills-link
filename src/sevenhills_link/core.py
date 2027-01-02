"""The client's brain: finds the game, links the PC, streams and uploads.

Independent of the window, so it can be tested and run headless.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections import deque
import webbrowser
from pathlib import Path

from . import __version__, aivoice, api, assist, bindings, blackbox, cockpitlogin, dropout, gameprofile, blueprints, chat, commsrelay, contracts, deckfeed, detect, gamecfg, gamelog, injuries, killfeed, loadout, location, miningread, overlay, protoset, rrr, screen, sharing, shipview, situation, tones, updater, voice, voicenet
from .log import log
from .outgoing import for_upload
from .paths import data_dir
from .pills import pills as pills_of
from .talkers import Talkers
from .prefs import Prefs, can_autostart
from . import passphrase as pp
from .stream import GameStream
from . import telereason

KILL_PLACES = ("edge", "float", "live")   # prefs kill_edge, kill_float, kill_live
KILL_KEY = "kills"      # the button for the fight, learned as "game:kills" (0.60.0)
MIN_GAP = 0.25          # at most 4 uploads a second; sent as soon as something changes
TICK = 0.05             # how often the loop looks for news
HEARTBEAT = 15.0        # upload at least this often while connected, even if nothing new
SETTINGS_EVERY = 30.0   # refresh sharing settings from 7Net
LOCATIONS_EVERY = 30 * 60.0   # sync the shared table of location numbers with 7Net
LOCATIONS_NEW = 60.0          # ... and this soon after this PC learnt a new number
UPDATE_EVERY = 6 * 3600 # look for a new release
UPDATE_RETRY = 3600     # after a check that failed; doubled for each one after it
UPDATE_RETRY_MAX = 24 * 3600
LOC_REFRESH = 60.0      # resend the place now and then even when it did not change
SHIP_VIEW_EVERY = 1.0   # "Hear the whole ship": how often the ship is read from the party view
CALLOUT_TICK = 0.2      # how often the voice callouts look at the telemetry (callouts.py)
FRAME_STALE_S = 2.0     # a frame older than this is no frame: the callouts forget the ship and stop a looping tone
RUNNING_EVERY = 5.0      # how often the list of processes is read to see whether the game runs

UNLINK_UNCONFIRMED = ("7Net did not confirm the unlink, so this PC is only unlinked here. "
                      "Unlink it on 7hills.space too: Profile \u2192 PCs.")


def refused_key(e: "api.ApiError") -> bool:
    """True when 7Net itself says the key is no longer valid. 7Net always sends a code
    with that; a bare 401 comes from something in between (a proxy, a sign-in page) and
    must not make the app forget a key that still works."""
    return e.status == 401 and bool(e.code)


def lost_key_message(e: "api.ApiError | None") -> str:
    """Why 7Net refused this PC's key, for the window."""
    code = getattr(e, "code", None)
    reason = getattr(e, "reason", None)
    if code == "expired":
        return "This PC was not used for 90 days, so its link expired. Link it again."
    if code == "unlinked" and reason == "admin":
        return "An admin unlinked this PC from 7Net. Link it again if you should have access."
    if code == "unlinked" and reason == "limit":
        return "This PC was unlinked because another PC was linked and you can have 5. Link it again."
    return "This PC was unlinked on 7Net. Link it again."


def _summary(frame: dict | None) -> dict:
    """What the window shows under "Right now"."""
    if not frame:
        return {}
    actor = frame.get("actor") or {}
    st = actor.get("state") or {}
    vs = (frame.get("vehicle") or {}).get("state") or {}
    loco = str(st.get("locomotion", "")).replace("ACTOR_LOCOMOTION_STATE_", "").lower()
    out = {"locomotion": loco, "seat": st.get("seat_name") or None}
    if vs.get("class_name"):
        fl = vs.get("flight") or {}
        out.update({
            "ship": str(vs.get("class_name")).replace("_", " "),
            "gear": str((fl.get("state") or {}).get("gear", "")).replace("VEHICLE_COMPONENT_DEPLOYMENT_STATE_", "").lower(),
            "mode": str((vs.get("master_mode") or {}).get("mode", "")).replace("VEHICLE_MASTER_MODE_", ""),
            "power_on": all((vs.get("power") or {}).get(k, True) for k in ("powerplants", "engines")),
        })
    return out


def _same_folder(a, b) -> bool:
    """Two paths to the same folder, however they are spelled (Windows ignores case)."""
    try:
        return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))
    except OSError:
        return False


def aged(loc: dict | None, now: float) -> dict | None:
    """The place as sent: a position kept for the radio shadow and the game server's line
    (location.py) say how many seconds ago they were read (`seen_s`) instead of when, by this
    PC's clock, so a clock that is off does not matter. Kept apart from what is compared to
    tell whether the place changed, or the age would make it change every second."""
    if not loc:
        return loc
    out = dict(loc)
    for key in ("pos", "space", "server"):
        p = out.get(key)
        if isinstance(p, dict) and "read_at" in p:
            p = dict(p)
            p["seen_s"] = int(max(0.0, now - p.pop("read_at")))
            out[key] = p
    return out


def without_uec(frame: dict | None) -> dict | None:
    """The frame as Cockpit and the Stream Deck get it on this PC: all of it but the aUEC balance.
    What goes to 7Net is picked out field by field in outgoing.py."""
    st = ((frame or {}).get("actor") or {}).get("state")
    if not isinstance(st, dict) or "uec_balance" not in st:
        return frame
    actor = dict(frame["actor"])
    actor["state"] = {k: v for k, v in st.items() if k != "uec_balance"}
    return {**frame, "actor": actor}


def comparable(frame: dict | None) -> str:
    """The frame for "did anything change?". Not the header (its counter and the game's clock)
    and not the game's debug numbers (FPS, frame times, ping): from 5.0 on they are new in every
    frame, which made every frame look changed and Link upload four times a second for nothing
    (found 2026-12-18). The debug numbers that are sent (outgoing.py) go with the next frame that
    did change or the heartbeat."""
    if frame is None:
        return ""
    rest = {k: v for k, v in frame.items() if k != "header"}
    if isinstance(rest.get("game"), dict) and "debug" in rest["game"]:
        rest["game"] = {k: v for k, v in rest["game"].items() if k != "debug"}
    return json.dumps(rest, sort_keys=True, default=str)


def _smooth(prev: float | None, value: float, k: float = 0.2) -> float:
    return value if prev is None else prev + k * (value - prev)


def _r3(v: float | None) -> float | None:
    return None if v is None else round(v, 3)


class Updates:
    """Looks for new releases, downloads them, and installs when allowed."""

    def __init__(self, core: "Core") -> None:
        self.core = core
        self.path = data_dir() / "update.json"
        try:
            self.auto = bool(json.loads(self.path.read_text(encoding="utf-8")).get("auto_install", True))
        except (OSError, ValueError):
            self.auto = True
        self.state = "idle"        # idle | checking | up_to_date | downloading | ready | installing | error
        self.latest: str | None = None
        self.file = None
        self.error: str | None = None
        self.checked_at = 0.0
        self.failures = 0          # checks in a row that failed
        self.install_hook = None   # set by the window: (Path) -> None, exits the app on success
        # 0.34.2: the player chose "Install when the game closes" while Star Citizen ran.
        self.after_game = False

    def set_auto(self, on: bool) -> None:
        self.auto = bool(on)
        try:
            self.path.write_text(json.dumps({"auto_install": self.auto}), encoding="utf-8")
        except OSError:
            pass

    def check_now(self) -> None:
        self.checked_at = time.time()
        self.state, self.error = "checking", None
        try:
            info = updater.check()
            if not info:
                self.state, self.failures = "up_to_date", 0
                return
            self.latest = info["version"]
            self.state = "downloading"
            self.file = updater.download(info)
            self.state, self.failures = "ready", 0
        except Exception as e:
            self.failures += 1
            self.state, self.error = "error", str(e)[:200]

    def wait(self) -> float:
        """Seconds from the last check to the next: 6 hours, or after failures in a row 1, 2, 4, 8, 16
        and at most 24 hours. "Check now" asks at once whatever this says."""
        if self.state != "error":
            return UPDATE_EVERY
        return min(UPDATE_RETRY * 2 ** min(max(self.failures - 1, 0), 10), UPDATE_RETRY_MAX)

    def tick(self) -> None:
        if not updater.can_install():
            self.state = "source"   # running from source: nothing to update
            return
        if time.time() - self.checked_at >= self.wait():
            threading.Thread(target=self.check_now, name="update-check", daemon=True).start()
            self.checked_at = time.time()
        # Install by itself only between play sessions: not while the game streams telemetry, and
        # (0.34.2) not while Star Citizen runs at all, since a restart opens the sticks again.
        playing = bool(self.core.stream and self.core.stream.connected) or self.game_running()
        if self.state == "ready" and (self.auto or self.after_game) and not playing and self.core.link is None \
                and updater.can_install():
            self.after_game = False
            self.install()

    def game_running(self) -> bool:
        g = getattr(self.core, "game", None)
        return bool(g and g.running)

    def install(self) -> None:
        if self.state != "ready" or not self.file or not self.install_hook:
            return
        self.state = "installing"
        try:
            self.install_hook(self.file)
        except Exception as e:
            self.state, self.error = "error", str(e)[:200]

    def status(self) -> dict:
        return {"state": self.state, "latest": self.latest, "error": self.error, "auto": self.auto,
                "can_install": updater.can_install(), "game_running": self.game_running(),
                "after_game": self.after_game}


class Core:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.installs: list[detect.Install] = []
        self.channel: str | None = None
        self.cfg_state: dict[str, dict] = {}
        self.env_ok: bool | None = False
        self.needs_restart = False
        self._port_admin: set[str] = set()      # channels whose user.cfg needs permission to change the port
        self.stream: GameStream | None = None
        # The game's telemetry passphrase (passphrase.py): kept in memory for the stream, never sent to 7Net.
        self.passphrase: str | None = pp.load()
        self.stream_exe: str | None = None
        self.proto_error: str | None = None
        self.token = api.load_token()
        self.linked = bool(self.token)
        self.link: dict | None = None
        self.updates = Updates(self)
        self.prefs = Prefs()
        # StarCitizen.exe per channel, picked by the player with Browse; wins over what scan finds.
        self.game_path_file = data_dir() / "game.json"
        try:
            gp = json.loads(self.game_path_file.read_text(encoding="utf-8")).get("paths") or {}
        except (OSError, ValueError, AttributeError):
            gp = {}
        self.game_paths: dict[str, str] = {str(k): str(v) for k, v in gp.items()} if isinstance(gp, dict) else {}
        self.link_error: str | None = None
        self.member: dict | None = None
        self.access: dict | None = None     # {feature: bool} from 7Net; None = not told (everything allowed)
        self.settings: dict | None = None
        # Cockpit (0.48.0): may the member open it, and is this key proved to sit on their own PC?
        # {open, proved} from 7Net. It is signed in with this PC's key (cockpitlogin.py), and the
        # window side is told when the PC is linked and unlinked (cockpit.py, set by the window).
        self.cockpit: dict | None = None
        # Off, Online or Full, and whether the owner has stopped all sharing (sharing.py, 0.57.0).
        self.sharing = sharing.Choice(data_dir() / "share.json")
        self.share_error: str | None = None
        self.signin = cockpitlogin.SignIn(self)
        self.on_linked = None
        self.on_unlinked = None
        self.last_upload: float = 0
        self.upload_error: str | None = None
        self.uploads = 0
        self._last_settings = 0.0
        self._running = False       # the game of the chosen channel runs (see _game_running)
        self._running_at = 0.0
        self.place_only = False     # uploading without telemetry: the place from Game.log and the screen only
        # Why no telemetry arrives while the game runs (telereason.py, 0.42.0): sent with the
        # place-only uploads and shown in the headline. None while frames arrive.
        self.tele_why: str | None = None
        self._tele_watch = telereason.Watch()
        self._stop = threading.Event()
        self._traffic: deque = deque(maxlen=120)   # (time, bytes out, bytes in), one per tick second
        self.delay_wait = None    # s from the game's frame to the start of its upload (smoothed)
        self.delay_upload = None  # s the upload to 7Net took (smoothed)
        # Where the player is, from Game.log next to the game's exe (see location.py).
        # The game's location numbers: the shipped list plus what this PC's own log has shown.
        self.tracker = location.Tracker(location.Places.load(), location.LocationTable.load())
        self.gamelog: location.GameLogFollower | None = None
        # The player's contracts from Game.log, sent with the place for the contract card (0.34.0).
        self.contracts = contracts.Contracts()
        # What the player wears and carries, from Game.log, for Cockpit's On foot tab (0.43.0).
        self.loadout = loadout.Loadout()
        # Where the player is hurt, from Game.log, for Cockpit's On foot tab (0.44.0).
        self.injuries = injuries.Injuries()
        # The banner over the game (0.44.0), off until the member turns it on.
        self.banner = overlay.Banner(lambda: self.prefs.get("edge_banner"))
        # Who took whom, told to 7Net the moment Game.log has it (0.60.0): SPLASH and DESTROYED.
        self.kills = killfeed.KillFeed(handle=self._handle, send=self._send_kill)
        self.kills.start()
        self._kill_test = "loss"       # so that the first test says SPLASH
        self.on_kill_key = None        # opens the fight over the game (app.py)
        # The RS number and the scan panel, read off the screen while Cockpit's Mining tab asks (0.34.0).
        self.mining = miningread.MiningReader(self)
        # The location numbers every member's client learnt, merged by 7Net (see _sync_locations).
        self._locations_at = 0.0
        self._locations_busy = False
        # The exact place from the r_displayinfo text on screen, while sharing Full (see screen.py).
        self.screen = screen.ScreenReader(self.tracker, self.tracker.places)
        # The exact position is sent only when the member turned it on (Settings → Game).
        self.tracker.share_position = self.prefs.get("exact_position")
        self.screen.start()
        # What the player is doing there, from the telemetry (see situation.py).
        self.steady = situation.Steady()
        # Blueprints the player receives, from LIVE's Game.log and logbackups (see blueprints.py).
        self.blueprints = blueprints.Watcher(
            send=self._send_blueprints, folder=self._live_folder, ready=lambda: bool(self.token),
            state_path=data_dir() / "blueprints.json", on_error=self._blueprints_error)
        self.blueprints.set_enabled(self.prefs.get("blueprints"))
        self.blueprints.start()
        # Game log events for 7Net's evening and battle reports (see gamelog.py). Not the same as
        # self.gamelog, which follows Game.log for the place.
        self.logevents = gamelog.Watcher(
            send=self._send_logevents, folder=self._live_folder, ready=lambda: bool(self.token),
            state_path=data_dir() / "gamelog.json", on_error=self._blueprints_error)
        self.logevents.set_enabled(self.prefs.get("gamelog"))
        self.logevents.start()
        # The Stream Deck plugin's feed on 127.0.0.1 (deckfeed.py); started in run().
        self.deck = deckfeed.DeckFeed(self)
        # Voice callouts: what 7Net published, the member's choices, and the player (voice.py).
        # Off until the member turns them on.
        # The guns' own names are asked for by the guns in the telemetry: not while none of it may leave.
        self.callouts = voice.Callouts(token=lambda: self.token, may_ask=lambda: self.sharing.held() is None)
        # Repair, rearm, refuel: said when the hangar is asked to open and the ship is short (0.44.0).
        self.rrr = rrr.Reminder(say=self.callouts.say_key)
        # Assist (0.38.0): the helmet button, pressed once when the oxygen is gone (assist.py).
        self.assist = assist.Assist(self.prefs, lambda: self.stream, on_press=self.callouts.engine.note_helmet,
                                    may=lambda: self.may("assist_helmet"))
        # Auto drop-out (0.40.0): leaves quantum once, for a jump armed on 7Net (dropout.py).
        self.dropout = dropout.DropOut(self.prefs, lambda: self.stream, may=lambda: self.may("assist_dropout"))
        # The black box (blackbox.py): the last minutes of telemetry, sent on death or a lost
        # ship. Fed from the same loop as the callouts; its markers use the callouts' rules.
        self.blackbox = blackbox.BlackBox(
            send=self._send_blackbox, ready=lambda: bool(self.token) and self.sharing.held() is None, queue_dir=data_dir() / "blackbox",
            published=lambda: self.callouts.published, handle=self._handle)
        self._blackbox_by_share()
        self.blackbox.start()
        self._callout_thread = threading.Thread(target=self._callouts_loop, name="callouts", daemon=True)
        # Voice nets (voicenet.py): radio-style voice with 7Net's nets, in a process of its own.
        # While it runs, the voice callouts play through it on the chosen headphones.
        self.voice = voicenet.VoiceNets(token=lambda: self.token, on_refused=self._lost_key, on_active=self._active_channel)
        self.callouts.player.route = self.voice
        # Comms on 7hills.space (commsrelay.py, 0.30.0): Mute comms and the level from /live and /mobile.
        self.comms = commsrelay.CommsRelay(token=lambda: self.token, voice=self.voice)
        self.voice.on_comms = self.comms.nudge
        # The VC channel of Talk (0.64.0): told through 7Net to a browser, and to Cockpit's windows when there are any.
        self.on_vc = None
        self.voice.on_vc = self._vc_word
        # Chats and Dispatch asks (chat.py, 0.20.0): shown on the Voice tab and on Home.
        self.chats = chat.Chats(token=lambda: self.token, on_new=lambda: self._tone("chat", 40))
        self.chats.set_notify(self.prefs.get("chat_tone"))
        self.dispatch = chat.Dispatch(token=lambda: self.token, on_ask=self._dispatch_asked)
        self.chats.start()
        self.dispatch.start()
        # Talk to the 7Net AI (aivoice.py, 0.23.0): a talk key of its own in the voice engine,
        # the answer in the same headphones.
        self.ai = aivoice.AiVoice(token=lambda: self.token, nets=self.voice, on_heard=lambda: self._tone("heard", 50),
                                  on_empty=lambda: self._tone("empty", 50))
        self.ai.set_sound(self.prefs.get("ai_sound"))
        self.voice.on_ai_key = self.ai.key
        # Game actions on the member's own keys and stick buttons (bindings.py, 0.39.0).
        self.bindings = bindings.Bindings(lambda: self.stream, lambda: bool(self.prefs.get("bindings")) and self.may("bindings"))
        self.voice.on_game_key = self._game_key
        self.ai.start()
        # The game's settings (game/manager.py, 0.27.0; Assist in the window): backups (moved here from 7Bind), copy
        # and restore, the joysticks and the binding editor. Its own thread, started in run().
        from .game.manager import GameSettings
        self.game = GameSettings(token=lambda: self.token, installs=lambda: list(self.installs), prefs=self.prefs,
                                 on_refused=self._lost_key, owner=self._handle, telemetry_ok=self._cfg_ok,
                                 base=api.BASE, user_agent=api.UA, api_module=api,
                                 # 0.34.2: a tone when a stick drops off USB, and Link's own talk buttons.
                                 tone=lambda name: self._tone(name, 90), link_buttons=self.voice.joy_buttons, link_keys=self.voice.key_buttons,
                                 # 0.35.0: the limiter check only while the player sits in a ship's own seat.
                                 seated=self._seated_own_seat)

        # Going live (0.31.0, Settings → Going live): done once per start, after the status is read.
        self._live_done = False
        self._game_up: bool | None = None
        self._game_checked = 0.0

    # ---------------------------------------------------------------- going live (0.31.0)

    def _my_status(self) -> str | None:
        """The member's presence status from 7Net now, or None when it cannot be read."""
        token = self.token
        if not token:
            return None
        try:
            st = api.get_presence(token).get("status")
            return st if st in chat.PRESENCE else None
        except api.ApiError:
            return None

    def _going_live(self) -> None:
        """When Link starts (also with Windows): go Online if the member was Hidden or Offline, and
        join voice, as chosen under Settings → Going live. Do not disturb is left as it is and
        voice does not come on then. Waits for the PC link and 7Net; tries for about a minute."""
        status = None
        for _ in range(12):
            if self._stop.is_set():
                return
            if self.token:
                status = self._my_status()
                if status is not None:
                    break
            self._stop.wait(5.0)
        if not self.token:
            self._live_done = True      # not linked: nothing to go live with; the game check still runs
            return
        if status is None:
            status = self.chats.me_status if self.chats.me_status in chat.PRESENCE else "auto"
        log.info("going live: status %s, online_on_start=%s, voice on_start=%s", status,
                 self.prefs.get("online_on_start"), self.voice.p["on_start"])
        if status in ("hidden", "offline") and self.prefs.get("online_on_start"):
            got = self.chats.set_presence("auto")
            if got.get("error"):
                log.warning("going live: status not changed: %s", got["error"])
            else:
                status = "auto"
        if self.voice.p["on_start"]:
            if status == "dnd":
                self.voice.note_dnd("dnd_start")
            else:
                self.voice.auto_on("start")
        self._live_done = True

    def _game_started(self) -> None:
        """Star Citizen started: join voice if it is off and the member chose so, unless the
        status is Do not disturb. Runs in a thread of its own (it asks 7Net for the status)."""
        if not self.voice.p["with_game"] or self.voice.p["on"] or not self.token:
            return
        status = self._my_status() or self.chats.me_status
        if status == "dnd":
            self.voice.note_dnd("dnd_game")
        else:
            self.voice.auto_on("game")

    def _watch_game(self, now: float) -> None:
        """Is any Star Citizen running (any channel)? On the step from not running to running,
        _game_started. Looked at every RUNNING_EVERY seconds, from the first look after going live:
        a game already running when Link starts counts as a start."""
        if not self._live_done or now - self._game_checked < RUNNING_EVERY:
            return
        self._game_checked = now
        try:
            up = bool(detect.recent_game_folders())
        except Exception:  # noqa: BLE001
            return
        was, self._game_up = self._game_up, up
        if up and not was:
            threading.Thread(target=self._game_started, name="voice-with-game", daemon=True).start()

    def _dispatch_asked(self) -> None:
        """Org Command asks for help: the tone, then "Dispatch request" when 7Net has published it
        and the member has callouts on (0.21.0)."""
        self._tone("dispatch", voice.CUT_IN)
        self.callouts.say_key("dispatch_request", voice.CUT_IN - 1)

    def _active_channel(self, net: dict) -> None:
        """The active channel changed (Next, Previous or Make active). From 0.22.1 its name is said
        ("Org", "Ghost Squadron", "Ship") with a sound from 7Net, in the ear the member chose; a short
        tone while that sound is not on this PC yet; nothing when the member switched it off."""
        if self.voice.say_name(net) == "none":
            self._tone("channel", 60)

    def _vc_word(self, word: dict) -> None:
        """The talk key for the VC channel, or how the member talks there, changed (voicenet.py)."""
        if self.on_vc:
            self.on_vc(word)
        self.comms.nudge()

    def vc_rooms(self) -> dict:
        """The VC channels for the Voice tab. {"rooms": None}: not to be had now."""
        token = self.token
        if not token:
            return {"open": False, "rooms": []}
        try:
            got = api.get_voice_rooms(token)
        except api.ApiError as e:
            # A 7Net without Talk: nothing to show. Anything else: what is shown stays.
            return {"open": False, "rooms": []} if e.status in (401, 403, 404) else {"open": None, "rooms": None}
        rooms = [r for r in got.get("rooms") or [] if isinstance(r, dict) and r.get("id") and r.get("name")]
        return {"open": bool(got.get("open")), "in": got.get("in"), "rooms": rooms}

    def _tone(self, name: str, priority: int) -> None:
        """A short tone of the client's own (tones.py), through the callout player."""
        try:
            path, seconds = tones.tone_file(name)
            self.callouts.player.say(path, seconds, priority)
        except OSError:
            log.exception("tone %s", name)

    def _callouts_loop(self) -> None:
        """Feeds the voice callouts and the black box from the telemetry, apart from the upload
        loop so a slow upload never delays a warning. The black box sends only from its own
        thread, and only when a recording is cut. Every few seconds the ship the member sits in
        is fed to the callouts too (hearing the whole ship)."""
        last_ship = 0.0
        while not self._stop.wait(CALLOUT_TICK):
            try:
                self.callouts.sync()
                stream = self.stream
                frame = None
                if not stream or not stream.connected:
                    if stream:
                        stream.hear()          # do not save up old events for later
                    if self.callouts.on:
                        self.callouts.feed(None, [])   # no game: a looping warning tone stops
                    self.assist.feed(None)
                    self.dropout.feed(None)
                elif not self.callouts.on and not self.blackbox.enabled and not self.assist.wants_frames() and not self.dropout.wants_frames():
                    stream.hear()
                else:
                    frame, events = stream.hear()
                    raw = stream.peek()        # as the game sent it: hear() puts the contract's details back
                    if frame is not None and stream.frame_age() > FRAME_STALE_S:
                        frame = raw = None     # the game stopped sending (menu, loading): nothing is true any more
                    try:
                        self.assist.feed(frame)    # before the callouts: they say "Helmet on" for its press
                    except Exception:
                        pass
                    try:
                        self.dropout.feed(raw)     # the armed jump: one press inside the stretch
                    except Exception:
                        pass
                    if self.blackbox.enabled:
                        try:
                            self.blackbox.feed(raw, events)
                        except Exception:
                            pass               # the black box must never take the callouts down
                    if self.callouts.on:
                        self.callouts.feed(frame, events)
                now = time.time()
                if self.rrr.pending or now - last_ship >= SHIP_VIEW_EVERY:
                    self.rrr.feed(self._peek_frame() if stream and stream.connected and stream.frame_age() <= FRAME_STALE_S else None)
                if now - last_ship >= SHIP_VIEW_EVERY:
                    last_ship = now
                    self.callouts.feed_ship(self._party_view(), frame)
            except Exception:
                pass                           # a callout must never take the client down

    def _party_view(self) -> dict | None:
        """The member's party as 7Net shows it, for "Hear the whole ship". The Stream Deck feed's
        copy when it has a fresh one (so 7Net is not asked twice), else fetched here. Only asked
        for while the member has both callouts and the whole ship switched on, or sits in a crew
        seat with Ship actions on: then it also says whether the pilot lets crew control the ship
        (0.45.0, crew_control_off). The callouts say nothing unless their own switches are on."""
        hearing = self.callouts.on and self.callouts.whole_ship
        crew_seat = bool(self.prefs.get("ship_actions")) and shipview.seat_needs_engineer(self._peek_frame())
        if not (self.token and (hearing or crew_seat)):
            return None
        if self.deck.view is not None and time.time() - self.deck.view_at < 3:
            return self.deck.view
        now = time.time()
        if now < getattr(self, "_view_wait", 0.0):
            return getattr(self, "_view", None)
        try:
            self._view = api.get_view(self.token)
            self._view_at = now
            # Not in a party: ask again in a while, not every second.
            hear = self._view.get("hear") or {}
            # In a party or an event, or aboard a ship as an engineer: every second. An engineer
            # not aboard anything: every 5 s, so boarding is noticed soon. Otherwise now and then.
            fast = self._view.get("party") or hear.get("from") == "event" or hear.get("ship")
            self._view_wait = now + (0.0 if fast else 5.0 if self._view.get("engineer") else 10.0)
        except api.ApiError:
            self._view, self._view_wait = None, now + 15.0
        return self._view

    # ---------------------------------------------------------------- setup

    def scan(self) -> None:
        installs = detect.apply_choices(detect.find_installs(detect.user_roots()), self.game_paths)
        running = detect.running_channel()
        with self.lock:
            self.installs = installs
            names = [i.channel for i in installs]
            if running and running in names:
                self.channel = running
            elif self.channel not in names:
                self.channel = "LIVE" if "LIVE" in names else (names[0] if names else None)
            self.cfg_state = {i.channel: {"missing": gamecfg.missing(i.user_cfg), "path": str(i.user_cfg)} for i in installs}
            self.env_ok = gamecfg.env_enabled()
            self._sync_passphrase()
            if running is None:
                self._sync_port()

    def set_game_path(self, channel: str, exe: str | None) -> str | None:
        """Pick (or with None, forget) StarCitizen.exe for a channel. Returns an error text or None."""
        channel = str(channel).upper()
        if exe:
            inst = detect.install_from_exe(exe)
            if inst is None:
                return "Pick StarCitizen.exe inside a Bin64 folder"
            if inst.channel != channel:
                return f"That exe is in the {inst.channel} folder, not {channel}"
            self.game_paths[channel] = str(inst.exe)
        else:
            self.game_paths.pop(channel, None)
        try:
            self.game_path_file.write_text(json.dumps({"paths": self.game_paths}), encoding="utf-8")
        except OSError:
            pass
        self.scan()
        with self.lock:
            if exe:
                self.channel = channel
            self._restart_stream()
        return None

    def current(self) -> detect.Install | None:
        return next((i for i in self.installs if i.channel == self.channel), None)

    def set_channel(self, channel: str) -> None:
        with self.lock:
            if any(i.channel == channel for i in self.installs):
                self.channel = channel
                self._restart_stream()

    def enable_telemetry(self) -> dict:
        """Write user.cfg for every install found, and the user environment variable."""
        result = {"changed": [], "needs_admin": [], "errors": [], "env_howto": None}
        secret = self._own_passphrase()
        for inst in self.installs:
            try:
                if gamecfg.apply(inst.user_cfg, passphrase=secret, debug_info=self.cockpit_open()):
                    result["changed"].append(inst.channel)
            except gamecfg.NeedsAdmin:
                if gamecfg.apply_elevated(inst.user_cfg):
                    result["needs_admin"].append(inst.channel)
                else:
                    result["errors"].append(inst.channel + ": no permission")
            except Exception as e:
                result["errors"].append(f"{inst.channel}: {e}")
        if gamecfg.env_manual():
            if gamecfg.env_enabled() is not True:
                result["env_howto"] = gamecfg.ENV_HOWTO
        else:
            try:
                if not gamecfg.env_enabled():
                    gamecfg.enable_env()
            except Exception as e:
                result["errors"].append(f"environment: {e}")
        if result["changed"] or result["needs_admin"]:
            self.needs_restart = True
        time.sleep(1.5 if result["needs_admin"] else 0)
        self.scan()
        return result

    # ---------------------------------------------------------------- blueprints

    def _live_folder(self) -> Path | None:
        """LIVE's folder: blueprints are read there only, whichever channel is chosen."""
        inst = next((i for i in self.installs if i.channel == "LIVE"), None)
        return inst.folder if inst else None

    def _send_blueprints(self, live: bool, sessions: list[dict]) -> dict:
        token = self.token
        if not token:
            raise api.ApiError(0, "This PC is not linked.")
        return api.send_blueprints(token, live, sessions)

    def _handle(self) -> str | None:
        m = self.member
        h = m.get("handle") if isinstance(m, dict) else None
        return h if isinstance(h, str) and h != "Unknown" else None

    def _send_blackbox(self, body: dict) -> dict:
        token = self.token
        if not token:
            raise api.ApiError(0, "This PC is not linked.")
        try:
            return api.send_blackbox(token, body)
        except api.ApiError as e:
            if refused_key(e):
                self._lost_key(e)
            raise

    def set_blackbox(self, on: bool) -> None:
        """The Black box switch on the main view."""
        self.prefs.set("blackbox", bool(on))
        self._blackbox_by_share()

    def _blackbox_by_share(self) -> None:
        """A recording is telemetry: with sharing Off, or stopped for everyone, nothing is recorded, and
        what waited to be sent is thrown away (0.57.0)."""
        stopped = self.sharing.stopped()
        on = self.prefs.get("blackbox") and not stopped
        if on != self.blackbox.enabled:
            self.blackbox.set_enabled(on)
        if stopped:
            self.blackbox.discard()

    def _send_logevents(self, live: bool, sessions: list[dict]) -> dict:
        token = self.token
        if not token:
            raise api.ApiError(0, "This PC is not linked.")
        return api.send_gamelog(token, live, sessions)

    def _send_kill(self, event: dict) -> dict | None:
        """One kill or loss to 7Net at once. The log line itself goes with the others (gamelog.py)."""
        token = self.token
        if not token or not self.prefs.get("gamelog") or not self.may("gamelog"):
            return None
        # Where it may pop up. With none the kill still counts in 7Net.
        places = [p for p in KILL_PLACES if self.prefs.get("kill_" + p)] if killfeed.by_player(event) else []
        return api.send_kill(token, {**event, "show": places})

    def kill_test(self, place: str) -> str | None:
        """SPLASH, and the next time DESTROYED, with a made-up player in one place, also while its switch
        is off. Answers what is wrong, or None."""
        if place not in KILL_PLACES:
            return "Unknown place"
        if not self.token:
            return "Link this PC first"
        if not self.prefs.get("gamelog"):
            return "Turn on Share game log events first"
        self._kill_test = "loss" if self._kill_test == "win" else "win"
        try:
            api.test_kill(self.token, place, self._kill_test)
        except Exception as e:  # noqa: BLE001 - said beside the button
            log.info("kill test: %s", e)
            return "7Net did not answer. Try again in a moment."
        return None

    def _game_key(self, bid: str, down: bool) -> None:
        """A button from the voice engine: the one for the fight, or a game binding's."""
        if bid == KILL_KEY:
            if down and self.on_kill_key:
                threading.Thread(target=self.on_kill_key, name="kill-key", daemon=True).start()
            return
        self.bindings.on_key(bid, down)

    def set_logevents(self, on: bool) -> None:
        """The "Share game log events" switch on the main view."""
        self.prefs.set("gamelog", bool(on))
        self.logevents.set_enabled(bool(on))

    def _blueprints_error(self, e: Exception) -> None:
        if isinstance(e, api.ApiError) and refused_key(e):
            self._lost_key(e)

    def set_blueprints(self, on: bool) -> None:
        """The Blueprints switch on the main view. Turning it on reads every log once."""
        self.prefs.set("blueprints", bool(on))
        self.blueprints.set_enabled(bool(on) and self.may("blueprints"), fresh=True)

    # ---------------------------------------------------------------- Stream Deck

    def set_deck(self, on: bool) -> None:
        """The "Feed my Stream Deck" switch on the main view."""
        self.prefs.set("deck_feed", bool(on))
        if on and self.may("deck_own"):
            self.deck.start()
        else:
            self.deck.stop()

    def set_assist(self, on: bool) -> dict:
        """Assist tab → "Let Link press buttons in the game". Pressing needs the game's actions
        line in user.cfg, the same one Ship actions uses: switching Assist on writes it; switching
        it off leaves the line alone while Ship actions still wants it."""
        result = {"changed": [], "needs_admin": [], "errors": []}
        want = bool(on) or bool(self.prefs.get("ship_actions")) or bool(self.prefs.get("bindings")) or bool(self.prefs.get("assist_dropout"))
        for inst in self.installs:
            try:
                if gamecfg.set_actions(inst.user_cfg, want):
                    result["changed"].append(inst.channel)
            except gamecfg.NeedsAdmin:
                if gamecfg.apply_elevated(inst.user_cfg, actions=want):
                    result["needs_admin"].append(inst.channel)
                else:
                    result["errors"].append(inst.channel + ": no permission")
            except Exception as e:
                result["errors"].append(f"{inst.channel}: {e}")
        if not on or not result["errors"]:
            self.prefs.set("assist", bool(on))
        if result["changed"] or result["needs_admin"]:
            self.needs_restart = True
        return result

    def set_dropout(self, on: bool) -> dict:
        """Front → "Auto drop-out". Like Assist it presses through the game's actions line in
        user.cfg: switching it on writes the line; switching it off leaves the line alone while
        Ship actions, Assist or My bindings still want it, and drops a jump that is armed."""
        result = {"changed": [], "needs_admin": [], "errors": []}
        if on and not self.may("assist_dropout"):
            result["errors"].append("Not available for your rank")
            return result
        want = bool(on) or any(bool(self.prefs.get(k)) for k in ("ship_actions", "assist", "bindings"))
        for inst in self.installs:
            try:
                if gamecfg.set_actions(inst.user_cfg, want):
                    result["changed"].append(inst.channel)
            except gamecfg.NeedsAdmin:
                if gamecfg.apply_elevated(inst.user_cfg, actions=want):
                    result["needs_admin"].append(inst.channel)
                else:
                    result["errors"].append(inst.channel + ": no permission")
            except Exception as e:
                result["errors"].append(f"{inst.channel}: {e}")
        if not on or not result["errors"]:
            self.prefs.set("assist_dropout", bool(on))
        if not on:
            self.dropout.cancel("switched_off")
        if result["changed"] or result["needs_admin"]:
            self.needs_restart = True
        return result

    def set_bindings(self, on: bool) -> dict:
        """Assist → Bindings → "My bindings": like Assist, it needs the game's actions line."""
        result = {"changed": [], "needs_admin": [], "errors": []}
        if on and not self.may("bindings"):
            result["errors"].append("Not available for your rank")
            return result
        want = bool(on) or bool(self.prefs.get("ship_actions")) or bool(self.prefs.get("assist")) or bool(self.prefs.get("assist_dropout"))
        for inst in self.installs:
            try:
                if gamecfg.set_actions(inst.user_cfg, want):
                    result["changed"].append(inst.channel)
            except gamecfg.NeedsAdmin:
                if gamecfg.apply_elevated(inst.user_cfg, actions=want):
                    result["needs_admin"].append(inst.channel)
                else:
                    result["errors"].append(inst.channel + ": no permission")
            except Exception as e:
                result["errors"].append(f"{inst.channel}: {e}")
        if not on or not result["errors"]:
            self.prefs.set("bindings", bool(on))
        if result["changed"] or result["needs_admin"]:
            self.needs_restart = True
        return result

    def bindings_status(self) -> dict:
        st = self.bindings.status(self.voice.game_keys())
        s = self.stream
        st.update({"on": bool(self.prefs.get("bindings")), "may": self.may("bindings"),
                   "can_press": bool(s and s.can_trigger()), "actions": self.bindings.actions() if self.prefs.get("bindings") else []})
        return st

    def set_ship_actions(self, on: bool) -> dict:
        """Settings → Stream Deck → Ship actions: the actions line in every install's user.cfg.
        It lets the Stream Deck plugin send them, and 7Hills Link itself for the nine buttons on
        Cockpit (edgewin.py) (5.0 and later)."""
        result = {"changed": [], "needs_admin": [], "errors": []}
        if on and not self.may("ship_actions"):
            result["errors"].append("Not available for your rank")
            return result
        line = bool(on) or any(bool(self.prefs.get(k)) for k in ("assist", "bindings", "assist_dropout"))   # they press through the same line
        for inst in self.installs:
            try:
                if gamecfg.set_actions(inst.user_cfg, line):
                    result["changed"].append(inst.channel)
            except gamecfg.NeedsAdmin:
                if gamecfg.apply_elevated(inst.user_cfg, actions=line):
                    result["needs_admin"].append(inst.channel)
                else:
                    result["errors"].append(inst.channel + ": no permission")
            except Exception as e:
                result["errors"].append(f"{inst.channel}: {e}")
        if not result["errors"]:
            self.prefs.set("ship_actions", bool(on))
        if result["changed"] or result["needs_admin"]:
            self.needs_restart = True
        return result

    # ---------------------------------------------------------------- stream

    def _restart_gamelog(self, inst: detect.Install | None) -> None:
        path = inst.folder / "Game.log" if inst else None
        if self.gamelog and path and self.gamelog.path == path:
            return
        if self.gamelog:
            self.gamelog.stop()
            self.gamelog = None
        self.tracker.reset()
        self.contracts.reset()
        self.loadout.reset()
        self.injuries.reset()
        # 0.34.2: game/manager.py reads the order the game gave the sticks ("Connected joystick0: …").
        self.game.set_log_channel(inst.channel if inst else None)
        if path:
            self.gamelog = location.GameLogFollower(path, self.tracker, listeners=[self.blackbox.feed_log_line, self.contracts.feed, self.loadout.feed,
                                                                                    self.injuries.feed, self.rrr.feed_line, self.kills.feed, self.game.feed_log_line])
            self.gamelog.start()

    def _restart_stream(self) -> None:
        inst = self.current()
        self._restart_gamelog(inst)
        if self.stream:
            self.stream.stop()
            self.stream = None
        self.stream_exe = None
        if not inst:
            return
        try:
            fds = protoset.load(inst.exe)
            self.proto_error = None
        except Exception as e:
            self.proto_error = str(e)[:200]
            return
        self.stream = GameStream(fds, gamecfg.ports_for(inst.user_cfg), get_passphrase=self._passphrases,
                                 on_accepted=self._passphrase_accepted)
        self.stream.start()
        self.stream_exe = str(inst.exe)

    def ensure_stream(self) -> None:
        inst = self.current()
        if inst and (self.stream is None or self.stream_exe != str(inst.exe)):
            self._restart_stream()

    # ---------------------------------------------------------------- telemetry passphrase

    def _own_passphrase(self) -> str:
        """The PC's passphrase: the one kept, else one already in a user.cfg, else a new one."""
        if not self.passphrase:
            found = next((p for p in (gamecfg.passphrase_in(i.user_cfg) for i in self.installs) if p and not pp.problem(p)), None)
            value = found or pp.generate()
            try:
                pp.save(value)
            except OSError as e:
                log.warning("could not keep the telemetry passphrase: %s", e)
            self.passphrase = value
        return self.passphrase

    def _write_passphrase(self, value: str, replace: bool) -> None:
        """Put the passphrase in each install's user.cfg where telemetry is already switched on.
        No Windows permission prompt for this: a user.cfg under Program Files is left as it is,
        and the stream also tries that file's own line (_passphrases). `replace`: also where
        the file has another one (the member pasted a new passphrase)."""
        for inst in self.installs:
            try:
                if gamecfg.read_cfg(inst.user_cfg).get("server.game.telemetry.enabled") != "1":
                    continue
                cur = gamecfg.passphrase_in(inst.user_cfg)
                if cur == value or (cur and not replace):
                    continue
                if gamecfg.set_passphrase(inst.user_cfg, value):
                    log.info("telemetry passphrase written to %s user.cfg", inst.channel)
            except gamecfg.NeedsAdmin:
                pass
            except Exception as e:
                log.warning("passphrase in %s user.cfg: %s", inst.channel, e)

    def _sync_passphrase(self) -> None:
        """After a scan: make sure the PC has a passphrase and that it is in user.cfg."""
        if not any(gamecfg.read_cfg(i.user_cfg).get("server.game.telemetry.enabled") == "1" for i in self.installs):
            return
        self._write_passphrase(self._own_passphrase(), replace=False)

    def _sync_port(self) -> None:
        """After a scan with the game closed: move the 50051 Link wrote until 0.46.0 to the game's
        own port, so StarDeck finds the game (gamecfg.move_port). Not while the game runs: it read
        the file at start, and a newer file would look like "restart the game" (telereason.py).
        No Windows permission prompt for this: such a file waits for the button (old_port_installs)."""
        for inst in self.installs:
            try:
                if gamecfg.move_port(inst.user_cfg):
                    log.info("telemetry port in %s user.cfg moved from %d to %d", inst.channel, gamecfg.OLD_PORT, gamecfg.DEFAULT_PORT)
                self._port_admin.discard(inst.channel)
            except gamecfg.NeedsAdmin:
                self._port_admin.add(inst.channel)
            except Exception as e:
                log.warning("telemetry port in %s user.cfg: %s", inst.channel, e)

    def old_port_installs(self) -> list[str]:
        """The installs still on Link's old port because Windows wants permission to change the file."""
        return [i.channel for i in self.installs if i.channel in self._port_admin and gamecfg.on_old_port(i.user_cfg)]

    def move_port(self) -> dict:
        """Settings → Game: move the port where Windows has to be asked first."""
        result = {"changed": [], "needs_admin": [], "errors": []}
        for inst in self.installs:
            try:
                if gamecfg.move_port(inst.user_cfg):
                    result["changed"].append(inst.channel)
            except gamecfg.NeedsAdmin:
                if gamecfg.apply_elevated(inst.user_cfg, only="default-port"):
                    result["needs_admin"].append(inst.channel)
                else:
                    result["errors"].append(inst.channel + ": no permission")
            except Exception as e:
                result["errors"].append(f"{inst.channel}: {e}")
        if (result["changed"] or result["needs_admin"]) and detect.running_channel():
            self.needs_restart = True
        log.info("telemetry port moved for %s", ", ".join(result["changed"] + result["needs_admin"]) or "no install")
        return result

    def _passphrases(self) -> list[str]:
        """What the stream tries, in order: the one kept, then the chosen install's user.cfg line."""
        out = []
        # The game's own passphrase, from the player's profile: only when the member switched
        # "Read the passphrase from the game" on (0.39.2). It is what the game's menu shows.
        prof = self.game_profile()
        if prof and prof.get("passphrase"):
            out.append(prof["passphrase"])
        if self.passphrase and self.passphrase not in out:
            out.append(self.passphrase)
        # After "New passphrase" the running game still has the one before, until it restarts.
        for old in getattr(self, "_passphrase_before", []):
            if old and old not in out:
                out.append(old)
        inst = self.current()
        cfg = gamecfg.passphrase_in(inst.user_cfg) if inst else None
        if cfg and cfg not in out:
            out.append(cfg)
        return out

    def tracked_title(self) -> str | None:
        try:
            return self.stream.tracked_title() if self.stream else None
        except Exception:  # noqa: BLE001 - the card still works from Game.log alone
            return None

    def contract_card(self, telemetry: bool = True) -> dict | None:
        """The contract the card shows: with several active, the one tracked in the game. Without
        `telemetry` only what Game.log says: which one is tracked, and its giver, come from the telemetry."""
        card = self.contracts.snapshot(tracked=self.tracked_title() if telemetry else None)
        # 0.44.0: the giver, so 7Net can tell two missions with the same name apart.
        if card and card.get("follows") == "game":
            try:
                card["giver"] = self.stream.tracked_giver() if self.stream else None
            except Exception:  # noqa: BLE001
                card["giver"] = None
        return card

    def contract_next(self) -> dict | None:
        """The card's switch: the next active contract (does nothing while the game's tracked one decides)."""
        self.contracts.next_shown(self.tracked_title())
        return self.contract_card()

    def loadout_card(self) -> dict | None:
        """What the player wears and carries (loadout.py), for Cockpit's On foot tab."""
        return self.loadout.snapshot()

    def game_profile(self) -> dict | None:
        """The chosen install's telemetry rows from the player's profile (gameprofile.py), read at
        most every 5 s. None unless the member switched the reading on."""
        if not self.prefs.get("read_profile"):
            return None
        inst = self.current()
        if not inst:
            return None
        now = time.time()
        cached = getattr(self, "_profile_cache", None)
        if cached and cached[0] == str(inst.folder) and now - cached[1] < 5.0:
            return cached[2]
        try:
            got = gameprofile.read(inst.folder)
        except Exception as e:  # reading a profile must never break the stream
            log.info("game profile: %s", type(e).__name__)
            got = None
        self._profile_cache = (str(inst.folder), now, got)
        return got

    def profile_status(self) -> dict:
        """For the window: what the game's own settings say. Never the passphrase itself."""
        on = bool(self.prefs.get("read_profile"))
        prof = self.game_profile() if on else None
        return {"read": on, "found": prof is not None, "has_passphrase": bool(prof and prof.get("passphrase")),
                "telemetry": prof.get("telemetry") if prof else None, "debug": prof.get("debug") if prof else None,
                "actions": prof.get("actions") if prof else None}

    def _passphrase_accepted(self, value: str) -> None:
        """The game took a passphrase other than the one kept (user.cfg's): keep that one. Not the
        one read from the game's profile: that one stays the game's, and is read again each time,
        so Link never copies it into user.cfg."""
        prof = self.game_profile()
        if prof and prof.get("passphrase") == value:
            return
        if value != self.passphrase:
            try:
                pp.save(value)
            except OSError:
                pass
            self.passphrase = value

    def set_passphrase(self, text: str | None) -> str | None:
        """Keep the passphrase the member pasted, put it in user.cfg, and connect again with it. An error text, or None."""
        value = pp.clean(text)
        if not value:
            return "Paste the passphrase from the game first."
        if len(value) < 4:
            return "That is too short to be the game's passphrase."
        if pp.problem(value):
            return pp.problem(value)
        try:
            pp.save(value)
        except OSError as e:
            return f"Could not keep it on this PC: {e}"
        self.passphrase = value
        # So the game uses the same one after its next start: the menu's new passphrase lasts only
        # until then, as the game reads user.cfg at start.
        self._write_passphrase(value, replace=True)
        if self.stream:
            self.stream.retry_now()
        log.info("telemetry passphrase set")
        return None

    def new_passphrase(self) -> dict:
        """Settings → Game → New passphrase (0.38.1): make a new random one for this PC and write
        it to every install's user.cfg where telemetry is on, also over one set by hand. The game
        reads user.cfg at start, so it is restarted once; until then the stream also tries the
        one before."""
        result = {"changed": [], "needs_admin": [], "errors": []}
        before = self.passphrase
        value = pp.generate()
        try:
            pp.save(value)
        except OSError as e:
            result["errors"].append(f"Could not keep it on this PC: {e}")
            return result
        self.passphrase = value
        self._passphrase_before = [before] if before else []
        for inst in self.installs:
            try:
                if gamecfg.read_cfg(inst.user_cfg).get("server.game.telemetry.enabled") != "1":
                    continue
                had = gamecfg.passphrase_in(inst.user_cfg)
                if had and had != value and had not in self._passphrase_before:
                    self._passphrase_before.append(had)
                if gamecfg.set_passphrase(inst.user_cfg, value):
                    result["changed"].append(inst.channel)
            except gamecfg.NeedsAdmin:
                if gamecfg.apply_elevated(inst.user_cfg, only="replace-passphrase"):
                    result["needs_admin"].append(inst.channel)
                else:
                    result["errors"].append(inst.channel + ": no permission")
            except Exception as e:
                result["errors"].append(f"{inst.channel}: {e}")
        if result["changed"] or result["needs_admin"]:
            self.needs_restart = True
        log.info("new telemetry passphrase for %s", ", ".join(result["changed"] + result["needs_admin"]) or "no install")
        return result

    def external_installs(self) -> list[str]:
        """The installs whose user.cfg lets the whole network connect to the game's telemetry."""
        out = []
        for inst in self.installs:
            try:
                if gamecfg.external_on(inst.user_cfg):
                    out.append(inst.channel)
            except Exception:
                pass
        return out

    def set_local_only(self) -> dict:
        """Settings → Game: make the game listen on this PC only, in every install that listens outward."""
        result = {"changed": [], "needs_admin": [], "errors": []}
        for inst in self.installs:
            try:
                if gamecfg.set_local_only(inst.user_cfg):
                    result["changed"].append(inst.channel)
            except gamecfg.NeedsAdmin:
                if gamecfg.apply_elevated(inst.user_cfg, only="local-only"):
                    result["needs_admin"].append(inst.channel)
                else:
                    result["errors"].append(inst.channel + ": no permission")
            except Exception as e:
                result["errors"].append(f"{inst.channel}: {e}")
        if result["changed"] or result["needs_admin"]:
            self.needs_restart = True
        log.info("telemetry set to this PC only for %s", ", ".join(result["changed"] + result["needs_admin"]) or "no install")
        return result

    def clear_passphrase(self) -> None:
        pp.clear()
        self.passphrase = None
        if self.stream:
            self.stream.retry_now()
        log.info("telemetry passphrase removed")

    def passphrase_status(self) -> dict:
        """For the window: whether one is set and what the game said. Never the passphrase itself."""
        st = self.stream
        inst = self.current()
        cfg = gamecfg.passphrase_in(inst.user_cfg) if inst else None
        return {
            "set": bool(self.passphrase),
            "state": st.auth if st else None,          # None, "needed" or "rejected"
            "in_cfg": bool(cfg) and cfg == self.passphrase,   # the chosen install's user.cfg has it
        }

    # ---------------------------------------------------------------- linking

    def start_link(self) -> dict:
        try:
            # 0.48.0: with where the browser can show that it is on this PC, for Cockpit's sign-in.
            self.link = api.start_link(self.signin.for_link())
            self.link_error = None
            webbrowser.open(self.link["url"])
            threading.Thread(target=self._poll_link, name="link-poll", daemon=True).start()
        except api.ApiError as e:
            self.link_error = e.message
        return self.status()

    def _poll_link(self) -> None:
        link = self.link
        deadline = time.time() + (link or {}).get("expires_in", 600)
        while link and time.time() < deadline and not self._stop.is_set():
            try:
                r = api.poll_link(link["code"], link["poll_secret"])
                if r.get("status") == "linked" and r.get("token"):
                    api.save_token(r["token"])
                    with self.lock:
                        self.token, self.linked, self.link = r["token"], True, None
                    self.signin.key_arrived()
                    self.refresh_settings(force=True)
                    self.voice.wake()
                    self.ai.wake()
                    self._tell(self.on_linked)
                    return
            except api.ApiError as e:
                if e.status in (404, 410):
                    self.link_error, self.link = "The code expired. Start again.", None
                    return
            # Every two seconds, and at once when the browser has been here: the key is there then.
            if self.signin.came.wait(2):
                self.signin.came.clear()
        if self.link is link:
            self.link, self.link_error = None, "The code expired. Start again."

    @staticmethod
    def _tell(who) -> None:
        """Tells the window side; what goes wrong there must not stop the caller."""
        if who:
            try:
                who()
            except Exception:  # noqa: BLE001
                log.exception("cockpit")

    def cockpit_open(self) -> bool:
        """May the member open Cockpit? Their level on 7Net decides (/admin/menu, Live and party)."""
        return not isinstance(self.cockpit, dict) or self.cockpit.get("open") is not False

    def unlink(self) -> None:
        """The member pressed Unlink: 7Net stops accepting the key first, then it is forgotten here."""
        token = self.token
        error = None
        if token:
            try:
                api.unlink_device(token)
            except api.ApiError as e:
                # 401: 7Net already refuses this key, so there is nothing left to unlink there.
                if e.status != 401:
                    error = UNLINK_UNCONFIRMED
        self._forget_key()
        self.link_error = error

    def _forget_key(self) -> None:
        api.clear_token()
        with self.lock:
            self.token, self.linked, self.member, self.settings, self.cockpit = None, False, None, None, None
            self.sharing.forget()
        self.signin.reset()
        self.voice.wake()     # leaves every net at once
        self.ai.wake()
        self._tell(self.on_unlinked)

    def _lost_key(self, e: api.ApiError | None = None) -> None:
        """7Net refused the key: forget it and say why."""
        self._forget_key()
        self.link_error = lost_key_message(e)

    def key_refused(self, e: api.ApiError) -> None:
        """An answer to Cockpit's sign-in: only 7Net's own no makes Link forget the key."""
        if refused_key(e):
            self._lost_key(e)

    # ---------------------------------------------------------------- sharing

    def refresh_settings(self, force: bool = False) -> None:
        if not self.token:
            self.screen.set_enabled(False)
            return
        if not force and time.time() - self._last_settings < SETTINGS_EVERY:
            return
        self._last_settings = time.time()
        try:
            r = api.get_settings(self.token)
            self.member, self.settings = r.get("member"), r.get("settings")
            self.sharing.told(self.settings, r.get("sharing_paused"))
            self.cockpit = r["cockpit"] if isinstance(r.get("cockpit"), dict) else None
            self.signin.note(self.cockpit)
            self._apply_access(r.get("access"))
        except api.ApiError as e:
            if refused_key(e):
                self._lost_key(e)
        self._screen_by_share()

    # What the member's rank may use (7Net /admin/link), from the settings answer. 7Net refuses
    # the rest itself; here the window greys it out, and the two things that live only on this
    # PC (the Stream Deck feed, ship actions) are switched off.
    def may(self, feature: str) -> bool:
        a = self.access
        return True if not isinstance(a, dict) else a.get(feature) is not False

    def engineer(self) -> bool:
        """The member is an engineer: the role on 7Net, or named engineer of an event that is
        live now (7Net says which in the settings and in the party view)."""
        if isinstance(self.access, dict) and self.access.get("engineer") is True:
            return True
        for v in (self.deck.view, getattr(self, "_view", None)):
            if isinstance(v, dict) and v.get("engineer") is True:
                return True
        return False

    def _seated_own_seat(self) -> bool:
        """Sitting in a seat the game gives the ship's data for, and not as gunner or crew."""
        frame = self._peek_frame()
        return shipview.own_seat_has_ship(frame) and not shipview.seat_needs_engineer(frame)

    def ship_actions_ok(self) -> bool:
        """May the Stream Deck's ship actions be used right now? From the pilot's seat (or on
        foot): when the rank may. From any other seat it is someone else's ship to work, and
        that takes an engineer, and a pilot who has not switched crew control off (0.45.0).
        The seat is the one the game reports."""
        return self.ship_actions_why() is None

    def ship_actions_why(self) -> str | None:
        """Why ship actions may not be used right now, in words for the window and Cockpit, or None."""
        if not shipview.seat_needs_engineer(self._peek_frame()):
            return None if self.may("ship_actions") else "Not available for your rank"
        if not self.engineer():
            return "Not from this seat: pilot or engineer only"
        pilot = self.crew_control_off()
        return pilot + " has crew control off" if pilot else None

    def crew_control_off(self) -> str | None:
        """The pilot of the ship the member sits in as crew has switched "Let crew control my
        ship" off: their name (shipview.crew_control_off). From the freshest party view, the
        Stream Deck feed's or our own."""
        views = [(getattr(self.deck, "view", None), getattr(self.deck, "view_at", 0.0) or 0.0),
                 (getattr(self, "_view", None), getattr(self, "_view_at", 0.0) or 0.0)]
        views = [p for p in views if isinstance(p[0], dict)]
        if not views:
            return None
        view, at = max(views, key=lambda p: p[1])
        return shipview.crew_control_off(view, at)

    def crew_control(self) -> bool:
        """The member's own "Let crew control my ship" (Home → Ship control), as 7Net has it.
        On unless they switched it off; an older 7Net that does not know it says nothing: on."""
        return (self.settings or {}).get("crew_control") is not False

    def set_crew_control(self, on: bool) -> None:
        """The Ship control switch on Home. Saved on 7Net (telemetry_settings.crew_control), so the
        engineers' clients learn it from their party view."""
        self.crew_control_error = None
        if not self.token:
            self.crew_control_error = "Link this PC first"
            return
        try:
            r = api.patch_settings(self.token, {"crew_control": bool(on)})
            self.member, self.settings = r.get("member"), r.get("settings")
            if (self.settings or {}).get("crew_control") is None:
                self.crew_control_error = "7Net does not have this yet"
        except api.ApiError as e:
            if refused_key(e):
                self._lost_key(e)
            else:
                self.crew_control_error = "Could not save: " + (e.message or "7Net did not answer")

    def _apply_access(self, access) -> None:
        before = self.access
        self.access = access if isinstance(access, dict) else None
        if self.access == before:
            return
        self.tracker.share_position = self.prefs.get("exact_position") and self.may("exact_position")
        if not self.may("blueprints"):
            self.blueprints.set_enabled(False)
        elif isinstance(before, dict) and before.get("blueprints") is False:
            self.blueprints.set_enabled(self.prefs.get("blueprints"))
        if not self.may("deck_own"):
            self.deck.stop()
        elif self.prefs.get("deck_feed") and not self.deck.running:
            self.deck.start()
        try:
            self.callouts.sync(force=True)  # the list is empty for a rank without voice callouts
        except Exception:
            pass

    def _sync_locations(self, now: float) -> None:
        """Reports the location numbers this PC learnt and fetches 7Net's merged table: when
        the client starts, every half hour, and a minute after something new was learnt.
        Runs on its own thread, so a slow answer never delays an upload."""
        table = self.tracker.table
        if not self.token or self._locations_busy:
            return
        wait = LOCATIONS_NEW if table.unsent and self._locations_at else LOCATIONS_EVERY
        if self._locations_at and now - self._locations_at < wait:
            return
        self._locations_at = now
        self._locations_busy = True
        token, channel = self.token, self.channel

        def work() -> None:
            try:
                # 500 pairs a call; a PC that has been around sends the rest in the next rounds.
                for _ in range(5):
                    pairs = table.pending()
                    answer = api.sync_locations(token, table.sync_state(), pairs, channel)
                    table.mark_sent(pairs)
                    table.apply_shared(answer)
                    if not table.unsent:
                        break
            except api.ApiError as e:
                # An older 7Net without the route (404), or no connection: try again at the next round.
                if refused_key(e):
                    self._lost_key(e)
            except Exception as e:      # never let a sync problem reach the upload loop
                log(f"locations sync: {e!r}")
            finally:
                self._locations_busy = False

        threading.Thread(target=work, name="locations", daemon=True).start()

    def share_mode(self) -> str:
        """off, online or full: what the member shares with Org Command (7Net settings)."""
        return sharing.mode_in(self.settings) or self.sharing.mode or "online"

    def position_state(self) -> str:
        """Why the exact position is there or not, for Cockpit's map (0.63.0): ok, or what stands in the way first.
        telemetry (off or paused), ship_health (Online only), rank, switch (Position is off), no_reader, not_in_front,
        no_text (r_displayinfo is not on the screen), unread (it is, and no position can be read from it just now)."""
        if self.sharing.stopped() or self.share_mode() == "off":
            return "telemetry"
        if self.share_mode() != "full":
            return "ship_health"
        if not self.may("exact_position"):
            return "rank"
        if not self.prefs.get("exact_position"):
            return "switch"
        status = self.screen.status
        if status in ("unavailable", "error"):
            return "no_reader"
        if self.tracker.screen_pos or self.tracker.screen_space:
            return "ok"
        return {"no_text": "no_text", "reading": "unread"}.get(status, "not_in_front")

    def _screen_by_share(self) -> None:
        # The screen is read only while the member shares Full with Org Command.
        self.screen.set_enabled(bool(self.token) and self.share_mode() == "full")
        self._blackbox_by_share()

    def set_share(self, patch: dict) -> dict:
        self.share_error = None
        if self.token:
            # Off counts from the press, not from 7Net's answer.
            self.sharing.turning_off = patch.get("share_mode") == "off"
            try:
                body = {k: bool(v) for k, v in patch.items() if k == "share_org"}
                if patch.get("share_mode") in ("off", "online", "full"):
                    body["share_mode"] = patch["share_mode"]
                r = api.patch_settings(self.token, body)
                self.member, self.settings = r.get("member"), r.get("settings")
                self.sharing.told(self.settings, r.get("sharing_paused"))
                self.prefs.set("off_told", True)     # they chose here, where it says what Off does
                self._screen_by_share()
            except api.ApiError as e:
                if refused_key(e):
                    self._lost_key(e)
                else:
                    self.share_error = "Not saved: " + (e.message or "7Net did not answer")
            finally:
                self.sharing.turning_off = False
        return self.status()

    # ---------------------------------------------------------------- upload loop

    def _cfg_ok(self, channel: str) -> bool | None:
        c = self.cfg_state.get(channel)
        return None if c is None else not c.get("missing")

    def run(self) -> None:
        self._callout_thread.start()
        self.scan()
        self.game.start()
        self.ensure_stream()
        self.refresh_settings(force=True)
        if self.prefs.get("deck_feed") and self.may("deck_own"):
            self.deck.start()
        self.voice.start()
        self.comms.start()
        threading.Thread(target=self._going_live, name="going-live", daemon=True).start()
        last_sent_frame_at = 0.0
        last_sent_json = ""
        last_loc_json = ""
        last_loc_sent = 0.0
        last_held: str | None = None  # why no telemetry was let out in the round before
        last_why: str | None = None   # the reason 7Net last got with a place-only upload
        last_try = 0.0
        backoff_until = 0.0
        last_scan = time.time()
        while not self._stop.is_set():
            if self._stop.wait(TICK):
                break       # stopped while waiting: no last round (it would scan, ask 7Net for the settings and upload once more)
            now = time.time()
            if now - last_scan > 20:
                self.scan()
                self.ensure_stream()
                last_scan = time.time()
            self.refresh_settings()
            self.updates.tick()
            self._sync_locations(now)
            self._watch_game(now)
            if not self.token or now < backoff_until or now - last_try < MIN_GAP:
                continue
            connected = bool(self.stream and self.stream.connected)
            # Place only (0.10.2): the game runs but sends no telemetry (switched off, a build
            # without it, or its definitions could not be read from the exe). What Game.log and
            # the screen give is sent all the same, with no frame: the member is online on 7Net
            # with a place, and ship, seat and health stay empty. Nothing is sent once the game
            # is closed, so nobody stays online after quitting.
            place_only = not connected and self._game_running(now)
            self.place_only = place_only
            self.tele_why = self._tele_reason(now) if place_only else None
            # Sharing Off, stopped for everyone, or not known yet (sharing.py, 0.57.0): the same upload
            # as without telemetry, and what the game sent meanwhile is thrown away, so nothing of it
            # goes later either. What the member sees on this PC is not made from these uploads.
            held = self.sharing.held()
            if held and self.stream:
                self.stream.take()
            if held != last_held:
                last_held, last_sent_json, last_sent_frame_at = held, "", 0.0
            no_frame = place_only or bool(held)
            why = self.sharing.stopped() or self.tele_why or held
            if not (connected or place_only) and not self.stream:
                continue
            new_frame, has_events = self.stream.pending(last_sent_frame_at) if self.stream and not no_frame else (False, False)
            heartbeat = (connected or place_only) and now - self.last_upload >= HEARTBEAT
            # The place from Game.log: sent when it changed (or cleared), and once a minute.
            loc = self.tracker.snapshot()
            state = self.steady.feed(situation.state_of(self._peek_frame()), now) if connected else None
            if loc and held:
                loc = sharing.place_only(loc)
            elif loc:
                loc["state"] = state
            if loc:
                # The contract card (0.34.0): only the member sees it on 7Net.
                loc["contract"] = self.contract_card(telemetry=not held)
                # The loadout (0.43.0): class names per slot and pocket counts, only the member sees it.
                loc["loadout"] = self.loadout_card()
            loc_json = json.dumps(loc, sort_keys=True) if loc else ""
            loc_due = (connected or place_only) and (loc_json != last_loc_json or (bool(loc) and now - last_loc_sent >= LOC_REFRESH))
            why_due = (connected or place_only) and no_frame and why != last_why     # a new reason goes out at once, not with the next heartbeat
            if not (new_frame or has_events or heartbeat or loc_due or why_due):
                continue
            if no_frame:
                # Never the last frame the stream held: it is from before the telemetry stopped.
                frame, at, events = None, 0.0, []
            else:
                frame, at, events = self.stream.take()
                frame = for_upload(frame, self.share_mode(), bool(self.tracker.share_position))
            # The game sends ~17 frames a second; upload only when the content changed.
            frame_json = comparable(frame)
            if frame_json == last_sent_json and not events and not heartbeat and not loc_due and not why_due:
                last_sent_frame_at = at
                continue
            last_try = now
            t0 = time.time()
            try:
                if frame is not None and self.sharing.held():
                    continue            # Off was pressed while this one was made ready
                extra = {"why": why} if why else {}     # only with a reason: frames never carry one
                if loc_due:
                    api.ingest(self.token, frame, events, location=aged(loc, time.time()), **extra)
                    last_loc_json, last_loc_sent = loc_json, time.time()
                else:
                    api.ingest(self.token, frame, events, **extra)
                last_why = why
                t1 = time.time()
                self.delay_wait = _smooth(self.delay_wait, max(0.0, t0 - at)) if at else self.delay_wait
                self.delay_upload = _smooth(self.delay_upload, t1 - t0)
                self.last_upload, self.upload_error = time.time(), None
                self.uploads += 1
                if not no_frame:
                    last_sent_frame_at, last_sent_json = at, frame_json
            except api.ApiError as e:
                self.upload_error = e.message
                if refused_key(e):
                    self._lost_key(e)
                elif e.status in (429, 503):
                    backoff_until = time.time() + 2.0
                elif e.status in (401, 403):
                    # Not a member right now, or a 401 that did not come from 7Net: keep the key, try again in a minute.
                    backoff_until = time.time() + 60.0

    def traffic_rate(self) -> dict:
        """KB/s to and from 7Net over the last ~10 s."""
        now = time.time()
        if not self._traffic or now - self._traffic[-1][0] >= 1:
            self._traffic.append((now, api.traffic["out"], api.traffic["in"]))
        old = next((t for t in self._traffic if now - t[0] <= 10), self._traffic[0])
        span = max(1.0, now - old[0])
        return {"up": round((api.traffic["out"] - old[1]) / span / 1024, 1),
                "down": round((api.traffic["in"] - old[2]) / span / 1024, 1)}

    def stop(self) -> None:
        self._stop.set()
        if self.stream:
            self.stream.stop()
        if self.gamelog:
            self.gamelog.stop()
        self.screen.stop()
        self.blueprints.stop()
        self.logevents.stop()
        self.kills.stop()
        self.blackbox.stop()
        self.mining.stop()
        self.deck.stop()
        self.callouts.stop()
        self.voice.stop()
        self.comms.stop()
        self.chats.stop()
        self.dispatch.stop()
        self.ai.stop()
        self.game.stop()

    # ---------------------------------------------------------------- status for the window

    def _game_running(self, now: float) -> bool:
        """Whether the game of the chosen channel runs right now. Read from the list of
        processes at most every RUNNING_EVERY seconds."""
        if now - self._running_at >= RUNNING_EVERY:
            self._running_at = now
            try:
                inst = self.current()
                self._running = bool(inst) and any(_same_folder(f, inst.folder) for f in detect.recent_game_folders())
            except Exception:  # noqa: BLE001
                self._running = False
        return self._running

    def _tele_reason(self, now: float) -> str | None:
        """Why the chosen channel's running game sends no telemetry (telereason.py), or None."""
        inst = self.current()
        if inst is None or (self.stream and self.stream.connected):
            return None
        cfg = self.cfg_state.get(self.channel or "", {})
        started, game_env = self._tele_watch.process(inst.folder, now)
        facts = telereason.Facts(
            connected=False, game_running=self._game_running(now), cfg_ok=not cfg.get("missing"),
            env_ok=self.env_ok, passphrase=self.stream.auth if self.stream else None,
            proto_error=bool(self.proto_error), game_started=started,
            cfg_written=telereason.cfg_written(inst.user_cfg), game_env=game_env,
            stream_error=self.stream.error if self.stream else None)
        return telereason.reason(facts, now)

    def _peek_frame(self) -> dict | None:
        """The latest telemetry frame, without draining the game events."""
        return self.stream.peek() if self.stream else None

    def _situation(self, frame: dict | None) -> str | None:
        """Place (Game.log) + state (telemetry) as one line for the window."""
        snap = self.tracker.snapshot()
        if not snap:
            return None
        place = self.tracker.places.by_id.get(snap["place_id"]) or {}
        name = place.get("name")
        if name and place.get("station"):
            name = f"{name} · {place['station']}"
        return situation.describe(self.steady.state, snap["confidence"], name, situation.altitude_of(frame))

    def status(self) -> dict:
        with self.lock:
            inst = self.current()
            cfg = self.cfg_state.get(self.channel or "", {})
            frame = self._peek_frame()
            st = {
                "version": __version__,
                "update": self.updates.status(),
                "channels_known": detect.CHANNELS,
                "prefs": self.prefs.as_dict(),
                "traffic": self.traffic_rate(),
                "delay": {"wait": _r3(self.delay_wait), "upload": _r3(self.delay_upload)},
                "can_autostart": can_autostart(),
                "platform": sys.platform,
                "update_checked_ago": round(time.time() - self.updates.checked_at) if self.updates.checked_at else None,
                "installs": [i.as_dict() for i in self.installs],
                "channel": self.channel,
                "game_found": inst is not None,
                "cfg_ok": inst is not None and not cfg.get("missing"),
                "cfg_missing": list((cfg.get("missing") or {}).keys()),
                "env_ok": self.env_ok,            # None: not Windows and the game is not running to check
                "env_manual": gamecfg.env_manual(),
                "env_howto": gamecfg.ENV_HOWTO if gamecfg.env_manual() else None,
                "platform": "windows" if detect.IS_WINDOWS else sys.platform,
                "needs_restart": self.needs_restart,
                "proto_error": self.proto_error,
                "game_connected": bool(self.stream and self.stream.connected),
                "place_only": self.place_only,
                "tele_why": self.tele_why,
                "fps": round(self.stream.fps, 1) if self.stream else 0,
                "port": self.stream.port if self.stream else gamecfg.DEFAULT_PORT,
                "stream_error": self.stream.error if self.stream else None,
                "passphrase": self.passphrase_status(),
                "profile": self.profile_status(),
                # Installs where the game takes telemetry connections from the whole network (0.38.1).
                "external": self.external_installs(),
                # Installs on Link's old port 50051 that need Windows' permission to change (0.46.1).
                "old_port": self.old_port_installs(),
                "linked": self.linked,
                "link": {"code": self.link["code"], "url": self.link["url"]} if self.link else None,
                "link_error": self.link_error,
                "member": self.member,
                "settings": self.settings,
                # Sharing (0.57.0): stopped by the member ("private") or for everyone ("paused"), else None.
                "sharing_stopped": self.sharing.stopped(),
                "sharing_paused": self.sharing.paused,
                "share_error": self.share_error,
                "telemetry": sharing.shown(self.sharing, self.linked, self.may("share_full")),     # the row on Home (0.62.0)
                "last_upload_ago": round(time.time() - self.last_upload, 1) if self.last_upload else None,
                "upload_error": self.upload_error,
                "now": _summary(frame),
                "where": self.tracker.describe(),
                "screen": self.screen.status,
                "screen_report": self.screen.report(),   # for Settings → Game → Test screen reading; never uploaded
                "situation": self._situation(frame),
                "gamelog_error": self.gamelog.error if self.gamelog else None,
                "blueprints": {**self.blueprints.status(), "live_found": self._live_folder() is not None},
                "deck": self.deck.status(),
                "callouts": self.callouts.status(),
                "assist": self.assist.status(),
                "dropout": self.dropout.status(),
                "kills": {"key": self.voice.game_keys().get(KILL_KEY)},
                "bindings": self.bindings_status(),
                "voice": self.voice.status(),
                "chats": self.chats.status(),
                "ai": self.ai.status(),
                "dispatch": self.dispatch.status(),
                "blackbox": self.blackbox.status(),
                "game": self.game.status(),
                "logevents": {**self.logevents.status(), "live_found": self._live_folder() is not None},
                "access": self.access,
                "engineer": self.engineer(),
                "ship_actions_ok": self.ship_actions_ok(),
                "ship_actions_why": self.ship_actions_why(),
                # Home → Ship control (0.45.0): the member's own "Let crew control my ship".
                "crew_control": {"on": self.crew_control(), "error": getattr(self, "crew_control_error", None)},
                "ship_actions_cfg": bool(inst) and gamecfg.actions_on(inst.user_cfg),
            }
            # The pills are worked out here once, for the main window and Cockpit alike.
            st["pills"] = self._pills = pills_of(st)
            # Who talks now, for the top row of the main window (0.37.0).
            if not hasattr(self, "_talkers"):
                self._talkers = Talkers()
            st["talkers"] = self._talkers.update(st.get("voice") or {}, time.time())
            self._pills_at = time.time()
            return st

    def pills(self) -> list:
        """The status pills for Cockpit; read again when older than two seconds."""
        if time.time() - getattr(self, "_pills_at", 0) > 2:
            self.status()
        return self._pills
