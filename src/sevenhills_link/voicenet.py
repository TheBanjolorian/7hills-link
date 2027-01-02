"""Voice nets: which nets to be in, the member's choices, and the voice engine process.

7Net decides who is in which net (www.7hills.space/api/voice/nets): Org, the party, the
event squad, the event's Command, each squadron and Squadron Leads. Every 20 seconds this
asks for the list, and at once when 7Net says that the member's party changed (0.51.0,
commsrelay.py); for a net that is new, or whose key version or talk right changed, it
asks 7Net for a token and the net's end-to-end key and tells the engine to join. A net
that is no longer listed is left at once.

Going live (0.31.0): voice starts off; whether it comes on by itself is the member's choice, kept
as "on_start" (when Link starts) and "with_game" (when Star Citizen starts, if voice is off then).
Neither does anything on Do not disturb (core.py checks the status first).

The member's choices are kept in voice.json: voice on or off, microphone and headphones,
noise suppression, radio click, release delay, the Voices level, per net on/off (Org,
Squadron Leads and squadrons) and volume, and a talk button per net. Talk buttons for the
party, the event squad and Command are kept by kind, so the same button works in the
next party or event; the others by net.

The engine (voiceengine.py) is a second copy of the client started with --voice-engine:
it keeps the rooms, the microphone, the headphones and the talk buttons. It runs while
voice is on and this PC is linked. Nothing is sent unless a talk button is held.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import importlib.util
import json
import math
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import api
from .log import log
from .paths import data_dir

POLL_S = 20.0
NETS_GAP_S = 2.0            # told that a party changed: at most one look every two seconds (7Net takes six in ten)
RETRY_S = 6.0
TOKEN_REFRESH_S = 8 * 60    # a fresh token before the 10-minute one runs out, for a reconnect
BY_KIND = ("party", "event_squad", "command", "ship")

DEFAULTS = {
    # "click": your own blips when you start and stop sending; "rx_click" (0.30.2): the click
    # when someone else starts and stops. One switch for both before 0.30.2.
    "on": True, "input": None, "output": None, "noise": True, "click": True, "rx_click": True, "release_ms": 150,
    "voices": 0.85, "off": {}, "volume": {}, "bind": {}, "pan": {},
    # Send bindings: id -> the profile ids one talk button sends to (bind key "send:<id>").
    "sends": {},
    # The active channel (0.22.0): the bind_key of the net "Talk on active channel" talks in, and from
    # 0.51.0 in no other. None: nothing picked yet.
    "active": None,
    # The active channel's name is said when it changes (0.22.1): a tick of its own.
    "say_names": True,
    # 0.22.2: the active channel can be switched off as a whole, and the talk in whichever net is
    # active can be heard in an ear of its own ("left", "right", "both"; None: the net's own ear).
    "active_on": True, "active_pan": None,
    # 0.29.0: nets that are off until you choose to listen (the ship's sections), by bind_key.
    "listen": {},
    # 0.39.6: nets muted for you alone, by net id: you stay in the net and can talk there, but
    # hear nobody in it until you unmute it. By id, so muting one party never mutes the next.
    "silenced": {},
    # 0.55.0: a talk button held on Live › Chat on 7hills.space may open the microphone here (commsrelay.py).
    "page_talk": True,
    # 0.29.0: a five-digit PIN per net, by bind_key (the ship's sections, event squads). Only
    # members on the same PIN hear each other. It is kept on this PC and never sent anywhere.
    "pin": {},
    # 0.31.0, Settings → Going live: join voice when Link starts (None: not chosen yet, taken from
    # how voice was left before 0.31), and join when Star Citizen starts if voice is off then.
    "on_start": None, "with_game": True,
}

# The sections of a ship, as 7Net names them (lib/voice-nets.mjs SHIP_SECTIONS).
SHIP_SECTIONS = (("gunnery", "Gunnery"), ("engineering", "Engineering"), ("flight_deck", "Flight deck"), ("leaders", "Leaders"))

PIN_DEFAULT = "00000"       # nobody typed a PIN: the net's key from 7Net as it is


def clean_pin(pin) -> str | None:
    """Five digits, or None."""
    s = str(pin if pin is not None else "").strip()
    return s if re.fullmatch(r"[0-9]{5}", s) else None


def pin_key(key_b64: str, pin: str) -> str:
    """The net's end-to-end key with the PIN mixed in (HMAC-SHA256 of the key with the PIN).
    00000 leaves the key as 7Net gave it, so a net nobody put a PIN on works as before, also
    with an older client and the phone page."""
    if pin == PIN_DEFAULT:
        return key_b64
    raw = base64.b64decode(key_b64)
    return base64.b64encode(hmac.new(raw, b"7hills-pin|" + pin.encode(), hashlib.sha256).digest()).decode()


def bind_key(net: dict) -> str:
    """Where a net's talk button and volume are kept: by kind for nets that come and go.
    The inbox (type direct) is kept by kind too; nobody talks in it."""
    if net.get("section"):
        return "ship:" + str(net["section"])      # a section of whichever ship you are in (0.29.0)
    return net["type"] if net.get("type") in BY_KIND + ("direct",) else net["id"]


SEND = "send:"              # bind key prefix for a send binding: one button, one or more people
PEOPLE_S = 60               # the People list again after a minute
PEOPLE_SEEN_S = 20          # while somebody looks at it, in Link's window or in Cockpit (0.55.0)
CALLER_KEEP_S = 10 * 60     # "Last from …" on the Direct row for ten minutes
MAX_TARGETS = 10            # direct sends at once
DECK_HOLD_S = 2.5           # a Stream Deck talk key is repeated every second; let go when it stops
# Cockpit's talk panel (0.54.0, Chat on www.7hills.space/edge): a button to hold for every channel, player and all
# squads. Its presses are repeated every second too and are held beside the Stream Deck's keys, under names of
# their own. While the panel is open it asks for the players every ten seconds; PANEL_S after the last time it
# counts as closed, and what was joined for it alone is left.
PAGE = "page|"
PANEL_S = 30.0
REFUSED_S = 1.5             # how long the page is told that a talk button was pressed while comms are muted
# The active channel (0.22.0, asked for by Zedian): three buttons of their own, on top of the talk
# button each net can have. Talk talks in whichever net is active; Next and Previous step through
# the nets you have on and may talk in. Kept in "bind" like every other button.
ACTIVE_TALK, ACTIVE_NEXT, ACTIVE_PREV = "active:talk", "active:next", "active:prev"
ACTIVE_LABELS = {ACTIVE_TALK: "Talk on active channel", ACTIVE_NEXT: "Next channel", ACTIVE_PREV: "Previous channel"}
# The talk key for the 7Net AI (0.23.0, aivoice.py): held while asking. Kept in "bind" like the others,
# so it cannot be the same button as a net's.
AI_TALK = "ai:talk"
# All squads (0.24.0): the lead and co-hosts of an event send to every squad of it with one button.
# Sending only; 7Net lists the event in "event_all" (running or next event first) and gives a
# send-only token for each squad room the member is not in. One button, kept across events.
EVENT_ALL = "event:all"
# The Stream Deck's Active talk key (0.25.0): talks in whichever net is active, as the bound
# "Talk on active channel" button does. The net is kept for the whole press (deck_ptt).
DECK_ACTIVE = "active"
# Comms keys (0.30.0): Mute comms is a toggle and silence both ways (0.30.2): nothing you say is
# sent (no talk button, active channel, All squads or Stream Deck key sends) and nothing others say
# is heard (every net, and their radio clicks). Callouts, the 7Net AI and channel names keep
# playing. Comms - and Comms + move the Voices level 10 at a time. Kept in "bind" like every other
# button. Link always starts unmuted.
COMMS_MUTE, COMMS_DOWN, COMMS_UP = "comms:mute", "comms:down", "comms:up"
# The VC channel of Talk (0.64.0). The member is in it with Cockpit or the browser, which has the microphone and the
# sound there; Link never joins it. 7Net says which one it is ("vc" beside the nets), and here it is one more stop for
# Next and Previous, with its name spoken. Held with it active, the talk key is told to Cockpit's windows and, through
# 7Net, to the browser (on_vc), again every second while it is held: whoever has the voice opens the microphone and
# lets go by itself when the word stops. COMMS_MODE changes between voice activation and push to talk there.
VC = "vc"
VC_REPEAT_S = 1.0
VC_MODE_KEEP_S = 6.0        # a list of nets that was asked for before the key was pressed does not change it back
VC_SAY_S = 5.0              # a name that comes later than this after the channel changed is not said any more
VC_NAMES = 30               # names of VC channels kept on this PC: those members make themselves come and go
COMMS_MODE = "comms:mode"
COMMS_LABELS = {COMMS_MUTE: "Mute comms", COMMS_DOWN: "Comms -", COMMS_UP: "Comms +", COMMS_MODE: "Voice activation / Push to talk"}
COMMS_ACTIONS = {"mute": COMMS_MUTE, "comms_down": COMMS_DOWN, "comms_up": COMMS_UP, "mode": COMMS_MODE}
# A key or stick button for one of the member's game bindings (bindings.py, 0.39.0): "game:<id>".
# Learned and read like the AI talk key: the engine reports it going down and up.
GAME = "game:"
VOICES_STEP = 0.10
VOICES_MAX = 1.5
# The spoken "Comms muted" / "Comms unmuted" (7Net lib/voice-name-rules.mjs NET_NAMES), in the ship
# voice of the callouts. Asked for once per start; until it is here a short tone plays instead.
MUTE_SOUNDS = ("comms_muted", "comms_unmuted")
MODE_SOUNDS = {"ptt": "mode_ptt", "open": "mode_open"}      # "Push to talk", "Voice activation" (0.64.0)
NAME_RETRY_S = 600          # a channel name 7Net had no sound for is asked for again after ten minutes
TO = "to:"                   # a Stream Deck talk to one person, without a send binding: "to:<profile id>"
AUTO_NOTE_S = 15 * 60        # the "voice came on because…" hint on Home stays this long (0.31.0)
ADHOC_S = 120.0             # a person picked on the Stream Deck stays joined this long after the last use


def available() -> bool:
    """The voice packages are in this build (not in the Linux test setup without them)."""
    return all(importlib.util.find_spec(m) is not None for m in ("livekit", "sounddevice", "numpy"))


class VoiceNets:
    def __init__(self, token=lambda: None, folder: Path | None = None, on_refused=None, on_active=None) -> None:
        self._token = token
        self._on_refused = on_refused
        self.on_ai_key = None              # called with True/False when the AI talk key goes down/up
        self.on_game_key = None            # called with a binding's id and True/False (bindings.py)
        self._on_active = on_active        # called with the net when Next or Previous steps to it
        self.path = (folder or data_dir()) / "voice.json"
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}
        if not isinstance(stored, dict):
            stored = {}
        # A copy of the defaults: the dicts in DEFAULTS must never be filled by one member's choices.
        self.p = json.loads(json.dumps({k: stored.get(k, v) for k, v in DEFAULTS.items()}))
        for k in ("off", "volume", "bind", "pan", "sends", "listen", "pin", "silenced"):
            if not isinstance(self.p[k], dict):
                self.p[k] = {}
        # 0.31.0: "on" is this run only. Whether voice comes on by itself when Link starts is
        # "on_start", taken once from how voice was left; core.py switches it on after it has
        # checked the status (never on Do not disturb).
        if not isinstance(self.p["on_start"], bool):
            self.p["on_start"] = stored.get("on", True) is not False
        self.p["with_game"] = self.p["with_game"] is not False
        self.p["on"] = False
        # Why voice last came on or stayed off by itself, for the hint on Home (0.31.0):
        # {"why": "start" | "game" | "dnd_start" | "dnd_game", "at": time}
        self.auto_note: dict | None = None
        # 0.30.2: Radio sounds became two switches; whoever had it off has both off.
        if "rx_click" not in stored and stored.get("click") is False:
            self.p["rx_click"] = False
        # 0.17.2 kept one person's button as "person:<id>": now a send binding of one.
        for k in [k for k in self.p["bind"] if k.startswith("person:")]:
            sid = secrets.token_hex(4)
            self.p["sends"][sid] = [k.split(":", 1)[1]]
            self.p["bind"][SEND + sid] = self.p["bind"].pop(k)
        self.p["bind"].pop("direct", None)      # Direct is no talk button any more (0.18.0)
        if not isinstance(self.p["active"], str):
            self.p["active"] = None
        self.p["say_names"] = self.p["say_names"] is not False
        self.p["active_on"] = self.p["active_on"] is not False
        if self.p["active_pan"] not in ("left", "right", "both"):
            self.p["active_pan"] = None
        # Spoken channel names from 7Net, kept on this PC: one WAV per name.
        self.names_dir = (folder or data_dir()) / "voice-names"
        self._name_tried: dict[str, float] = {}
        self._name_busy: set[str] = set()
        self.nets: list[dict] = []
        self.server: dict = {"enabled": False, "reason": None, "url": None}
        self.error: str | None = None
        self.engine: dict = {}
        self._who: dict[tuple[str, str], str] = {}          # (net, sealed identity) -> name, from 7Net
        self._who_tried: dict[tuple[str, str], float] = {}
        self.learning: str | None = None
        self.learn_error: str | None = None
        # A button that was pressed for one thing but already belongs to another (0.23.0): kept
        # until the member says whether it moves. {"key", "binding", "other"}
        self.clash: dict | None = None
        self.hear_self = False
        self.deaf = False
        # Who or what last muted, unmuted or moved the comms level, and when (0.30.0): shown on
        # 7hills.space/live. Kept for this run only, like the mute itself.
        self.comms_log: list[dict] = []
        self._vc_say: str | None = None    # the VC channel's name to say as soon as it is on this PC
        self.on_comms = None               # called with no arguments after a mute or level change
        # The VC channel (0.64.0): {room, label, say, can_talk, ptt} from 7Net, or None.
        self.vc: dict | None = None
        self.on_vc = None                  # called with {down, mode, n} when the talk key or the way to talk there changes
        self._vc_by: set[str] = set()      # the buttons held for it now: "key" or a key of _deck
        self._vc_mode: tuple[str | None, int] = (None, 0)      # what COMMS_MODE chose last, and when (ms)
        self._vc_beat: threading.Thread | None = None
        self._muted_press_at = 0.0         # a talk button pressed while muted, when (0.30.2)
        self._mute_fetched = False
        self._joined: dict[str, tuple] = {}      # net id -> (version, can_talk, token time)
        # Nothing picked as active, and the net the button talked in by itself has closed (0.51.0): that
        # net's bind_key, and those of the nets that were open beside it. For this run only.
        self._active_left: tuple[str, set[str]] | None = None
        # Direct sends and own groups (7Net migration 193)
        self.people: dict = {"me": None, "dnd": False, "people": [], "groups": []}
        self.people_error: str | None = None
        self._people_at = 0.0
        self.direct: dict = {"can_send": False, "dnd": False}
        self.ticked: list[str] = []               # profile ids picked in People, for Add to bindings
        self.last_caller: dict | None = None      # {id, name, at}
        self.send_errors: dict[str, str] = {}     # profile id -> why a send room was refused
        self.event_all: list[dict] = []           # All squads: the events 7Net lists for this member
        self.event_errors: dict[str, str] = {}    # squad room -> why its send-only place was refused
        self._join_at: dict[str, float] = {}
        # Stream Deck talk keys held now: net id -> (engine rooms pressed, last repeat).
        self._deck: dict[str, tuple[list[str], float]] = {}
        self._deck_watch: threading.Thread | None = None
        self._people_seen = 0.0                   # when Link's own window last showed the People list
        self._panel_at = 0.0                      # when Cockpit's talk panel last asked for the players
        # People picked on the Stream Deck's Talk to… (no send binding): profile id -> until when
        # their inbox stays joined, so a press talks at once.
        self.adhoc: dict[str, float] = {}
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._nets_at = 0.0                       # when 7Net was asked for the nets last
        self._nets_timer: threading.Timer | None = None
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="voice-nets", daemon=True)

    # ------------------------------------------------------------ choices

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.p), encoding="utf-8")
        except OSError:
            pass

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._stop_engine()

    def wake(self) -> None:
        self._wake.set()

    def nets_changed(self) -> None:
        """7Net says that the member's party changed (0.51.0, commsrelay.py): ask for the nets now and
        not at the next look. People leave a party in a bunch, so words that come close together
        make one look."""
        with self._lock:
            wait = min(NETS_GAP_S, self._nets_at + NETS_GAP_S - time.time())
            if wait <= 0:
                self._wake.set()
            elif not self._nets_timer or not self._nets_timer.is_alive():
                self._nets_timer = threading.Timer(wait, self._wake.set)
                self._nets_timer.daemon = True
                self._nets_timer.start()

    def set_on(self, on: bool) -> None:
        with self._lock:
            self.p["on"] = bool(on)
            self.auto_note = None
            self._save()
        self._wake.set()

    def auto_on(self, why: str) -> bool:
        """Going live (0.31.0): voice on by itself, because Link or the game started ("start" or
        "game"). Nothing happens if it is on already. Answers whether it switched on."""
        with self._lock:
            if self.p["on"]:
                return False
            self.p["on"] = True
            self.auto_note = {"why": why, "at": time.time()}
            self._save()
        self._wake.set()
        log.info("voice: on by itself (%s)", why)
        return True

    def note_dnd(self, why: str) -> None:
        """Voice would have come on by itself, but the status is Do not disturb: say so on Home."""
        with self._lock:
            if not self.p["on"]:
                self.auto_note = {"why": why, "at": time.time()}

    def set_net(self, net_id: str, on: bool | None = None, volume: float | None = None,
                pan: str | None = None) -> None:
        """pan: which earcup the net plays in, "left", "right" or "both" (kept per bind_key like volume)."""
        with self._lock:
            net = self._find(net_id)
            if on is not None and net and net.get("opt_in"):
                # A section of the ship: off until you choose to listen, kept for the next ship too.
                if on:
                    self.p["listen"][bind_key(net)] = True
                else:
                    self.p["listen"].pop(bind_key(net), None)
            elif on is not None and net and net.get("optional"):
                if on:
                    self.p["off"].pop(net_id, None)
                else:
                    self.p["off"][net_id] = True
            key = bind_key(net) if net else net_id
            if volume is not None:
                self.p["volume"][key] = max(0.0, min(1.5, float(volume)))
            if pan is not None:
                if pan in ("left", "right"):
                    self.p["pan"][key] = pan
                else:
                    self.p["pan"].pop(key, None)
            if volume is not None or pan is not None:
                self._send({"op": "volume", "net": net_id, "volume": self._vol(net) if net else self.p["volume"].get(key, 1.0),
                            "pan": self._ear(net) if net else self.p["pan"].get(key, "both")})
            self._save()
        self._wake.set()

    # ------------------------------------------------------------ mute one net (0.39.6)

    def _vol(self, n: dict) -> float:
        """What the engine plays this net at: its own volume, or nothing while it is muted for you."""
        if self.p["silenced"].get(n["id"]):
            return 0.0
        return self.p["volume"].get(bind_key(n), 1.0)

    def set_silenced(self, net_id: str, on: bool | None = None, source: str = "Link") -> bool | None:
        """Mute one net for you alone, or hear it again (on None: the other way round). You stay
        in the net and your talk button there still sends. Kept until you unmute it. A tick plays,
        and the Comms card on 7Net says which net and from where. None: no such net."""
        with self._lock:
            net = self._find(net_id)
            if not net or net.get("type") == "direct":
                return None
            was = bool(self.p["silenced"].get(net_id))
            now = (not was) if on is None else bool(on)
            if now:
                self.p["silenced"][net_id] = True
            else:
                self.p["silenced"].pop(net_id, None)
            self._send({"op": "volume", "net": net_id, "volume": self._vol(net), "pan": self._ear(net)})
            self._save()
        if now != was:
            self._send({"op": "tone", "kind": "mute" if now else "unmute"})
            self._note_comms(("Muted " if now else "Unmuted ") + str(net.get("label") or "channel"), source)
        return now

    def set_option(self, key: str, value) -> None:
        with self._lock:
            if key in ("input", "output"):
                self.p[key] = str(value) if value else None
            elif key in ("noise", "click", "rx_click", "on_start", "with_game", "page_talk"):
                self.p[key] = bool(value)
            elif key == "release_ms":
                self.p[key] = int(max(0, min(1000, float(value))))
            elif key == "voices":
                self.p[key] = max(0.0, min(1.5, float(value)))
            elif key == "hear_self":
                self.hear_self = bool(value)
            elif key == "deafen":
                pass                        # the Mute comms buttons in the window: below, outside the lock
            else:
                return
            if key not in ("hear_self", "deafen"):
                self._save()
            if key != "deafen":
                self._send_config()
        if key == "deafen":
            self.set_mute(bool(value), "Link")

    # ------------------------------------------------------------ comms keys (0.30.0)

    def _note_comms(self, text: str, source: str) -> None:
        with self._lock:
            self.comms_log.insert(0, {"at": time.time(), "text": text, "from": source})
            del self.comms_log[6:]
        if self.on_comms:
            try:
                self.on_comms()
            except Exception:  # noqa: BLE001
                log.exception("comms change")

    def set_mute(self, on: bool, source: str = "Link") -> bool:
        """Mute comms on or off (0.30.2: both ways): nothing you say is sent and nothing others
        say is heard (every net and their radio clicks). Callouts, the AI and channel names keep
        playing. Said aloud ("Comms muted" / "Comms unmuted") when it changes."""
        with self._lock:
            changed = self.deaf != bool(on)
            self.deaf = bool(on)
        if self.deaf:
            self._vc_release()               # silence both ways: the VC channel hears no talk key either
        self._send({"op": "deafen", "on": self.deaf})
        if changed:
            self._mute_sound(self.deaf)
            self._note_comms("Muted" if self.deaf else "Unmuted", source)
        return self.deaf

    def toggle_mute(self, source: str = "Link") -> bool:
        return self.set_mute(not self.deaf, source)

    def step_voices(self, step: int, source: str = "Link") -> float:
        """Comms - (step -1) and Comms + (+1): the Voices level 10 at a time, 0 to 150. A tick plays,
        higher the louder; at either end it ticks twice."""
        with self._lock:
            was = float(self.p["voices"])
            # To the next step in that direction: 85 goes up to 90 and down to 80.
            steps = math.floor(was / VOICES_STEP + 1e-6) + 1 if step > 0 else math.ceil(was / VOICES_STEP - 1e-6) - 1
            now = round(max(0.0, min(VOICES_MAX, steps * VOICES_STEP)), 2)
            self.p["voices"] = now
            self._save()
            self._send_config()
        self._send({"op": "tone", "kind": "level", "level": now / VOICES_MAX})
        if now != was:
            self._note_comms("Comms " + str(round(now * 100)), source)
        return now

    def set_voices(self, level: float, source: str = "Link") -> float:
        """The Voices level set to a value (0 to 1.5), from 7hills.space."""
        with self._lock:
            was = float(self.p["voices"])
            now = round(max(0.0, min(VOICES_MAX, float(level))), 2)
            self.p["voices"] = now
            self._save()
            self._send_config()
        self._send({"op": "tone", "kind": "level", "level": now / VOICES_MAX})
        if now != was:
            self._note_comms("Comms " + str(round(now * 100)), source)
        return now

    def _mute_file(self, on: bool) -> Path:
        return self.names_dir / (MUTE_SOUNDS[0 if on else 1] + ".wav")

    def _mute_sound(self, on: bool) -> None:
        path = self._mute_file(on)
        if path.exists():
            self._send({"op": "play", "path": str(path), "ui": True})
        else:
            self._send({"op": "tone", "kind": "mute" if on else "unmute"})
            self.fetch_mute_sounds()

    def fetch_mute_sounds(self) -> None:
        """"Comms muted" and "Comms unmuted" from 7Net, once per start (a new voice there replaces them)."""
        token = self._token()
        with self._lock:
            if self._mute_fetched or not token:
                return
            self._mute_fetched = True

        def work() -> None:
            for ref in (*MUTE_SOUNDS, *MODE_SOUNDS.values()):
                try:
                    data = api.get_voice_name_audio(token, ref)
                    self.names_dir.mkdir(parents=True, exist_ok=True)
                    path = self.names_dir / (ref + ".wav")
                    tmp = path.with_suffix(".part")
                    tmp.write_bytes(data)
                    tmp.replace(path)
                except api.ApiError as e:
                    if e.status not in (404, 0):
                        log.info("comms sound %s: %s", ref, e.message)
                except OSError:
                    log.exception("comms sound")
        threading.Thread(target=work, name="comms-sounds", daemon=True).start()

    def comms_payload(self) -> dict:
        """What 7hills.space shows on the Comms card (/live, /mobile): muted, level, the comms keys,
        the active channel, each net with who talks now, the devices and the last changes. Only for
        the member's own page; the names are the ones 7Net already gave this PC."""
        s = self.status()
        keys = {k["key"]: k.get("binding") for k in s.get("comms_keys") or []}
        act = s.get("active") or {}
        # Silent because its channel is closed (0.51.0): the card says which one, not "Off".
        waits = act.get("waits") or {}
        active = act.get("label") or ((waits.get("label") or "Your channel") + (" (off)" if waits.get("off") else " (closed)") if waits else None)
        nets = [{"id": n.get("id"), "type": n.get("type"), "label": n.get("label"), "tag": n.get("tag"), "color": n.get("color"),
                 "sub": n.get("sub"), "people": n.get("people") or 0, "talking": list(n.get("talking") or [])[:6],
                 "me": bool(n.get("me")), "on": bool(n.get("on")), "binding": n.get("binding"), "state": n.get("state")}
                for n in s.get("nets") or [] if n.get("type") != "direct" and not n.get("placeholder") and n.get("on")][:30]
        with self._lock:
            log_ = [{"at": round(e["at"]), "text": e["text"], "from": e["from"]} for e in self.comms_log]
        return {
            "on": bool(s.get("on")) and bool(s.get("running")),
            "muted": bool(s.get("deaf")), "voices": s.get("voices"),
            # 0.55.0: whether Live › Chat may hold a talk button here. An older Link says nothing about it.
            "talk": bool(s.get("page_talk")),
            "keys": {"mute": keys.get(COMMS_MUTE), "down": keys.get(COMMS_DOWN), "up": keys.get(COMMS_UP)},
            # 0.64.0: the talk key held for the VC channel, and how the member chose to talk there. Not in
            # "sending": that one tells the page to keep its own microphone out of the way.
            "vc": self.vc_word(),
            "active": {"id": act.get("net") if act.get("on") else None, "label": active if act.get("on") else None,
                       "keys": {k["key"].split(":", 1)[1]: k.get("binding") for k in act.get("keys") or []}},
            "nets": nets,
            "sending": any(n["me"] for n in nets),
            "devices": {"input": s.get("input"), "output": s.get("output"),
                        "mic_error": s.get("mic_error"), "out_error": s.get("out_error")},
            "log": log_,
        }

    def comms_status(self) -> dict:
        """For 7hills.space (/live, /mobile) and Cockpit: muted or not, the level, and lately."""
        with self._lock:
            return {"muted": self.deaf, "voices": self.p["voices"], "on": bool(self.p["on"]) and self._sock is not None,
                    "log": [dict(e) for e in self.comms_log]}

    def learn(self, key: str | None) -> None:
        """Wait for the next button for `key` (a bind_key); None stops waiting."""
        with self._lock:
            self.learning = key
            self.learn_error = None
            self.clash = None
        if key is not None:
            log.info("talk button: waiting for one for %s (%s)", key, "voice engine" if self.engine_alive() else "main program")
        self._send({"op": "learn", "on": key is not None})

    def resolve_clash(self, move: bool) -> None:
        """The member's answer to "this button is already used": move it here, or leave it where it is."""
        with self._lock:
            c, self.clash = self.clash, None
            self.learn_error = None
            if c and move:
                self.p["bind"].pop(c["other"], None)
                self.p["bind"][c["key"]] = c["binding"]
                self._save()
        self._send_bindings()

    def set_button(self, key: str, binding: dict, take: bool = False) -> dict:
        """One of Link's own buttons put on a stick button that was picked on the drawing in the bindings
        window (0.48.0), so nothing has to be pressed. The rule is the one for a learned button: one that
        already does something else of Link's is only taken over with a yes. Works at once."""
        from .pttinput import same
        with self._lock:
            if key not in self._names() and not key.startswith(GAME):
                return {"error": "7Hills Link has no such button any more"}
            other = next((k for k, v in self.p["bind"].items() if k != key and same(v, binding)), None)
            if other and not take:
                return {"taken": other, "name": self._label_of(other)}
            if other:
                self.p["bind"].pop(other, None)
            self.p["bind"][key] = dict(binding)
            self._save()
        log.info("talk button: %s for %s, from the bindings window", binding.get("label"), key)
        self._send_bindings()
        if key == EVENT_ALL:
            self._wake.set()                    # join the squads' rooms now, not at the next round
        return {"ok": True}

    def put_buttons(self, was: dict[str, dict | None]) -> None:
        """Give these keys back the button they had (None: none), for Undo in the bindings window."""
        with self._lock:
            for key, b in was.items():
                if isinstance(b, dict):
                    self.p["bind"][key] = dict(b)
                else:
                    self.p["bind"].pop(key, None)
            self._save()
        self._send_bindings()

    def button_of(self, key: str) -> dict | None:
        b = self.p["bind"].get(key)
        return dict(b) if isinstance(b, dict) else None

    def clash_status(self) -> dict | None:
        c = self.clash
        if not c:
            return None
        return {"button": c["binding"].get("label"), "for": self._label_of(c["key"]), "has": self._label_of(c["other"])}

    def game_keys(self) -> dict[str, str]:
        """The button of each game binding that has one: {binding id: the button's label}."""
        with self._lock:
            return {k[len(GAME):]: str(b.get("label") or "?") for k, b in self.p["bind"].items() if k.startswith(GAME) and isinstance(b, dict)}

    def unbind(self, key: str) -> None:
        with self._lock:
            self.p["bind"].pop(key, None)
            self._save()
            self._send_bindings()

    def _event_all(self) -> dict | None:
        """The event All squads sends to: the first 7Net lists (the running or next one)."""
        ea = self.event_all
        return ea[0] if ea else None

    def _event_rooms(self) -> list[str]:
        """Every squad room of that event, once the button is set or while Cockpit's talk panel is open,
        which has a button for it (nothing is joined before)."""
        e = self._event_all()
        if not e or not (isinstance(self.p["bind"].get(EVENT_ALL), dict) or self.panel_open()):
            return []
        return [r for r in e.get("rooms") or [] if isinstance(r, str) and r not in self.event_errors]

    def _ptt_rooms(self, net_id: str) -> list[str]:
        """The engine rooms a talk key talks in: the net itself; a send binding ("send:<id>")
        talks in the inbox of each of its people; nobody talks in their own inbox (Direct)."""
        if net_id.startswith(SEND):
            return self._send_rooms_of(net_id[len(SEND):])
        if net_id == EVENT_ALL:
            return self._event_rooms()
        if net_id == DECK_ACTIVE:
            act = self.active_net()
            return [act["id"]] if act else []
        if net_id.startswith(TO):
            pid = net_id[len(TO):]
            if not pid or pid == self.people.get("me") or not self.direct.get("can_send") or pid in self.send_errors:
                return []
            return ["direct:" + pid]
        if any(n.get("id") == net_id and n.get("type") == "direct" for n in self.nets):
            return []
        # The Party and Ship stand-ins (not in a party, not aboard with others): nothing to talk in yet.
        if net_id in ("party", "ship"):
            return []
        return [net_id]

    def ptt(self, net_id: str, down: bool) -> None:
        """A touch talk button in Cockpit (edgewin.py): held as long as the finger is on it."""
        for room in self._ptt_rooms(str(net_id)):
            self._press(room, bool(down), "touch")

    def deck_ptt(self, net_id: str, down: bool) -> None:
        """A talk key on the Stream Deck (deckfeed.py).

        The plugin repeats the press every second while the key is held; a press that is not
        repeated for DECK_HOLD_S is let go here, so a closed plugin or a lost key-up never
        leaves the microphone open. The rooms are kept for the whole press, so a send key lets
        go of the same people it started sending to."""
        self._hold(str(net_id), str(net_id), bool(down))

    def page_ptt(self, net_id: str, down: bool) -> None:
        """A button held on Cockpit's talk panel (0.54.0): a channel, one player ("to:<profile id>") or all
        squads of the event (EVENT_ALL). The page repeats it as the Stream Deck does, so a page that
        is gone lets go by itself. A player 7Net refused before is asked about again at every press."""
        net_id = str(net_id)
        if down and net_id.startswith(TO):
            with self._lock:
                if PAGE + net_id not in self._deck:
                    self.send_errors.pop(net_id[len(TO):], None)
        self._hold(PAGE + net_id, net_id, bool(down))

    def _hold(self, key: str, net_id: str, down: bool) -> None:
        """A talk button that is repeated while it is held: `key` is the button, `net_id` what it talks in."""
        pid = net_id[len(TO):] if net_id.startswith(TO) else None
        with self._lock:
            fresh = down and key not in self._deck
            if down and pid in self.adhoc:
                self.adhoc[pid] = time.time() + ADHOC_S      # held: their inbox stays joined
        if fresh and pid:
            # Once per press, not at every repeat: each time wakes the loop, which asks 7Net for the nets.
            self.deck_prepare([pid])
        with self._lock:
            if down:
                have = self._deck.get(key)
                rooms = have[0] if have else self._ptt_rooms(net_id)
                self._deck[key] = (rooms, time.time())
            else:
                have = self._deck.pop(key, None)
                rooms = have[0] if have else self._ptt_rooms(net_id)
            if down and self._deck_watch is None:
                self._deck_watch = threading.Thread(target=self._watch_deck, name="voice-deck", daemon=True)
                self._deck_watch.start()
        for room in rooms:
            self._press(room, bool(down), key)

    def release_deck(self) -> None:
        """Let go of every Stream Deck talk key (the plugin went away). A button held in Cockpit goes on."""
        with self._lock:
            held = {k: self._deck.pop(k) for k in list(self._deck) if not k.startswith(PAGE)}
        for key, (rooms, _) in held.items():
            for room in rooms:
                self._press(room, False, key)

    def _expire_deck(self, now: float) -> None:
        with self._lock:
            stale = [k for k, (_, at) in self._deck.items() if now - at > DECK_HOLD_S]
            gone = {k: self._deck.pop(k)[0] for k in stale}
        for key, rooms in gone.items():
            for room in rooms:
                self._press(room, False, key)

    def _watch_deck(self) -> None:
        while not self._stop.wait(0.5):
            self._expire_deck(time.time())

    def _press(self, room: str, down: bool, by: str) -> None:
        """A talk button held or let go: in a net, which the engine has, or in the VC channel, which the page has."""
        if room == VC:
            self._vc_press(down, by)
        else:
            self._send({"op": "ptt", "net": room, "down": down})

    # ------------------------------------------------------------ the VC channel (0.64.0)

    def vc_word(self) -> dict:
        """What whoever has the voice there is told: is the talk key held, and what COMMS_MODE chose last (n: when)."""
        with self._lock:
            return {"down": bool(self._vc_by), "mode": self._vc_mode[0], "n": self._vc_mode[1]}

    def _tell_vc(self) -> None:
        if self.on_vc:
            try:
                self.on_vc(self.vc_word())
            except Exception:  # noqa: BLE001 - voice goes on
                log.exception("VC channel")

    def _vc_press(self, down: bool, by: str) -> None:
        with self._lock:
            if down and self.deaf:
                self._muted_press_at = time.time()       # as for every other talk button: comms are muted
                return
            if down and not (self.vc and self.vc.get("can_talk")):
                return
            was = bool(self._vc_by)
            (self._vc_by.add if down else self._vc_by.discard)(by)
            now = bool(self._vc_by)
            if now and self._vc_beat is None:
                self._vc_beat = threading.Thread(target=self._vc_repeat, name="voice-vc", daemon=True)
                self._vc_beat.start()
        if now != was:
            self._tell_vc()

    def _vc_release(self) -> None:
        with self._lock:
            held = bool(self._vc_by)
            self._vc_by.clear()
        if held:
            self._tell_vc()

    def _vc_repeat(self) -> None:
        """Says a held key again every second. Ends with the press."""
        while not self._stop.wait(VC_REPEAT_S):
            with self._lock:
                if not self._vc_by:
                    self._vc_beat = None
                    return
            self._tell_vc()

    def _take_vc(self, got) -> bool:
        """The VC channel as 7Net has it now. Returns whether it is another one than before, by room or by name.
        Call with the lock held."""
        was = self.vc
        ok = isinstance(got, dict) and isinstance(got.get("room"), str) and isinstance(got.get("label"), str) and got["label"]
        self.vc = {"room": got["room"], "label": got["label"][:60], "say": str(got.get("say") or "")[:40],
                   "can_talk": bool(got.get("can_talk")), "ptt": bool(got.get("ptt"))} if ok else None
        if self.vc and self._vc_mode[0] and time.time() * 1000 - self._vc_mode[1] < VC_MODE_KEEP_S * 1000:
            self.vc["ptt"] = self._vc_mode[0] == "ptt"
        return (was or {}).get("room") != (self.vc or {}).get("room") or (was or {}).get("say") != (self.vc or {}).get("say")

    def _vc_net(self) -> dict | None:
        """It as a stop in the cycle, in the shape of a net. Nothing else here treats it as one."""
        v = self.vc
        return {"id": VC, "type": VC, "label": v["label"], "sub": "VC channel", "say": v["say"], "can_talk": True} if v and v["can_talk"] else None

    def toggle_mode(self, want: str | None = None) -> str | None:
        """Voice activation or push to talk in the VC channel, changed with a key (COMMS_MODE). Said aloud.
        None outside a VC channel: there is nothing to change then, and it is not known how it stands."""
        with self._lock:
            if not self.vc or self.deaf:
                return None
            mode = "open" if self.vc["ptt"] else "ptt"
            if want and want != mode:
                return None                  # it is that already
            self.vc["ptt"] = mode == "ptt"
            self._vc_mode = (mode, max(int(time.time() * 1000), self._vc_mode[1] + 1))
        path = self.names_dir / (MODE_SOUNDS[mode] + ".wav")
        if path.exists():
            self._send({"op": "play", "path": str(path), "ui": True})
        else:
            self._send({"op": "tone", "kind": "mute" if mode == "ptt" else "unmute"})
            self.fetch_mute_sounds()
        self._tell_vc()
        return mode

    # ------------------------------------------------------------ callouts (voice.Player.route)

    def engine_alive(self) -> bool:
        """The voice engine process is connected: it reads every talk button, the AI's too."""
        return self._sock is not None

    def can_play(self) -> bool:
        return self._sock is not None and not self.engine.get("out_error")

    def play_sound(self, file: str) -> None:
        self._send({"op": "play", "path": str(file)})

    def stop_sound(self) -> None:
        self._send({"op": "stop_sound"})

    def loop_sound(self, file: str | None) -> None:
        """A warning tone that repeats until loop_sound(None) (0.32.0)."""
        self._send({"op": "loop", "path": str(file) if file else None})

    # ------------------------------------------------------------ the 7Net AI's answers (aivoice.py)

    def play_ai(self, file: str) -> None:
        """One sentence of an answer, queued behind the one before it."""
        self._send({"op": "play", "path": str(file), "ai": True})

    def stop_ai(self) -> None:
        self._send({"op": "stop_ai"})

    def ai_playing(self) -> bool:
        return bool(self.engine.get("ai_playing"))

    def ai_binding(self) -> str | None:
        b = self.p["bind"].get(AI_TALK)
        return b.get("label") if isinstance(b, dict) else None

    # ------------------------------------------------------------ engine process

    def _send(self, msg: dict) -> None:
        sock = self._sock
        if not sock:
            return
        data = (json.dumps(msg, separators=(",", ":")) + "\n").encode()
        with self._send_lock:
            try:
                sock.sendall(data)
            except OSError:
                pass

    def _send_config(self) -> None:
        self._send({"op": "config", "input": self.p["input"], "output": self.p["output"], "noise": self.p["noise"],
                    "click": self.p["click"], "rx_click": self.p["rx_click"], "release_ms": self.p["release_ms"], "voices": self.p["voices"],
                    "hear_self": self.hear_self})

    # ------------------------------------------------------------ the active channel (0.22.0)

    def _cycle(self) -> list[dict]:
        """The nets Next and Previous step through, in list order: on, and yours to talk in. First of all the VC
        channel the member is in (0.64.0)."""
        vc = self._vc_net()
        return ([vc] if vc else []) + [n for n in self.nets if n.get("type") != "direct" and n.get("can_talk", True) and self._is_on(n)]

    def _stand_ins(self) -> list[dict]:
        """Rows for the Ship net and its four sections while 7Net has not put you in a ship with
        others: they join nothing, and let the talk button, ear, volume, listening and PIN be set
        before boarding (all kept by name, so they hold in the next ship). 0.29.1: the sections too.
        0.51.0: Party as well, while you are in none: one button, for whichever party you are in."""
        if not self.server.get("enabled"):
            return []
        out = []
        if not any(n.get("type") == "party" for n in self.nets):
            out.append({"id": "party", "type": "party", "label": "Party", "sub": "Everyone in your party",
                        "optional": False, "can_talk": True, "placeholder": True})
        if not any(n.get("type") == "ship" and not n.get("section") for n in self.nets):
            out.append({"id": "ship", "type": "ship", "label": "Ship", "sub": "Everyone aboard the same ship, two or more with 7Hills Link",
                        "optional": False, "can_talk": True, "placeholder": True})
        have = {n.get("section") for n in self.nets}
        for key, label in SHIP_SECTIONS:
            if key not in have:
                # Its id is its bind key, so what is set here is what the real net finds.
                out.append({"id": "ship:" + key, "type": "ship", "label": label, "sub": "Ship section · not aboard", "section": key,
                            "optional": True, "opt_in": True, "pin": True, "can_talk": True, "placeholder": True})
        return out

    def _rows(self) -> list[dict]:
        """Every net there is a row for: Party's stand-in first (0.51.0), then 7Net's own list, then the
        stand-ins of the ship and its sections."""
        stand = self._stand_ins()
        return [n for n in stand if n["type"] == "party"] + list(self.nets) + [n for n in stand if n["type"] != "party"]

    def _find(self, net_id: str) -> dict | None:
        """A net by id: one 7Net listed, else its stand-in."""
        return next((n for n in self._rows() if n["id"] == net_id), None)

    def _is_on(self, n: dict) -> bool:
        """Is the member listening to this net? A section of the ship is off until they choose it."""
        if n.get("opt_in"):
            return self.p["listen"].get(bind_key(n)) is True
        return not (n.get("optional") and self.p["off"].get(n["id"]))

    # ---- PIN (0.29.0): five digits mixed into a net's key on this PC

    def pin_of(self, n: dict) -> str:
        """The PIN this net is on: the member's own for a net that takes one, else 00000. A send to
        the other squads of an event ("All squads") goes out on the member's event squad PIN."""
        key = "event_squad" if n.get("type") == "event_send" else bind_key(n) if n.get("pin") else None
        return clean_pin(self.p["pin"].get(key)) or PIN_DEFAULT if key else PIN_DEFAULT

    def _pin_tag(self, n: dict) -> str:
        """Changes with the PIN, without telling it: a net joined on another PIN is joined again."""
        pin = self.pin_of(n)
        return "" if pin == PIN_DEFAULT else hashlib.sha256(("tag|" + n["id"] + "|" + pin).encode()).hexdigest()[:8]

    def set_pin(self, net_id: str, pin) -> dict:
        """The PIN field on a net's row, and its Reset (00000)."""
        clean = clean_pin(pin)
        if not clean:
            return {"error": "A PIN is five digits."}
        with self._lock:
            net = self._find(net_id)
            if not net or not net.get("pin"):
                return {"error": "This net takes no PIN."}
            if clean == PIN_DEFAULT:
                self.p["pin"].pop(bind_key(net), None)
            else:
                self.p["pin"][bind_key(net)] = clean
            self._save()
        self._wake.set()
        return {"ok": True}

    def active_net(self) -> dict | None:
        """The net the active talk button talks in: the one picked, or with nothing picked yet the first
        you can talk in. None while the member has the active channel switched off (0.22.2).

        None too while that net is closed or switched off (0.51.0): the button is silent until it opens
        again or another is picked. Before, it went on to the first in the list, so when a party ended
        the whole Org heard what was meant for the party. With nothing picked it still goes to a net
        that opens (your next party, a ship you board), never on to one that was open all along."""
        with self._lock:
            if not self.p["active_on"]:
                return None
            cycle = self._cycle()
            if self.p["active"]:
                return next((n for n in cycle if bind_key(n) == self.p["active"]), None)
            beside = self._active_left[1] if self._active_left else ()
            # The VC channel last (0.64.0): who never picked one does not find the radio's key moved by going into a room.
            return next((n for n in cycle if n["id"] != VC and bind_key(n) not in beside), None) or next((n for n in cycle if n["id"] == VC), None)

    def _take_nets(self, fresh: list[dict]) -> None:
        """A new list from 7Net. With nothing picked, note when the net the active button talked in by
        itself is gone from it, and which others were open then (active_net). Call with the lock held."""
        was, beside = self.active_net(), {bind_key(n) for n in self._cycle()}
        if was and was["id"] == VC:
            was = None                       # only the radio's nets are waited for here
        self.nets = fresh
        have = {bind_key(n) for n in fresh}
        if was and not self.p["active"] and bind_key(was) not in have:
            self._active_left = (bind_key(was), beside - {bind_key(was)})
        if self._active_left:
            self._active_left[1].intersection_update(have)      # one that closes counts as new when it opens again

    def _active_waits(self) -> dict | None:
        """The net the active talk button waits for while it is silent (0.51.0), for the window: its
        bind_key, its name (None: 7Net no longer lists it, a squadron you left) and whether it is the
        member who has it switched off. None while the button talks somewhere, or has nothing to wait for."""
        key = self.p["active"] or (self._active_left[0] if self._active_left else None)
        if not key or not self.p["on"] or not self.server.get("enabled") or not self.p["active_on"] or self.active_net():
            return None
        if key == VC:
            return {"key": key, "label": "VC channel", "off": False}
        row = next((n for n in self._rows() if bind_key(n) == key), None)
        return {"key": key, "label": self._label_of(key) if key in BY_KIND else row["label"] if row else None,
                "off": bool(row and not row.get("placeholder") and not self._is_on(row))}

    def set_active(self, net_id: str) -> bool:
        """A click on a row's Make active button."""
        with self._lock:
            net = next((n for n in self._cycle() if n["id"] == net_id), None) if self.p["active_on"] else None
            if not net:
                return False
            was = self.active_net()
            self.p["active"] = bind_key(net)
            self._save()
        self._send_bindings()
        self._send_ears(was, net)
        self._tell_active(net)
        return True

    def _ear(self, net: dict) -> str:
        """Which ear a net plays in now: its own, unless it is the active channel and the member
        picked an ear for the active channel (0.22.2). That choice follows the active channel:
        the net goes back to its own ear when another becomes active."""
        own = self.p["pan"].get(bind_key(net), "both")
        act = self.active_net()
        return self.p["active_pan"] if act and act["id"] == net.get("id") and self.p["active_pan"] else own

    def _send_ears(self, *nets: dict | None) -> None:
        """Tell the engine the ear of these nets again (the active channel changed, or its ear did)."""
        seen: set[str] = set()
        with self._lock:
            for n in nets:
                if n and n["id"] not in seen and n["id"] != VC:
                    seen.add(n["id"])
                    self._send({"op": "volume", "net": n["id"], "volume": self._vol(n), "pan": self._ear(n)})

    def set_active_options(self, on: bool | None = None, pan: str | None = None) -> None:
        """The switch on the Active channel row (the whole of it on or off) and its L / LR / R:
        the ear for the talk in whichever net is active. The ear already picked, pressed again,
        clears it: the active net plays in its own ear."""
        with self._lock:
            was = self.active_net()
            if on is not None:
                self.p["active_on"] = bool(on)
            if pan is not None:
                want = pan if pan in ("left", "right", "both") else None
                self.p["active_pan"] = None if want == self.p["active_pan"] else want
            self._save()
            now = self.active_net()
        self._send_bindings()
        self._send_ears(was, now)

    def _tell_active(self, net: dict) -> None:
        if self._on_active:
            try:
                self._on_active(dict(net))
            except Exception:
                log.exception("active channel")

    # ---- the active channel's name, spoken (0.22.1): only when the active channel changes

    def set_say(self, on: bool) -> None:
        """The Say name tick on the Active channel row: its own choice, nothing to do with the ear."""
        with self._lock:
            self.p["say_names"] = bool(on)
            self._save()

    def _name_file(self, net: dict) -> Path:
        """Where a net's spoken name is kept: a squadron by itself, every other net by its kind.
        The label is part of it, so a renamed squadron is fetched again. A VC channel (0.64.0) is kept by
        what 7Net asks to have its name asked for by, which changes with the name."""
        if net.get("type") == VC:
            return self.names_dir / ("vc-" + hashlib.sha1(str(net.get("say")).encode()).hexdigest()[:20] + ".wav")
        key = net["id"] if net.get("type") == "squadron" else str(net.get("section") or net.get("type"))
        label = net.get("label") if net.get("type") == "squadron" else ""
        return self.names_dir / (hashlib.sha1((key + "|" + str(label)).encode()).hexdigest()[:20] + ".wav")

    def _fetch_name(self, net: dict) -> None:
        """Fetch one spoken name from 7Net, in the background, unless it is here or was tried lately."""
        path = self._name_file(net)
        token = self._token()
        with self._lock:
            if not token or path.exists() or path.name in self._name_busy \
                    or time.time() - self._name_tried.get(path.name, 0.0) < NAME_RETRY_S:
                return
            self._name_busy.add(path.name)
            self._name_tried[path.name] = asked = time.time()

        def work() -> None:
            try:
                # A section of the ship is asked for by its name ("gunnery"); every other net by its id.
                ref = VC + ":" + str(net.get("say")) if net.get("type") == VC else str(net.get("section") or net["id"])
                data = api.get_voice_name_audio(token, ref)
                self.names_dir.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".part")
                tmp.write_bytes(data)
                tmp.replace(path)
                if net.get("type") == VC:
                    self._vc_named(net, asked)
            except api.ApiError as e:
                if e.status not in (404, 0):
                    log.info("channel name %s: %s", net.get("label"), e.message)
            except OSError:
                log.exception("channel name")
            finally:
                with self._lock:
                    self._name_busy.discard(path.name)
        threading.Thread(target=work, name="channel-name", daemon=True).start()

    def _vc_named(self, net: dict, asked: float) -> None:
        """The name of a VC channel came. Members name those themselves, so it is often new to this PC: said now if
        the member stepped to it while it was on its way. The oldest names are cleared."""
        with self._lock:
            act, want = self.active_net(), self._vc_say
            say = bool(act and act.get("say") == net.get("say") and want == net.get("say") and time.time() - asked < VC_SAY_S)
            self._vc_say = None if say else want
        if say:
            self.say_name(net)
        try:
            for old in sorted(self.names_dir.glob("vc-*.wav"), key=lambda p: p.stat().st_mtime)[:-VC_NAMES]:
                old.unlink()
        except OSError:
            pass

    def fetch_names(self) -> None:
        """The names of the nets that can be active, fetched ahead so the first change already speaks."""
        with self._lock:
            want = self.p["say_names"] and self.p["active_on"] and bool(self._cycle())
            nets = [dict(n) for n in self._cycle()] if want else []
        for n in nets:
            self._fetch_name(n)

    def say_name(self, net: dict) -> str:
        """Say the net's name now, through the voice engine, in both ears. 'off': the member
        unticked Say name (nothing is played); 'said'; 'none': no sound here yet (it is being fetched)."""
        with self._lock:
            if not self.p["say_names"]:
                return "off"
        path = self._name_file(net)
        if path.exists() and self._sock is not None:
            self._send({"op": "play", "path": str(path), "name": True, "pan": "both"})
            return "said"
        if net.get("type") == VC:
            self._vc_say = net.get("say")
        self._fetch_name(net)
        return "none"

    def step_active(self, step: int) -> dict | None:
        """Next channel (+1) or Previous channel (-1), round the nets you have on. Returns the new one."""
        with self._lock:
            cycle = self._cycle()
            if not cycle or not self.p["active_on"]:
                return None
            cur = self.active_net()
            i = next((i for i, n in enumerate(cycle) if cur and n["id"] == cur["id"]), -1)
            net = cycle[(i + step) % len(cycle)] if i >= 0 else cycle[0 if step > 0 else -1]
            self.p["active"] = bind_key(net)
            self._save()
        self._send_bindings()
        self._send_ears(cur, net)
        self._tell_active(net)
        return net

    def _send_bindings(self) -> None:
        with self._lock:
            mapping: dict = {n["id"]: self.p["bind"].get(bind_key(n)) for n in self.nets
                             if n.get("type") != "direct" and self.p["bind"].get(bind_key(n))}
            # The active talk button is one more talk button of the active net.
            act, talk = self.active_net(), self.p["bind"].get(ACTIVE_TALK)
            in_vc = bool(act and act["id"] == VC)
            if act and talk and not in_vc:
                mapping[act["id"]] = [b for b in (mapping.get(act["id"]), talk) if b]
            actions = {k: self.p["bind"][key] for k, key in (("next", ACTIVE_NEXT), ("prev", ACTIVE_PREV))
                       if self.p["bind"].get(key) and self.p["active_on"]}
            # Comms keys (0.30.0): reported once per press, as Next and Previous are.
            actions.update({k: self.p["bind"][key] for k, key in COMMS_ACTIONS.items() if isinstance(self.p["bind"].get(key), dict)})
            # Send rooms: a send binding talks in the inbox of each person it holds. A person
            # in several send bindings answers to each of their buttons.
            for room in self._send_rooms():
                pid = room.split(":", 1)[1]
                bl = [self.p["bind"][SEND + sid] for sid, ids in self.p["sends"].items()
                      if pid in ids and self.p["bind"].get(SEND + sid)]
                if bl:
                    mapping[room] = bl
            # All squads: one more talk button in every squad room of the event, the member's own squad too.
            all_key = self.p["bind"].get(EVENT_ALL)
            for room in self._event_rooms() if isinstance(all_key, dict) else []:
                have = mapping.get(room)
                mapping[room] = (have if isinstance(have, list) else [have] if have else []) + [all_key]
            holds = {"ai": self.p["bind"][AI_TALK]} if isinstance(self.p["bind"].get(AI_TALK), dict) else {}
            holds.update({k: b for k, b in self.p["bind"].items() if k.startswith(GAME) and isinstance(b, dict)})
            # The VC channel (0.64.0): no room of the engine's, so the key is told here when it goes down and up.
            if in_vc and isinstance(talk, dict):
                holds[VC] = talk
            lost = VC not in holds and "key" in self._vc_by
        if lost:
            self._vc_press(False, "key")     # stepped on, or the key was taken away, while it was held
        self._send({"op": "bindings", "map": mapping, "actions": actions, "holds": holds})

    # ------------------------------------------------------------ direct and groups

    def bound_people(self) -> list[str]:
        """Everyone in a send binding, and everyone picked on the Stream Deck lately, each once."""
        with self._lock:
            out: list[str] = []
            for ids in self.p["sends"].values():
                for pid in ids:
                    if pid not in out:
                        out.append(pid)
            now = time.time()
            for pid, until in list(self.adhoc.items()):
                if until < now:
                    self.adhoc.pop(pid, None)
                elif pid not in out:
                    out.append(pid)
            return out

    def deck_prepare(self, ids: list) -> None:
        """The Stream Deck's Talk to… shows or picked these people: join their inboxes now, so a
        press talks at once. At most MAX_TARGETS, the newest kept; each stays ADHOC_S after use."""
        with self._lock:
            known = {p["id"] for p in self.people.get("people") or []}
            me = self.people.get("me")
            until = time.time() + ADHOC_S
            for pid in [str(i) for i in ids or []][:MAX_TARGETS]:
                if pid in known and pid != me:
                    self.adhoc.pop(pid, None)
                    self.adhoc[pid] = until
            while len(self.adhoc) > MAX_TARGETS:
                self.adhoc.pop(next(iter(self.adhoc)))
        self._wake.set()

    def _send_rooms(self) -> list[str]:
        if not self.direct.get("can_send"):
            return []
        with self._lock:
            reach = {p["id"]: p.get("reachable", True) for p in self.people.get("people") or []}
            loaded = bool(self.people.get("me"))
        return ["direct:" + t for t in self.bound_people()
                if t not in self.send_errors and not (loaded and not reach.get(t, False))]

    def _send_rooms_of(self, sid: str) -> list[str]:
        ids = set(self.p["sends"].get(sid) or [])
        return [r for r in self._send_rooms() if r.split(":", 1)[1] in ids]

    def add_binding(self, mode: str = "send", name: str = "") -> str | None:
        """'Add to bindings' in People, for the ticked people. mode 'send': one talk button that
        sends to each of them (one or more people; they hear it in their inbox). mode 'group':
        an own group of them (two or more), a net where everyone in it talks. Starts learning the
        button; an error text or None."""
        with self._lock:
            ids = list(self.ticked)
            names = {p["id"]: p.get("name") or "?" for p in self.people.get("people") or []}
        if not ids:
            return "Tick one or more people first"
        if mode != "group":
            sid = secrets.token_hex(4)
            with self._lock:
                self.p["sends"][sid] = ids[:MAX_TARGETS]
                self._save()
            self.tick_only([])
            self.learn(SEND + sid)
            return None
        if len(ids) < 2:
            return "A group needs two or more people; for one, use Send to them"
        token = self._token()
        if not token:
            return "Link this PC first"
        title = (name or "").strip() or ", ".join(names.get(i, "?") for i in ids)
        if len(title) > 40:
            title = title[:39].rstrip(", ") + "…"
        try:
            got = api.voice_groups(token, "POST", {"name": title, "members": ids})
        except api.ApiError as e:
            log.warning("voice: group not made: %s %s", e.status, e.message)
            return e.message if e.status else "7Net cannot be reached"
        self.tick_only([])
        log.info("voice: group %s made with %d people", got.get("id"), len(got.get("members") or ids))
        # Shown at once, from 7Net's answer: the People list after it may come a minute later
        # (a refused or slow request), and the group must not look as if it was not saved.
        if got.get("id"):
            with self._lock:
                gs = self.people.setdefault("groups", [])
                if not any(g.get("id") == got["id"] for g in gs):
                    me = self.people.get("me")
                    gs.append({"id": str(got["id"]), "name": title, "mine": True, "owner_id": me,
                               "members": list(got.get("members") or ([me] if me else []) + ids)})
        self._people_at = 0.0
        self._refresh_people(token)
        if got.get("id"):
            self.learn("group:" + str(got["id"]))
        self._wake.set()
        return None

    def remove_binding(self, key: str) -> str | None:
        """✕ on a binding: a send binding goes; your own group is deleted, someone else's you
        leave (the group stays for the others)."""
        if key.startswith(SEND):
            with self._lock:
                self.p["sends"].pop(key[len(SEND):], None)
                self._save()
            self.unbind(key)
            self._wake.set()
            return None
        if key.startswith("group:"):
            err = self.delete_group(key.split(":", 1)[1])
            if err is None:
                self.unbind(key)
            return err
        self.unbind(key)
        return None

    def bindings_list(self) -> list[dict]:
        """For the People panel: each send binding with its people, and each group you are in
        with who is in it."""
        with self._lock:
            me = self.people.get("me")
            names = {p["id"]: p.get("name") or "?" for p in self.people.get("people") or []}
            if me:
                names[me] = "You"
            out = []
            states = self.engine.get("nets") or {}
            for sid, ids in self.p["sends"].items():
                b = self.p["bind"].get(SEND + sid) or {}
                talking = any((states.get("direct:" + i) or {}).get("me") for i in ids)
                who = [names.get(i, "Someone") for i in ids]
                errs = [f"{names.get(i, 'Someone')}: {self.send_errors[i]}" for i in ids if i in self.send_errors]
                out.append({"key": SEND + sid, "kind": "send", "id": sid, "name": ", ".join(who), "people": who,
                            "binding": b.get("label"), "error": "; ".join(errs) or None, "me": talking})
            for g in self.people.get("groups") or []:
                b = self.p["bind"].get("group:" + g["id"]) or {}
                members = g.get("members") or []
                out.append({"key": "group:" + g["id"], "kind": "group", "id": g["id"], "name": g.get("name"),
                            "binding": b.get("label"), "mine": bool(g.get("mine")), "members": len(members),
                            "people": [names.get(i, "Someone") for i in members]})
            return out

    def tick(self, profile_id: str, on: bool) -> None:
        with self._lock:
            pid = str(profile_id)
            if on and pid not in self.ticked and len(self.ticked) < MAX_TARGETS:
                self.ticked.append(pid)
            elif not on and pid in self.ticked:
                self.ticked.remove(pid)
            self.send_errors.pop(pid, None)
        self._wake.set()

    def tick_only(self, ids: list) -> None:
        with self._lock:
            self.ticked = [str(i) for i in ids][:MAX_TARGETS]
            self.send_errors.clear()
        self._wake.set()

    def _people_call(self, fn) -> str | None:
        """Runs a call to 7Net about people or groups; refreshes the list; an error text or None."""
        token = self._token()
        if not token:
            return "Link this PC first"
        try:
            fn(token)
        except api.ApiError as e:
            return e.message if e.status else "7Net cannot be reached"
        self._people_at = 0.0
        self._refresh_people(token)
        self._wake.set()
        return None

    def save_group(self, name: str, group_id: str | None = None) -> str | None:
        """A group of the ticked people (new), or the ticked people as an own group's members."""
        members = list(self.ticked)
        if group_id:
            return self._people_call(lambda t: api.voice_groups(t, "PATCH", {"id": group_id, "members": members, **({"name": name} if name else {})}))
        return self._people_call(lambda t: api.voice_groups(t, "POST", {"name": name, "members": members}))

    def delete_group(self, group_id: str) -> str | None:
        """Deletes an own group, or leaves someone else's."""
        return self._people_call(lambda t: api.voice_groups(t, "DELETE", {"id": group_id}))

    def set_dnd(self, on: bool) -> str | None:
        return self._people_call(lambda t: api.voice_me(t, {"dnd": bool(on)}))

    def block(self, profile_id: str, on: bool) -> str | None:
        if on:
            self.tick(profile_id, False)
        return self._people_call(lambda t: api.voice_me(t, {"block" if on else "unblock": str(profile_id)}))

    def _refresh_people(self, token: str) -> None:
        try:
            got = api.get_voice_people(token)
        except api.ApiError as e:
            self.people_error = e.message if e.status else "7Net cannot be reached"
            log.warning("voice: people list not loaded: %s %s", e.status, e.message)
            return
        with self._lock:
            self.people = {"me": got.get("me"), "dnd": bool(got.get("dnd")),
                           "people": [p for p in (got.get("people") or []) if isinstance(p, dict) and p.get("id")],
                           "groups": [g for g in (got.get("groups") or []) if isinstance(g, dict) and g.get("id")]}
            # Someone who blocked you or turned on Do not disturb is untucked.
            reach = {p["id"]: p.get("reachable", True) for p in self.people["people"]}
            self.ticked = [t for t in self.ticked if reach.get(t, False)]
        if [g["id"] for g in self.people.get("groups") or []] != getattr(self, "_logged_groups", None):
            self._logged_groups = [g["id"] for g in self.people.get("groups") or []]
            log.info("voice: groups from 7Net: %s", ", ".join(f"{g['id']} {g.get('name')!r}" for g in self.people.get("groups") or []) or "none")
        self.people_error = None
        self._people_at = time.time()

    def _note_callers(self, msg: dict) -> None:
        """Who talked in your inbox last, for the Direct row ("From Crimson")."""
        me = self.people.get("me")
        for nid, st in (msg.get("nets") or {}).items():
            if not nid.startswith("direct:") or (me and nid != "direct:" + me):
                continue
            if not any(n.get("id") == nid and n.get("type") == "direct" for n in self.nets):
                continue
            ids = st.get("talking_ids") or {}
            if ids:
                pid, name = next(iter(ids.items()))
                self.last_caller = {"id": pid, "name": name, "at": time.time()}

    def _buttons_only(self) -> bool:
        """Voice is off (or 7Net has it off), but the member has game bindings (bindings.py): keep
        the engine running for its button reader alone, with no nets and no sound (0.39.1). The
        sticks are read in the engine, so without this a binding on a stick button needed Voice on.
        True when the engine runs for that."""
        with self._lock:
            wanted = any(k.startswith(GAME) and isinstance(b, dict) for k, b in self.p["bind"].items())
        if not wanted or not available() or not self._start_engine():
            return False
        self._send_bindings()
        return True

    def _start_engine(self) -> bool:
        if self._sock is not None and self._proc is not None and self._proc.poll() is None:
            return True
        self._stop_engine()
        secret = secrets.token_hex(16)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(30)
        port = listener.getsockname()[1]
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--voice-engine", str(port), secret]
        else:
            cmd = [sys.executable, "-m", "sevenhills_link", "--voice-engine", str(port), secret]
        flags = 0x08000000 if sys.platform == "win32" else 0    # CREATE_NO_WINDOW
        try:
            self._proc = subprocess.Popen(cmd, creationflags=flags, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            conn, _ = listener.accept()
            conn.settimeout(10)
            first = b""
            while not first.endswith(b"\n") and len(first) < 100:
                b = conn.recv(1)
                if not b:
                    break
                first += b
            if first.strip().decode(errors="replace") != secret:
                conn.close()
                raise OSError("the voice engine did not answer")
            conn.settimeout(None)
            self._sock = conn
        except (OSError, socket.timeout) as e:
            self.error = "Voice could not start: " + str(e)
            log.warning("voice: %s", self.error)
            self._stop_engine()
            return False
        finally:
            listener.close()
        self.error = None
        self._joined.clear()
        threading.Thread(target=self._reader, args=(conn,), name="voice-engine-reader", daemon=True).start()
        self._send_config()
        if self.deaf:
            self._send({"op": "deafen", "on": True})
        self.fetch_mute_sounds()
        return True

    def _stop_engine(self) -> None:
        sock, self._sock = self._sock, None
        if sock:
            try:
                sock.sendall(b'{"op":"quit"}\n')
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        self._vc_release()                   # nobody reads the keys any more
        proc, self._proc = self._proc, None
        if proc:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._joined.clear()
        with self._lock:
            self.engine = {}

    def _reader(self, sock: socket.socket) -> None:
        buf = b""
        while True:
            try:
                chunk = sock.recv(65536)
            except OSError:
                chunk = b""
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                self._on_engine(msg)
        if self._sock is sock:
            # The engine went away by itself: start it again on the next round.
            self._sock = None
            self.error = "Voice stopped; starting it again"
            self._wake.set()

    # ---- who talks in Org and the squadron nets (0.20.0) --------------------------------------
    # There 7Net lets nobody see who listens: everyone joins under a sealed identity ('m_…') and
    # the name "Member". When someone talks, 7Net is asked who it is (api.voice_who); it names
    # whoever talks, and anyone the rank rule shows this member anyway.
    def _name_sealed(self, msg: dict) -> None:
        """Puts the names 7Net gave in place of sealed identities, and asks for the ones missing."""
        now = time.time()
        for nid, st in (msg.get("nets") or {}).items():
            ids = st.get("talking_ids") or {}
            sealed = [i for i in ids if isinstance(i, str) and i.startswith("m_")]
            if not sealed:
                continue
            ask = [i for i in sealed if (nid, i) not in self._who and now - self._who_tried.get((nid, i), 0.0) > 3.0]
            if ask:
                for i in ask:
                    self._who_tried[(nid, i)] = now
                threading.Thread(target=self._ask_who, args=(nid, ask), name="voice-who", daemon=True).start()
            named = {i: (self._who.get((nid, i)) or "Someone") if i in sealed else nm for i, nm in ids.items()}
            st["talking_ids"] = named
            st["talking"] = sorted(set(named.values()))

    def _ask_who(self, net: str, identities: list[str]) -> None:
        token = self._token()
        if not token:
            return
        try:
            who = api.voice_who(token, net, identities).get("who") or {}
        except api.ApiError:
            return          # stays "Someone"; asked again the next time they talk
        with self._lock:
            for identity, w in who.items():
                if isinstance(w, dict) and w.get("name"):
                    self._who[(net, identity)] = str(w["name"])
            if len(self._who) > 2000:
                self._who.clear()
            self._name_sealed(self.engine)

    def _on_engine(self, msg: dict) -> None:
        op = msg.get("op")
        if op in ("state", "hello"):
            with self._lock:
                if op == "hello":
                    self.engine = {"devices": msg.get("devices") or {}}
                else:
                    was = self.engine.get("nets") or {}
                    self._name_sealed(msg)
                    self.engine = msg
                    self._note_callers(msg)
                    for nid, st in (msg.get("nets") or {}).items():
                        if st.get("state") in ("failed", "disconnected") and (was.get(nid) or {}).get("state") != st.get("state"):
                            self._wake.set()
        elif op == "learned":
            b = msg.get("binding")
            with self._lock:
                key, self.learning = self.learning, None
                log.info("talk button: got %s for %s", (b or {}).get("label") if b else "nothing (cancelled)", key)
                if key and b:
                    from .pttinput import same
                    clash = next((k for k, v in self.p["bind"].items() if k != key and same(v, b)), None)
                    if clash:
                        self.learn_error = f"{b.get('label')} is already the talk button for {self._label_of(clash)}"
                        self.clash = {"key": key, "binding": b, "other": clash}
                    else:
                        self.p["bind"][key] = b
                        self._save()
            self._send_bindings()
            if key == EVENT_ALL:
                self._wake.set()            # join the squads' rooms now, not at the next round
        elif op == "muted_talk":
            self._muted_press_at = time.time()      # nothing was sent: comms are muted (0.30.2)
        elif op == "action":
            if msg.get("key") in ("next", "prev"):
                self.step_active(1 if msg["key"] == "next" else -1)
            elif msg.get("key") == "mute":
                self.toggle_mute((self.p["bind"].get(COMMS_MUTE) or {}).get("label") or "key")
            elif msg.get("key") == "mode":
                self.toggle_mode()
            elif msg.get("key") in ("comms_down", "comms_up"):
                key = COMMS_DOWN if msg["key"] == "comms_down" else COMMS_UP
                self.step_voices(-1 if msg["key"] == "comms_down" else 1, (self.p["bind"].get(key) or {}).get("label") or "key")
        elif op == "hold":
            if str(msg.get("key") or "").startswith(GAME) and self.on_game_key:
                try:
                    self.on_game_key(msg["key"][len(GAME):], bool(msg.get("down")))
                except Exception as e:  # noqa: BLE001
                    log.warning("game binding key: %s", e)
            elif msg.get("key") == VC:
                self._vc_press(bool(msg.get("down")), "key")
            elif msg.get("key") == "ai" and self.on_ai_key:
                try:
                    self.on_ai_key(bool(msg.get("down")))
                except Exception as e:  # noqa: BLE001
                    log.warning("ai talk key: %s", e)
        elif op == "log":
            log.info("voice engine: %s", msg.get("text"))

    def _label_of(self, key: str) -> str:
        if key in ACTIVE_LABELS:
            return ACTIVE_LABELS[key]
        if key in COMMS_LABELS:
            return COMMS_LABELS[key]
        if key == AI_TALK:
            return "the 7Net AI"
        if key == GAME + "kills":
            return "the fight"
        if key.startswith(GAME):
            return "a game binding"
        if key == EVENT_ALL:
            return "All squads"
        if key.startswith(SEND):
            b = next((x for x in self.bindings_list() if x["key"] == key), None)
            return b["name"] if b else "a send binding"
        if key == VC:
            return "the VC channel"
        if key in BY_KIND:
            return {"party": "Party", "event_squad": "Event squad", "command": "Command", "ship": "Ship"}[key]
        n = next((n for n in self.nets if n["id"] == key), None)
        return n["label"] if n else "another net"

    # ------------------------------------------------------------ the loop

    def _run(self) -> None:
        while not self._stop.is_set():
            wait = POLL_S
            try:
                wait = self._tick()
            except Exception as e:  # noqa: BLE001 - voice must never take the client down
                self.error = str(e)
                log.warning("voice: %s", e)
            self._wake.wait(wait)
            self._wake.clear()

    def _tick(self) -> float:
        token = self._token()
        if not self.p["on"] or not token or not available():
            with self._lock:
                self.nets, self.vc = [], None
            self._vc_release()
            if not self._buttons_only():
                self._stop_engine()
            return POLL_S
        self._nets_at = time.time()
        try:
            got = api.get_voice_nets(token)
        except api.ApiError as e:
            log.warning("voice: nets not loaded: %s %s", e.status, e.message)
            self.error = "7Net: " + e.message if e.status else "7Net cannot be reached"
            if self._on_refused and e.code in ("unlinked", "expired", "unauthorized"):
                self._on_refused(e)
            return RETRY_S * 2
        with self._lock:
            self.server = {"enabled": bool(got.get("enabled")), "reason": got.get("reason"), "url": got.get("url")}
            fresh = [n for n in (got.get("nets") or []) if isinstance(n, dict) and n.get("id")]
            # Which nets 7Net gave, when they change: what this PC was told, for finding faults.
            if [n["id"] for n in fresh] != [n.get("id") for n in self.nets]:
                log.info("voice: nets from 7Net (enabled=%s): %s", bool(got.get("enabled")),
                         ", ".join(f"{n['id']} {n.get('label')!r}" for n in fresh) or "none")
            was_vc = self.vc
            self._take_nets(fresh)
            new_vc = self._take_vc(got.get("vc") if self.server["enabled"] else None)
            same_room = (was_vc or {}).get("room") == (self.vc or {}).get("room")
            act = self.active_net()
            d = got.get("direct") or {}
            self.direct = {"can_send": bool(d.get("can_send")), "dnd": bool(d.get("dnd"))}
            ea = [e for e in (got.get("event_all") or []) if isinstance(e, dict) and e.get("rooms")]
            if [e.get("event_id") for e in ea] != [e.get("event_id") for e in self.event_all]:
                log.info("voice: All squads from 7Net: %s", ", ".join(f"{e.get('sub')!r} ({len(e['rooms'])} squads)" for e in ea) or "none")
                self.event_errors = {}
            self.event_all = ea
        if not same_room or not self._vc_net():
            self._vc_release()               # held for the one before: not for the people in this one
        if self.server["enabled"] and time.time() - self._people_at > self._people_every():
            self._refresh_people(token)
        if not self.server["enabled"]:
            with self._lock:
                self.nets = []
            if not self._buttons_only():
                self._stop_engine()
            self.error = None
            return POLL_S
        if not self._start_engine():
            return RETRY_S * 3
        self._send_bindings()
        if new_vc and act and act["id"] == VC:
            self._tell_active(act)           # the active channel is another room now: its name is said
        self.fetch_names()
        now = time.time()
        soonest = POLL_S
        with self._lock:
            wanted = [n for n in self.nets if self._is_on(n)]
            # Direct: a send-only room in each target's inbox, joined before the button is pressed.
            names = {p["id"]: p.get("name") for p in self.people.get("people") or []}
            for room in self._send_rooms():
                pid = room.split(":", 1)[1]
                wanted.append({"id": room, "type": "direct_send", "label": names.get(pid) or "Direct",
                               "version": (self._joined.get(room) or (None,))[0], "can_talk": True, "send": True})
            # All squads: a send-only place in each squad room of the event the member is not in.
            mine = {n["id"] for n in self.nets}
            for room in self._event_rooms():
                if room not in mine:
                    wanted.append({"id": room, "type": "event_send", "label": "All squads",
                                   "version": (self._joined.get(room) or (None,))[0], "can_talk": True, "send": True})
            states = (self.engine.get("nets") or {})
        for n in wanted:
            nid = n["id"]
            have = self._joined.get(nid)
            st = (states.get(nid) or {}).get("state")
            broken = st in ("failed", "disconnected")
            stale = have is not None and now - have[2] > TOKEN_REFRESH_S and st != "connected"
            tag = self._pin_tag(n)
            if have and have[0] == n.get("version") and have[1] == bool(n.get("can_talk")) and have[3] == tag and not broken and not stale:
                continue
            if broken and now - self._join_at.get(nid, 0) < RETRY_S:
                soonest = min(soonest, RETRY_S)
                continue
            try:
                t = api.get_voice_token(token, nid)
            except api.ApiError as e:
                if n.get("type") == "event_send":
                    # A squad room refused (no longer lead or co-host, the squad is gone): left out until 7Net's list changes.
                    log.warning("voice: All squads, %s refused: %s", nid, e.message)
                    with self._lock:
                        self.event_errors[nid] = e.message or "Cannot send"
                    self._send_bindings()
                    continue
                if n.get("send"):
                    # A send room refused (Do not disturb, blocked, no Link): drop it until ticked again.
                    with self._lock:
                        self.send_errors[nid.split(":", 1)[1]] = e.message or "Cannot send"
                    self._send_bindings()
                    continue
                self.error = f"{n.get('label')}: {e.message}"
                soonest = min(soonest, RETRY_S * 2)
                continue
            self._join_at[nid] = now
            self._joined[nid] = (t.get("version"), bool(t.get("can_talk")), now, tag)
            # The PIN is mixed into the key here and goes no further than this PC's voice engine.
            self._send({"op": "join", "net": nid, "url": t.get("url"), "token": t.get("token"),
                        "key": pin_key(str(t.get("key") or ""), self.pin_of(n)),
                        "version": str(t.get("version") or "") + ("~" + tag if tag else ""), "can_talk": bool(t.get("can_talk")), "force": broken,
                        "volume": self._vol(n), "pan": self._ear(n)})
        keep = {n["id"] for n in wanted}
        for nid in list(self._joined):
            if nid not in keep:
                self._joined.pop(nid, None)
                self._send({"op": "leave", "net": nid})
        self.error = None
        return soonest

    # ------------------------------------------------------------ for the window and the deck

    def joy_buttons(self) -> list[dict]:
        """7Hills Link's own stick buttons (talk, AI, comms), for Assist's check against the
        game's bindings (0.34.2): key, a name, the stick's SDL GUID and the button number."""
        with self._lock:
            names = self._names()
            out = []
            for key, b in (self.p.get("bind") or {}).items():
                if not isinstance(b, dict):
                    continue
                parts = b.get("parts") if b.get("kind") == "combo" else [b]
                for part in parts or []:
                    if isinstance(part, dict) and part.get("kind") == "joy" and part.get("id") and part.get("button"):
                        out.append({"key": key, "name": names.get(key) or ("Talk to " + key[len(SEND):] if key.startswith(SEND) else key),
                                    "guid": str(part["id"]), "button": int(part["button"]), "device": part.get("name") or "",
                                    "label": b.get("label"), "vid": part.get("vid"), "pid": part.get("pid"),
                                    # Two or three held together (0.16.1): each of them is listed.
                                    "combo": len(parts or []) > 1})
            return out

    def key_buttons(self) -> list[dict]:
        """The same on the keyboard and the mouse, for the drawn keyboard (0.53.0): key, a name, and Windows' numbers for
        what is pressed, more than one when it is held together. One with a joystick button in it stands with the joysticks."""
        with self._lock:
            names = self._names()
            out = []
            for key, b in (self.p.get("bind") or {}).items():
                parts = (b.get("parts") if b.get("kind") == "combo" else [b]) if isinstance(b, dict) else None
                if parts and all(isinstance(p, dict) and p.get("kind") == "key" and p.get("vk") for p in parts):
                    out.append({"key": key, "name": names.get(key) or ("Talk to " + key[len(SEND):] if key.startswith(SEND) else key),
                                "vks": [int(p["vk"]) for p in parts]})
            return out

    def _names(self) -> dict[str, str]:
        """Every button of Link's own that can be set now, by bind key. Call with the lock held."""
        names = dict(ACTIVE_LABELS) | {AI_TALK: "Talk to the 7Net AI"} | dict(COMMS_LABELS)
        for n in self._rows():
            if n.get("type") != "direct":           # your inbox: nobody talks there
                names[bind_key(n)] = "Talk on " + (n.get("label") or n.get("id") or "a net")
        names[EVENT_ALL] = "Talk to all squads"
        for b in self.bindings_list():              # your groups, and one button for one or more people
            names[b["key"]] = "Talk to " + (b.get("name") or ("a group" if b["kind"] == "group" else "a friend"))
        return names

    def own_keys(self) -> list[dict]:
        """For the bindings window (0.48.0): each of those with the button it has now. All squads is
        there while you lead an event, or while it has a button."""
        with self._lock:
            has = {k: str(b.get("label") or "?") for k, b in self.p["bind"].items() if isinstance(b, dict)}
            return [{"key": k, "name": v, "button": has.get(k)} for k, v in self._names().items()
                    if k != EVENT_ALL or self._event_all() or k in has]

    def status(self) -> dict:
        with self._lock:
            eng = self.engine
            states = eng.get("nets") or {}
            nets = []
            names = {p["id"]: p.get("name") for p in self.people.get("people") or []}
            act = self.active_net()
            waits = self._active_waits()
            cycle = {n["id"] for n in self._cycle()} if self.p["active_on"] else set()
            # Party and Ship are always listed, so their talk buttons can be set before a party and
            # before boarding. Until 7Net puts you in one they are stand-ins that join nothing.
            for n in self._rows():
                st = states.get(n["id"]) or {}
                b = self.p["bind"].get(bind_key(n))
                if n.get("type") == "direct":
                    # Your inbox: you only listen here. Sending goes through send bindings and groups.
                    c = self.last_caller
                    recent = c and time.time() - c["at"] < CALLER_KEEP_S
                    n = {**n, "can_talk": False, "sub": ("Last from " + c["name"]) if recent else "Sends to you"}
                nets.append({
                    **n,
                    "on": self._is_on(n),
                    # 0.29.0: this net takes a PIN (shown in its row; 00000 is none), and whether it is off until chosen.
                    "pin": self.pin_of(n) if n.get("pin") else None, "opt_in": bool(n.get("opt_in")),
                    "bind_key": bind_key(n),
                    "binding": b.get("label") if isinstance(b, dict) else None,
                    "volume": self.p["volume"].get(bind_key(n), 1.0),
                    # 0.39.6: muted for you alone (not "muted": that one is Org Command muting you).
                    "silenced": bool(self.p["silenced"].get(n["id"])),
                    "pan": self.p["pan"].get(bind_key(n), "both"),
                    "state": "idle" if n.get("placeholder") else st.get("state") or ("waiting" if self._is_on(n) else "off"),
                    "people": st.get("people") or 0,
                    "talking": st.get("talking") or [],
                    "me": bool(st.get("me")),
                    "error": st.get("error"),
                    # The active channel: this one, and whether it can be made it (on, yours to talk in).
                    "active": bool(act and act["id"] == n["id"]), "can_active": n["id"] in cycle,
                    # 0.51.0: the active talk button is silent and waits for this one.
                    "waits": bool(waits and waits["key"] == bind_key(n)),
                })
            return {
                "available": available(),
                "on": bool(self.p["on"]),
                "running": self._sock is not None,
                # Going live (0.31.0): Settings switches, and why voice came on or stayed off by itself.
                "on_start": bool(self.p["on_start"]), "with_game": bool(self.p["with_game"]),
                "auto_note": dict(self.auto_note) if self.auto_note and time.time() - self.auto_note["at"] < AUTO_NOTE_S else None,
                "server": dict(self.server),
                "error": self.error,
                "level": eng.get("level") or 0,
                "deaf": self.deaf,
                "mic_error": eng.get("mic_error"),
                "out_error": eng.get("out_error"),
                "devices": eng.get("devices") or {"inputs": [], "outputs": []},
                "joysticks": eng.get("joysticks") or [],
                "page_talk": bool(self.p["page_talk"]),
                "input": self.p["input"], "output": self.p["output"], "noise": self.p["noise"], "click": self.p["click"], "rx_click": self.p["rx_click"],
                # A talk button pressed while comms are muted (0.30.2): nothing was sent; Mute comms in the window blinks.
                "muted_press_ago": round(time.time() - self._muted_press_at, 1) if self._muted_press_at else None,
                "release_ms": self.p["release_ms"], "voices": self.p["voices"], "hear_self": self.hear_self,
                "learning": self.learning, "learn_error": self.learn_error, "clash": self.clash_status(),
                "nets": nets,
                "direct": dict(self.direct),
                "people": self.people.get("people") or [],
                "groups": self.people.get("groups") or [],
                "dnd": bool(self.people.get("dnd") or self.direct.get("dnd")),
                "people_error": self.people_error,
                "ticked": list(self.ticked),
                "last_caller": dict(self.last_caller) if self.last_caller and time.time() - self.last_caller["at"] < CALLER_KEEP_S else None,
                "send_errors": dict(self.send_errors),
                "bindings": self.bindings_list(),
                "event_all": self._event_all_status(states),
                "active": {"net": act["id"] if act else None, "label": act.get("label") if act else None, "waits": waits,
                           "on": bool(self.p["active_on"]), "say": bool(self.p["say_names"]), "pan": self.p["active_pan"],
                           "keys": [{"key": k, "name": ACTIVE_LABELS[k], "binding": (self.p["bind"].get(k) or {}).get("label")}
                                    for k in (ACTIVE_TALK, ACTIVE_NEXT, ACTIVE_PREV)]},
                # Comms keys (0.30.0), under Audio › Keys.
                "comms_keys": [{"key": k, "name": COMMS_LABELS[k], "binding": (self.p["bind"].get(k) or {}).get("label")}
                               for k in (COMMS_DOWN, COMMS_UP, COMMS_MUTE, COMMS_MODE)],
                # The VC channel the member is in (0.64.0), for its row on the Voice tab.
                "vc": {"room": self.vc["room"], "label": self.vc["label"], "can_talk": self.vc["can_talk"], "ptt": self.vc["ptt"],
                       "active": bool(act and act["id"] == VC), "can_active": VC in cycle, "me": bool(self._vc_by)} if self.vc else None,
            }

    def _event_all_status(self, states: dict) -> dict | None:
        """The All squads row on the Voice tab: there for the lead and co-hosts of an event with squads."""
        e = self._event_all()
        if not e:
            return None
        b = self.p["bind"].get(EVENT_ALL)
        rooms = [r for r in e.get("rooms") or [] if isinstance(r, str)]
        reach = [r for r in rooms if r not in self.event_errors]
        return {
            "key": EVENT_ALL, "label": "All squads", "sub": e.get("sub") or "Event", "role": e.get("role"),
            "squads": len(rooms), "binding": b.get("label") if isinstance(b, dict) else None,
            "me": bool(isinstance(b, dict) and any((states.get(r) or {}).get("me") for r in reach)),
            "error": None if len(reach) == len(rooms) else f"{len(rooms) - len(reach)} of {len(rooms)} squads cannot be reached",
        }

    # ------------------------------------------------------------ Cockpit's talk panel (0.54.0)

    def panel_open(self) -> bool:
        return time.time() - self._panel_at < PANEL_S

    def _people_every(self) -> float:
        return PEOPLE_SEEN_S if self.panel_open() or time.time() - self._people_seen < PANEL_S else PEOPLE_S

    def people_seen(self) -> None:
        """Link's own window shows the People list: who is online is read more often for as long as it does."""
        self._people_seen = time.time()

    def talk_to(self, pid: str, down: bool) -> dict:
        """The Hold to talk button beside a name in Link's own window (0.55.0). As on Cockpit's panel the page says
        it again while it is held, so it lets go by itself. How the talk stands is the answer."""
        self.page_ptt(TO + pid, bool(down))
        with self._lock:
            st = (self.engine.get("nets") or {}).get("direct:" + pid) or {}
            return {"state": st.get("state"), "me": bool(st.get("me")), "muted": self.deaf,
                    "error": self.send_errors.get(pid) or self.engine.get("mic_error")}

    def page_people(self) -> list[dict] | None:
        """The players the panel may list: those 7Net gives this member (GET /api/voice/people), who are the
        ones they may see and send to. None: not asked for yet. The panel asks while it is open, so this
        also tells Link to join all squads now and not at the first press."""
        opened = not self.panel_open()
        self._panel_at = time.time()
        with self._lock:
            if opened and self._event_all() and self.p["on"]:
                self._wake.set()
            if not self.people.get("me"):
                return None
            return [{"id": p["id"], "name": p.get("name") or "?", "friend": bool(p.get("friend")), "online": bool(p.get("online")),
                     "lamp": p.get("lamp"), "dnd": bool(p.get("dnd")), "reachable": bool(p.get("reachable", True)) and not p.get("blocked")}
                    for p in self.people.get("people") or []]

    def page_payload(self) -> dict:
        """What the Cockpit page draws voice from: the Stream Deck's picture, and what the panel needs beside it."""
        out = self.deck_payload()
        with self._lock:
            eng, states = self.engine, self.engine.get("nets") or {}
            # 0.64.0: what Next and Previous step through, so the arrows on the page step the same (edge_step). The
            # Stream Deck has the active channel as an object; the page only needs its id.
            out["cycle"] = [n["id"] for n in self._cycle()] if self.p["active_on"] else []
            out["active"] = out["active"]["net"]
            mine = {n["id"]: n for n in self.nets}
            for n in out["nets"]:
                # Which event a squad or Command belongs to and when it starts, and which section of the ship.
                more = mine.get(n["id"], {})
                n.update({k: more[k] for k in ("event_id", "start_at", "section") if more.get(k)})
            # The players joined for a talk now, and why 7Net refused one.
            sends = {}
            for pid in self.adhoc:
                st = states.get("direct:" + pid) or {}
                sends[pid] = {"state": st.get("state"), "me": bool(st.get("me")), "error": None}
            for pid, why in self.send_errors.items():
                sends[pid] = {"state": None, "me": False, "error": why}
            e, squads = self._event_all(), None
            if e:
                rooms = [r for r in e.get("rooms") or [] if isinstance(r, str)]
                reach = [r for r in rooms if r not in self.event_errors]
                squads = {"event_id": e.get("event_id"), "sub": e.get("sub"), "start_at": e.get("start_at"), "squads": len(rooms),
                          "state": "connected" if reach and all((states.get(r) or {}).get("state") == "connected" for r in reach) else "connecting",
                          # Every squad, not only your own: talking in that one alone is not talking to all.
                          "me": bool(reach) and all((states.get(r) or {}).get("me") for r in reach),
                          "error": None if len(reach) == len(rooms) else f"{len(rooms) - len(reach)} of {len(rooms)} squads cannot be reached"}
        out.update(event_all=squads, sends=sends, mic_error=eng.get("mic_error"),
                   # A talk key on the keyboard or the stick, pressed while comms are muted: the page says so too.
                   refused=self.deaf and time.time() - self._muted_press_at < REFUSED_S)
        return out

    def _talking_to_me(self) -> dict[str, str]:
        """Who talks in your inbox now (Direct): profile id -> name. Someone talking from Comms in a
        phone's browser on 7Net joins as '<profile id>:web' (0.19.1): the same person."""
        me = self.people.get("me")
        st = ((self.engine.get("nets") or {}).get("direct:" + me) or {}) if me else {}
        return {(k[:-4] if k.endswith(":web") else k): v for k, v in (st.get("talking_ids") or {}).items()}

    def deck_payload(self) -> dict:
        """The nets for the 7Hills Deck plugin's Voice page: one talk key per net. Also, for the
        Talk to… and Who's talking keys (0.19.0): your friends and who talks where now."""
        s = self.status()
        to_me = self._talking_to_me()
        with self._lock:
            people = list(self.people.get("people") or [])
            sends = {sid: list(ids) for sid, ids in self.p["sends"].items()}
        names = {p["id"]: p.get("name") for p in people}
        nets = [{k: n.get(k) for k in ("id", "type", "label", "tag", "color", "home", "can_talk", "me", "talking", "on",
                                       "pan", "state", "people", "sub", "active", "silenced")}
                for n in s["nets"] if n.get("type") != "direct" and not n.get("placeholder")]
        # Each send binding is a talk key of its own on the deck and in Cockpit; it lights up
        # when one of its people talks to you.
        for b in s["bindings"]:
            if b["kind"] != "send":
                continue
            ids = sends.get(b["id"]) or []
            nets.append({"id": b["key"], "type": "send", "label": b["name"], "tag": None, "color": None, "home": False,
                         "can_talk": True, "me": bool(b.get("me")), "talking": [to_me[i] for i in ids if i in to_me],
                         "on": True, "pan": "both", "state": "connected", "people": len(b.get("people") or []), "sub": "Send"})
        ea = s.get("event_all")
        if ea and ea.get("binding"):
            nets.append({"id": EVENT_ALL, "type": "send", "label": "All squads", "tag": None, "color": None, "home": False,
                         "can_talk": True, "me": bool(ea.get("me")), "talking": [], "on": True, "pan": "both",
                         "state": "connected", "people": ea.get("squads") or 0, "sub": ea.get("sub") or "Event"})
        # Friends for Talk to…: who can be sent to, and who talks to you now.
        contacts = [{"id": p["id"], "name": p.get("name") or "?", "online": bool(p.get("online")),
                     "reachable": bool(p.get("reachable", True)) and not p.get("blocked"), "dnd": bool(p.get("dnd")),
                     "talking": p["id"] in to_me}
                    for p in people if p.get("friend")]
        # Who talks, newest net order: every net, then your inbox (from someone to you).
        talkers = [{"name": t, "net": n["id"], "label": n.get("label"), "type": n.get("type"), "color": n.get("color")}
                   for n in nets if n["type"] != "send" for t in (n.get("talking") or [])]
        talkers += [{"name": nm, "net": "direct", "label": "Direct", "type": "direct", "color": None, "from": pid}
                    for pid, nm in to_me.items()]
        return {
            # The active channel, for the deck's Active talk, Previous and Next keys (0.25.0).
            "active": {"on": bool(s["active"]["on"]), "net": s["active"]["net"], "label": s["active"]["label"]},
            "on": s["on"] and s["running"],
            "deaf": s["deaf"],
            "voices": s["voices"],          # the comms level, 0 to 1.5 (0.30.0)
            "me": any(n.get("me") for n in nets) or bool(self._deck),
            "can_send": bool(self.direct.get("can_send")),
            "nets": nets,
            "contacts": contacts,
            "talkers": talkers,
            "names": {k: v for k, v in names.items() if v},
        }
