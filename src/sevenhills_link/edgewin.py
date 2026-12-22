"""The Edge window: www.7hills.space/edge full-screen on a low, wide touch screen beside the game.

Built for the Corsair Xeneon Edge (2560 x 720, 32:9). 7Hills Link opens the page in a window of its
own on that screen and hands it a small bridge (window.pywebview.api) with three calls:

- edge_status(): whether the game is connected and whether the ship buttons may be pressed now
- edge_frame():  the game's newest telemetry frame, straight from this PC (the page reads it about
                 ten times a second; 7Net's copy arrives about once a second)
- edge_action(name, hold_ms): one of the nine ship buttons, sent to the game (TriggerGameAction)

Every call first checks that the window shows a page on www.7hills.space: the window can follow a
link elsewhere (the sign-in goes through Discord), and no other site may read the game or press a
button. Only the nine actions below are ever sent, only with Ship actions on (Settings -> Stream
Deck, which also writes the line the game needs in user.cfg) and only from a seat that may fly
the ship (Core.ship_actions_ok, the same rule as the Stream Deck plugin). The aUEC balance never
leaves the PC, here as in the upload.

Edge v2 (0.33.0, decided 2026-12-14, mockup "7Hills Link Edge – v2 ideas") adds, all under the same
page check (edgekit.py has the parts):

- edge_keys() / edge_key(action): the power assignment and countermeasure buttons, pressed as the
  player's own keyboard binds (the game's own actions have none of them). Only the actions in
  KEY_ACTIONS, only into Star Citizen when it is the window in front, one press per tap, at most
  one every MIN_KEY_GAP_S, each press logged. Off with Settings › Edge key presses.
- edge_lock(on): the cockpit lock; the mouse is fenced off the Edge screen while it is on.
- edge_popout(tab) / edge_status()["popouts"]: a tab in a window of its own (/edge?tab=<id>&solo=1).
- edge_diag(): why there is (no) game data, in plain words, for the page's status panel.
- edge_screens() / edge_set_screen(id, mode) / edge_identify(): which screen, filled or floating.
- edge_capture(hidden): keep the Edge windows out of screen capture (on by default: it shows where
  the player is).
- edge_typing(on): a text box on the page has focus, so the focus guard leaves the window be.
- edge_status()["warnings"] / edge_copy(text) (0.34.2): the Game tab's watch on the page, and the
  console command for sticks in another order put on the clipboard.

0.44.0 adds:

- suit actions and emotes (SUIT_ACTIONS): the member's own body, so they need no seat;
- edge_actions(): what the game itself says it takes, for the ship wheel, with how often each was
  used on this PC. The wheel may send any action in WHEEL_CATEGORIES except NEVER;
- edge_injuries() / edge_healed(part): injuries per body part from Game.log (injuries.py);
- edge_popout(tab, panel) and edge_window(key, look): one panel in a window of its own, kept on top,
  see-through, or with the mouse going through it to the game;
- edge_banner(...): a short banner over the game (overlay.py), when it is on in Settings;
- edge_find(on) / edge_clashes(): press a key or a button and see what it does (game/keyfind.py).

0.45.0: the Edge window on any screen, in any shape (decided 2026-12-21). The page lays itself out for
the window it gets, wide, ordinary or upright, so the window need not fill the Edge screen:

- edge_place(what): "window" lets it float, "fill" fills the screen it is on now, and "wide",
  "standard" or "upright" give it that shape;
- edge_grab() / edge_drag(dx, dy) / edge_stretch(dw, dh) / edge_drop(): the page's own handles. A
  window that never becomes active is not drawn while Windows itself moves it, so Link moves it;
- where each window was left is kept in edge_places.json, tabs in windows of their own included.

Focus (0.33.0): WS_EX_NOACTIVATE on the window alone was not enough, as WebView2 draws into child
windows of its own process and a tap on those activated them. Now every child window gets the
style too, again as WebView2 adds them, and a focus guard gives the focus straight back to the
game if a tap took it anyway (edgekit.FocusGuard).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time

from . import edgekit

log = logging.getLogger(__name__)

SITE = "https://www.7hills.space"
PATH = "/edge"

# The buttons on /edge's Flight tab (7Net lib/edge-bridge.ts, SHIP_ACTIONS and, from 0.34.0,
# FLIGHT_GROUPS). Nothing else is sent. All were answered OK by the game in testing (docs/TELEMETRY.md).
ALLOWED_ACTIONS = frozenset({
    "v_toggle_landing_system", "v_vtol_toggle", "v_lights", "v_master_mode_cycle",
    "v_toggle_qdrive_engagement", "v_flightready", "v_power_toggle", "v_atc_request", "v_emergency_exit",
    # Edge v3 (0.34.0): IFCS
    "v_ifcs_vector_decoupling_toggle", "v_ifcs_toggle_gforce_safety", "v_ifcs_toggle_esp",
    "v_ifcs_proximity_assist_toggle", "v_flight_advanced_hud_toggle", "v_light_amplification_toggle",
    "v_invoke_ping",
    # Power per system
    "v_power_toggle_weapons", "v_power_toggle_shields", "v_power_toggle_thrusters",
    # Operator modes, turrets, hail, docking
    "v_set_flight_mode", "v_set_guns_mode", "v_set_scan_mode", "v_set_mining_mode", "v_set_salvage_mode",
    "v_set_quantum_mode", "v_set_refuel_mode", "v_enter_remote_turret_1", "v_enter_remote_turret_2",
    "v_enter_remote_turret_3", "v_target_hail", "v_toggle_docking_request",
})
# 0.44.0: the member's own body. The game takes these by name, no key needed, and they say nothing
# about the ship, so they are not tied to a seat (Ship actions must still be on: it is what lets
# the game take actions at all).
EMOTES = ("agree", "angry", "atease", "attention", "blah", "bored", "bow", "burp", "cheer", "chicken", "clap", "come", "cry",
          "dance", "disagree", "failure", "flex", "flirt", "gasp", "gloat", "greet", "laugh", "launch", "point", "rude", "salute",
          "sit", "sleep", "smell", "taunt", "threaten", "wait", "wave", "whistle")
SUIT_ACTIONS = frozenset({"emote_" + e for e in EMOTES}
                         | {"mobiglas", "toggle_flashlight", "v_starmap", "visor_wipe", "toggleEquipHelmet"})
# The ship wheel: the categories the game sorts its own list by (ListTriggerableActions). An action
# in one of them may be sent, so a new build's controls show up without a new Link.
WHEEL_CATEGORIES = frozenset({
    "lights_controller", "seat_general", "spaceship_docking", "spaceship_general", "spaceship_mining", "spaceship_movement",
    "spaceship_power", "spaceship_quantum", "spaceship_radar", "spaceship_salvage", "spaceship_scanning",
    "spaceship_target_hailing", "spaceship_weapons",
})
# Never from Edge, whatever the game lists: what ends the ship, throws you or the cargo out, or fires.
NEVER = re.compile(r"self_destruct|eject|jettison|_attack|launch_missile|preset_fire|_axis|_abs$|_rel$|push_to_talk|ptt", re.I)
# A press repeated faster than this is a double tap, not two presses.
MIN_GAP_S = 0.25

# The key buttons (7Net lib/edge-bridge.ts, KEY_ACTIONS): pressed as the player's own keyboard binds.
KEY_ACTIONS = frozenset({
    "v_engineering_assignment_weapons_decrease", "v_engineering_assignment_weapons_increase", "v_engineering_assignment_weapons_max",
    "v_engineering_assignment_engine_decrease", "v_engineering_assignment_engine_increase", "v_engineering_assignment_engine_max",
    "v_engineering_assignment_shields_decrease", "v_engineering_assignment_shields_increase", "v_engineering_assignment_shields_max",
    "v_engineering_assignment_reset",
    "v_weapon_countermeasure_decoy_launch", "v_weapon_countermeasure_noise_launch",
})
MIN_KEY_GAP_S = 0.12

# Edge v3 (0.34.0): key buttons for controls the game's own actions lack. The action's name is
# looked up in the game's list of binds (the Game tab's catalogue): the first name it has, else
# the action whose label is the game's own words below. Pressed like KEY_ACTIONS, by button id.
KEY_BUTTONS = {
    "speed_limiter": (("v_ifcs_speed_limiter_toggle",), ("speed limiter on/off", "ifcs - speed limiter - toggle")),
    "grav_comp": (("v_ifcs_toggle_gravity_compensation",), ("ifcs - gravity compensation - toggle",)),
    "gimbal": (("v_weapon_gimbal_mode_cycle_fixed_auto", "v_weapon_gimbals_state_toggle"),
               ("cycle fixed / auto gimbal modes", "gimbal state - toggle locked / unlocked")),
    "fire_mode": (("v_weapon_change_fire_mode", "v_weapon_cycle_fire_mode"),
                  ("cycle fire mode (staggered / combined)",)),
}
# The tabs a window of their own may show (7Net app/edge/EdgeClient.tsx TABS).
TAB_IDS = frozenset({"flight", "mfd", "foot", "blueprints", "crew", "org", "chat", "nav", "map", "reach", "mining", "snare", "ai"})
# One panel in a window of its own (0.44.0): /edge?tab=<tab>&panel=<id>&solo=1.
_PANEL = re.compile(r"^[a-z][a-z0-9-]{1,23}$")


def _edge_store():
    from .paths import data_dir
    return data_dir() / "edge.json"


def load_choice() -> dict:
    """The Edge window's screen ("auto" or a screen id) and mode ("fill" or "window")."""
    try:
        d = json.loads(_edge_store().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    screen = d.get("screen") if isinstance(d.get("screen"), str) else "auto"
    mode = d.get("mode") if d.get("mode") in ("fill", "window") else "fill"
    return {"screen": screen or "auto", "mode": mode}


def save_choice(screen: str, mode: str) -> None:
    try:
        _edge_store().write_text(json.dumps({"screen": screen, "mode": mode}), encoding="utf-8")
    except OSError:
        pass


def _json(name: str) -> dict:
    from .paths import data_dir
    try:
        d = json.loads((data_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _keep(name: str, value: dict) -> None:
    from .paths import data_dir
    try:
        (data_dir() / name).write_text(json.dumps(value), encoding="utf-8")
    except OSError:
        pass


def split_key(key: str) -> tuple[str, str | None] | None:
    """"flight" -> ("flight", None), "mfd:power" -> ("mfd", "power"), anything else -> None."""
    tab, _, panel = str(key or "").partition(":")
    if tab not in TAB_IDS or (panel and not _PANEL.match(panel)):
        return None
    return tab, panel or None


def screen_id(s) -> str:
    """A screen's id: its place and size, which stay the same across starts (an index can change)."""
    return f"{getattr(s, 'x', 0)},{getattr(s, 'y', 0)},{getattr(s, 'width', 0)}x{getattr(s, 'height', 0)}"


def is_edge_screen(s) -> bool:
    w, h = getattr(s, "width", 0) or 0, getattr(s, "height", 0) or 0
    return h > 0 and w / h >= 3.0


def from_site(url: str | None) -> bool:
    """Is this a page on www.7hills.space (not a look-alike such as www.7hills.space.example.com)?"""
    u = str(url or "")
    return u == SITE or u.startswith(SITE + "/") or u.startswith(SITE + "?") or u.startswith(SITE + "#")


# Pages the Edge window may show besides /edge: the sign-in and what it passes through.
SIGN_IN_PATHS = ("/login", "/auth", "/api/auth", "/verify", "/no-access", "/blocked")
# Where the sign-in lands afterwards: the window goes straight back to /edge.
LANDING_PATHS = ("/", "/dashboard", "/start")


def where_to(url: str | None) -> str | None:
    """What the Edge window does with a page it has loaded (decided 2026-12-07: the window stays
    on /edge, so a link can never leave it with no way back):
    None      stay (an /edge page, the sign-in, or a page off the site such as Discord's sign-in)
    "back"    go back to /edge (where the sign-in lands)
    "browser" open it in the normal browser, then go back to /edge (any other page on the site)"""
    u = str(url or "")
    if not from_site(u):
        return None
    path = u[len(SITE):].split("#", 1)[0].split("?", 1)[0] or "/"
    if path == PATH or path.startswith(PATH + "/"):
        return None
    if any(path == p or path.startswith(p + "/") for p in SIGN_IN_PATHS):
        return None
    if path in LANDING_PATHS:
        return "back"
    return "browser"


TITLE = "7Hills Link Edge"
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080     # not in Alt+Tab or on the taskbar (0.34.0)
WS_EX_APPWINDOW = 0x00040000


def no_activate_style(style: int) -> int:
    """The window's extended style with WS_EX_NOACTIVATE: a click or a touch does not make it the
    active window, so the game keeps keyboard, mouse and focus (decided 2026-12-08)."""
    return (int(style) | WS_EX_NOACTIVATE) & 0xFFFFFFFF


def keep_game_in_front(title: str = TITLE, tries: int = 20) -> bool:
    """Windows only: mark the Edge window not to activate on click. Waits up to ~2 s for it to
    exist. Typing into the page then needs the on-screen keyboard; touch and mouse work."""
    import sys
    if sys.platform != "win32":
        return False
    import ctypes
    u = ctypes.windll.user32
    get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
    put = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
    for _ in range(tries):
        hwnd = u.FindWindowW(None, title)
        if hwnd:
            # 0.34.0: also a tool window, so it is left out of Alt+Tab (decided 2026-12-14).
            put(hwnd, GWL_EXSTYLE, (no_activate_style(get(hwnd, GWL_EXSTYLE)) | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW & 0xFFFFFFFF)
            # 0.33.0: WebView2's own child windows too, as it makes them (the first ten seconds,
            # then every half minute while the window is open): a tap on one of those took the game
            # out of focus.
            def children():
                i = 0
                while u.IsWindow(hwnd):
                    edgekit.no_activate_tree(hwnd)
                    time.sleep(0.25 if i < 40 else 30)
                    i += 1
            threading.Thread(target=children, name="edge-noactivate-children", daemon=True).start()
            log.info("edge window: clicks leave the game in front")
            return True
        time.sleep(0.1)
    log.warning("edge window: could not find the window to keep the game in front")
    return False


def pick_chosen(screens: list, choice: str) -> object | None:
    """The screen the player chose (Edge v2), else the automatic pick."""
    if choice and choice != "auto":
        for s in screens or []:
            if screen_id(s) == choice:
                return s
    return pick_screen(screens)


def is_main_screen(s) -> bool:
    """Windows' main screen: its corner is where the desktop's coordinates start."""
    return (getattr(s, "x", None), getattr(s, "y", None)) == (0, 0)


def main_screen(screens: list) -> object | None:
    """The screen the game is most likely on: Windows' main one, else the first that is not an Edge screen."""
    return next((s for s in screens or [] if is_main_screen(s)), None) \
        or next((s for s in screens or [] if not is_edge_screen(s)), None)


def pick_screen(screens: list) -> object | None:
    """The Edge screen: the widest one for its height, if it is at least 3:1 (32:9 is 3.56).
    None when there is no such screen; the window then opens as a normal window.
    Never Windows' main screen (0.46.0): a 32:9 monitor is as wide as an Edge screen, and the window
    lay over the game there. Whoever wants it there picks that screen in the window's top bar."""
    best, best_ratio = None, 0.0
    for s in screens or []:
        w, h = getattr(s, "width", 0) or 0, getattr(s, "height", 0) or 0
        if h <= 0 or is_main_screen(s):
            continue
        r = w / h
        if r >= 3.0 and r > best_ratio:
            best, best_ratio = s, r
    return best


MAIN = "main"        # the Edge window itself among the places and handles; the others go by their key
PLACES = ("fill", "window", "wide", "standard", "upright")


class EdgeApi:
    """What /edge may call. Only the edge_* methods are public: pywebview hands every public
    attribute of this object to the page, so everything else starts with an underscore."""

    def __init__(self, core, get_url, owner=None, key=MAIN):
        self._key = key              # which window this page is in: MAIN, or "tab" / "tab:panel"
        self._core = core
        self._get_url = get_url
        self._last_press = 0.0
        self._last_key = 0.0
        self._usage: dict | None = None
        self._owner = owner          # the EdgeWindow, for the lock, a tab's own window and the screen

    def _ok_page(self) -> bool:
        try:
            return from_site(self._get_url())
        except Exception:
            return False

    def _seat_ok(self, suit: bool = False) -> tuple[bool, str | None]:
        c = self._core
        if not c.prefs.get("ship_actions"):
            return False, "Turn on Ship actions in 7Hills Link (Settings → Stream Deck)"
        if not c.may("ship_actions"):
            return False, "Not available for your rank"
        if not suit:
            # 0.45.0: also "<pilot> has crew control off" (Core.ship_actions_why).
            why = c.ship_actions_why() if hasattr(c, "ship_actions_why") else (
                None if c.ship_actions_ok() else "Not from this seat: pilot or engineer only")
            if why:
                return False, why
        return True, None

    def edge_status(self):
        if not self._ok_page():
            return None
        from . import __version__
        stream = getattr(self._core, "stream", None)
        ok, reason = self._seat_ok()
        try:
            pills = self._core.pills()
        except Exception:
            pills = None
        return {
            "version": __version__,
            # The same pills as the main window (pills.py). None: the page keeps its own dots.
            "pills": pills,
            "game": bool(stream and stream.connected),
            "actions": bool(self._core.prefs.get("ship_actions")) and bool(stream and stream.can_trigger()),
            "seat_ok": ok,
            "reason": reason,
            # Edge v2 (0.33.0): the tabs open in windows of their own, and whether capture is hidden.
            "popouts": self._owner.popouts() if self._owner else [],
            # 0.44.0: how each window of its own lies over the game, and the banner's switch.
            "windows": self._owner.looks() if self._owner else {},
            # 0.45.0: "fill" or "window", so the page knows whether to show its handles.
            "place": self._owner.mode_of(self._key) if self._owner else None,
            "banner": bool(self._core.prefs.get("edge_banner")),
            # What the ship is short of after the hangar was asked to open, and the queue (rrr.py).
            "rrr": self._rrr(),
            "hide_capture": bool(self._core.prefs.get("edge_hide_capture")),
            # Edge v3 (0.34.0): the bottom bar's server and session time.
            "session": self._session(),
            # 0.34.2: the Game tab's watch, for a strip above the bottom bar: a flight control without
            # its stick, sticks in another order this session (with the console command), a lost stick.
            "warnings": self._warnings(),
            # 0.35.1: the demo plays only when it is on in Settings → Edge screen (off by default).
            "demo": bool(self._core.prefs.get("edge_demo")),
            # 0.40.0: auto drop-out for the Snare tab: the front's switch, and the jump that is armed.
            "dropout": self._dropout_status(),
        }

    def _rrr(self):
        r = getattr(self._core, "rrr", None)
        try:
            return r.shown() if r else None
        except Exception:  # noqa: BLE001
            return None

    def _dropout_status(self):
        d = getattr(self._core, "dropout", None)
        return d.status() if d else None

    def _warnings(self) -> list:
        try:
            return self._core.game.edge_warnings()
        except Exception:  # noqa: BLE001
            return []

    def edge_copy(self, text):
        """Puts a console command on the clipboard (0.34.2: the stick swap from the Edge strip)."""
        if not self._ok_page():
            return None
        from . import passphrase
        return {"ok": bool(passphrase.write_clipboard(str(text or "")[:200]))}

    def _session(self) -> dict | None:
        try:
            s = self._core.contracts.session()
            s["shard"] = getattr(self._core.tracker, "shard", None)
            return s
        except Exception:  # noqa: BLE001
            return None

    # ---------------------------------------------------------------- Edge v3 (0.34.0)

    def edge_contract(self):
        """The contract card: the contract you work on, from Game.log (contracts.py)."""
        if not self._ok_page():
            return None
        try:
            return {"contract": self._core.contract_card()}
        except Exception:  # noqa: BLE001
            return {"contract": None}

    def edge_contract_next(self):
        """The card's "Next" (0.39.5): show the next active contract. Changes nothing in the game."""
        if not self._ok_page():
            return None
        try:
            return {"contract": self._core.contract_next()}
        except Exception:  # noqa: BLE001
            return {"contract": None}

    def edge_loadout(self):
        """The On foot tab's loadout: what you wear and carry, from Game.log (loadout.py)."""
        if not self._ok_page():
            return None
        try:
            return {"loadout": self._core.loadout_card()}
        except Exception:  # noqa: BLE001
            return {"loadout": None}

    # ---------------------------------------------------------------- 0.44.0

    def edge_injuries(self):
        """Where you are hurt and the bed it takes, from Game.log (injuries.py)."""
        if not self._ok_page():
            return None
        inj = getattr(self._core, "injuries", None)
        return inj.snapshot() if inj else {"parts": {}, "tier": None}

    def edge_healed(self, part=None):
        """The member says a part (or all of them) is treated: the game does not log it."""
        if not self._ok_page():
            return None
        inj = getattr(self._core, "injuries", None)
        if inj:
            inj.clear(str(part) if part else None)
        return self.edge_injuries()

    def _listed(self) -> list:
        b = getattr(self._core, "bindings", None)
        try:
            return b.actions() if b else []
        except Exception:  # noqa: BLE001
            return []

    def _wheel(self, action: str) -> bool:
        """May the ship wheel send this: the game lists it, in a category for the wheel, and it is not in NEVER."""
        return not NEVER.search(action) and any(a.get("name") == action and a.get("category") in WHEEL_CATEGORIES for a in self._listed())

    def edge_actions(self):
        """What the game takes now, for the ship wheel, and how often each was used on this PC."""
        if not self._ok_page():
            return None
        if self._usage is None:
            self._usage = {str(k): int(v) for k, v in _json("edge_usage.json").items() if isinstance(v, int)}
        out = [{"name": a["name"], "category": a.get("category") or "", "hold": a.get("holdable") is True} for a in self._listed()
               if a.get("category") in WHEEL_CATEGORIES and not NEVER.search(a["name"])]
        return {"actions": out, "usage": self._usage}

    def _used(self, action: str) -> None:
        if self._usage is None:
            self._usage = {str(k): int(v) for k, v in _json("edge_usage.json").items() if isinstance(v, int)}
        self._usage[action] = self._usage.get(action, 0) + 1
        _keep("edge_usage.json", self._usage)

    def edge_window(self, key, look):
        """How a tab's or panel's own window lies over the game: {pin, opacity, through}. A window the
        mouse goes through cannot be tapped, so it is set back from the main Edge window."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may change windows"}
        if not self._owner or split_key(key) is None:
            return {"ok": False, "error": "Not an Edge window"}
        return self._owner.set_look(str(key), look)

    def edge_close(self, key):
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may close windows"}
        if self._owner and split_key(key) is not None:
            threading.Timer(0.2, self._owner.close_pop, args=(str(key),)).start()
        return {"ok": True}

    def edge_banner(self, title, text="", tone="gold", seconds=6):
        """A short banner over the game (overlay.py). Does nothing when it is off in Settings."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may show a banner"}
        b = getattr(self._core, "banner", None)
        return b.show(title, text, tone, seconds) if b else {"ok": False, "error": "Not in this version"}

    def edge_find(self, on=True):
        """Press a key, a mouse button or a stick button: what does it do? on=True starts (or goes on
        with) one listening of KeyFinder.LISTEN_S; the first press ends it. on=False stops it."""
        if not self._ok_page():
            return None
        game = getattr(self._core, "game", None)
        if not game:
            return {"state": "off"}
        return game.find_press(getattr(self._core, "channel", None) or "LIVE", bool(on))

    def edge_clashes(self):
        """Inputs with more than one action on them in the player's own binds (the Game tab's list)."""
        if not self._ok_page():
            return None
        game = getattr(self._core, "game", None)
        try:
            return {"clashes": game.clashes(getattr(self._core, "channel", None) or "LIVE") if game else []}
        except Exception:  # noqa: BLE001
            return {"clashes": []}

    def edge_mining(self, signatures=None):
        """The RS number and the scan panel off the screen (miningread.py), while the Mining tab
        asks. `signatures`: the rock signatures the page knows, so only real ones count."""
        if not self._ok_page():
            return None
        return self._core.mining.ask(signatures if isinstance(signatures, list) else None)

    def edge_frame(self):
        if not self._ok_page():
            return None
        from .core import without_uec
        stream = getattr(self._core, "stream", None)
        if not stream or not stream.connected:
            return {"frame": None, "age": None}
        frame, at, _ = stream.peek_with_time()
        return {"frame": without_uec(frame), "age": round(time.time() - at, 2) if at else None}

    def edge_voice(self):
        """The voice nets for the Edge page: one touch talk button per net, as the Stream Deck gets."""
        if not self._ok_page():
            return None
        voice = getattr(self._core, "voice", None)
        return voice.deck_payload() if voice else {"on": False, "deaf": False, "nets": []}

    def edge_ptt(self, net_id, down):
        """A touch talk button held (down) or let go on the Edge page."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may talk"}
        voice = getattr(self._core, "voice", None)
        if not voice:
            return {"ok": False, "error": "Voice is not running"}
        voice.ptt(str(net_id or ""), bool(down))
        return {"ok": True}

    def edge_net_mute(self, net_id, on=None):
        """The speaker button on a net on the Edge page (0.39.6): mute that one net for the member,
        or hear it again (on None: the other way round). The page reads the result from edge_voice()."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may change comms"}
        voice = getattr(self._core, "voice", None)
        if not voice:
            return {"ok": False, "error": "Voice is not running"}
        now = voice.set_silenced(str(net_id or ""), None if on is None else bool(on), "Edge")
        if now is None:
            return {"ok": False, "error": "No such channel"}
        return {"ok": True, "silenced": now}

    def edge_comms(self, what):
        """Mute comms and Comms - / + on the Edge page (0.30.0): "toggle", "down" or "up". The page
        shows the result from edge_voice() ("deaf", "voices") and draws its red frame from it."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may change comms"}
        voice = getattr(self._core, "voice", None)
        if not voice:
            return {"ok": False, "error": "Voice is not running"}
        w = str(what or "")
        if w == "toggle":
            voice.toggle_mute("Edge")
        elif w in ("down", "up"):
            voice.step_voices(-1 if w == "down" else 1, "Edge")
        else:
            return {"ok": False, "error": "Unknown"}
        return {"ok": True, "deaf": voice.deaf, "voices": voice.p["voices"]}

    def edge_dropout(self, what, to=None, limit_m=None, origin=None):
        """The Snare tab arms or cancels one automatic drop-out (dropout.py). Arming needs the
        front's "Auto drop-out" switch on; this page cannot switch it on."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may arm a drop-out"}
        d = getattr(self._core, "dropout", None)
        if d is None:
            return {"ok": False, "error": "Not in this version"}
        if str(what) == "cancel":
            r = d.cancel()
        elif str(what) == "arm":
            r = d.arm(to, limit_m, origin)
        else:
            r = {"ok": False, "error": "arm or cancel"}
        return {**r, "status": d.status()}

    def edge_action(self, name, hold_ms=0):
        if not self._ok_page():
            return {"ok": False, "status": "REFUSED", "error": "Only www.7hills.space may send ship actions"}
        action = str(name or "")
        suit = action in SUIT_ACTIONS
        if not suit and action not in ALLOWED_ACTIONS and not self._wheel(action):
            return {"ok": False, "status": "REFUSED", "error": "Not one of the Edge buttons"}
        ok, reason = self._seat_ok(suit)
        if not ok:
            return {"ok": False, "status": "REFUSED", "error": reason}
        now = time.time()
        if now - self._last_press < MIN_GAP_S:
            return {"ok": False, "status": "REFUSED", "error": "Too fast"}
        self._last_press = now
        stream = getattr(self._core, "stream", None)
        if not stream:
            return {"ok": False, "status": "NOT_CONNECTED", "error": "The game is not running"}
        try:
            hold = max(0, min(int(hold_ms or 0), 5000))
        except (TypeError, ValueError):
            hold = 0
        result = stream.trigger(action, hold)
        log.info("edge action %s: %s", action, result.get("status"))
        if result.get("ok"):
            self._used(action)
        return result

    # ---------------------------------------------------------------- Edge v2 (0.33.0)

    def _key_of(self, action: str) -> tuple[str | None, str | None]:
        """The keyboard key the player has for an action now: their own bind, else the game's default."""
        c = self._core
        game = getattr(c, "game", None)
        channel = getattr(c, "channel", None) or "LIVE"
        if not game:
            return None, "The Game tab is not running"
        try:
            prof = game.profile(channel)
            binds = [b for b in (prof.bindings if prof else []) if b.action == action]
            default = game.catalogue.default_input(channel, action, "kb") if game.catalogue.has(channel) else ""
        except Exception as e:
            log.debug("edge keys: %s", e)
            return None, "Could not read the keybinds"
        if not binds and not default and not game.catalogue.has(channel):
            return None, "The game's own list of binds is not loaded yet"
        return edgekit.keyboard_bind(binds, default)

    def _button_action(self, bid: str) -> str | None:
        """The game's action name for a KEY_BUTTONS id, as this game's list of binds has it."""
        names, labels = KEY_BUTTONS.get(bid, ((), ()))
        game = getattr(self._core, "game", None)
        channel = getattr(self._core, "channel", None) or "LIVE"
        cat = getattr(game, "catalogue", None) if game else None
        try:
            if cat is not None and cat.has(channel):
                for n in names:
                    if cat.action(channel, n):
                        return n
                for hit in cat.search(channel, labels[0] if labels else bid, limit=20, ui_only=False) if labels else []:
                    if (hit.get("label") or "").strip().lower() in labels and str(hit.get("name", "")).startswith("v_"):
                        return hit["name"]
                return None
        except Exception as e:  # noqa: BLE001
            log.debug("edge button %s: %s", bid, e)
        return names[0] if names else None

    def edge_keys(self):
        if not self._ok_page():
            return None
        on = bool(self._core.prefs.get("edge_keys"))
        keys = {}
        for a in sorted(KEY_ACTIONS):
            k, _why = self._key_of(a)
            keys[a] = k if k and edgekit.key_inputs(k) else None
        # Edge v3 (0.34.0): the key buttons by id, with the key each presses (None: no key bound).
        buttons = {}
        for bid in KEY_BUTTONS:
            a = self._button_action(bid)
            k = self._key_of(a)[0] if a else None
            buttons[bid] = k if k and edgekit.key_inputs(k) else None
        reason = None if on else "Edge key presses are off in 7Hills Link (Settings)"
        if on and not edgekit.IS_WINDOWS:
            on, reason = False, "Key presses work on Windows only"
        return {"on": on, "reason": reason, "keys": keys, "buttons": buttons}

    def edge_key(self, action):
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may press keys"}
        a = str(action or "")
        if a.startswith("btn:") and a[4:] in KEY_BUTTONS:
            a = self._button_action(a[4:]) or ""
            if not a:
                return {"ok": False, "error": "The game has no such control in this build"}
        elif a not in KEY_ACTIONS:
            return {"ok": False, "error": "Not one of the Edge key buttons"}
        if not self._core.prefs.get("edge_keys"):
            return {"ok": False, "error": "Edge key presses are off in 7Hills Link"}
        now = time.time()
        if now - self._last_key < MIN_KEY_GAP_S:
            return {"ok": False, "error": "Too fast"}
        key, why = self._key_of(a)
        seq = edgekit.key_inputs(key)
        if not seq:
            return {"ok": False, "error": why or ("Unknown key: " + str(key))}
        if not edgekit.game_in_front():
            return {"ok": False, "error": "Star Citizen is not the window in front"}
        self._last_key = now
        ok = edgekit.press_keys(seq)
        log.info("edge key %s: %s (%s)", a, "pressed" if ok else "failed", key)
        return {"ok": ok, "error": None if ok else "The key press did not go through"}

    def edge_lock(self, on):
        if not self._ok_page():
            return None
        if not self._owner:
            return {"ok": False, "locked": bool(on), "fenced": False}
        fenced = self._owner.lock(bool(on))
        return {"ok": True, "locked": bool(on), "fenced": fenced}

    def edge_typing(self, on):
        if not self._ok_page():
            return None
        if self._owner:
            self._owner.typing = bool(on)
        return {"ok": True}

    def edge_popout(self, tab, panel=None):
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may open windows"}
        t = str(tab or "") + (":" + str(panel) if panel else "")
        if split_key(t) is None:
            return {"ok": False, "error": "Not an Edge tab"}
        if not self._owner:
            return {"ok": False, "error": "Not in the Edge window"}
        return self._owner.popout(t)

    def edge_screens(self):
        if not self._ok_page():
            return None
        try:
            import webview
            screens = list(webview.screens)
        except Exception:
            screens = []
        choice = load_choice()
        return {
            "screens": [{"id": screen_id(s), "n": i + 1, "width": getattr(s, "width", 0), "height": getattr(s, "height", 0),
                         "x": getattr(s, "x", 0), "y": getattr(s, "y", 0), "edge": is_edge_screen(s) and not is_main_screen(s)} for i, s in enumerate(screens)],
            "current": choice["screen"],
            "mode": choice["mode"],
        }

    def edge_set_screen(self, sid, mode):
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may move the window"}
        sid = str(sid or "auto")[:60]
        mode = mode if mode in ("fill", "window") else "fill"
        save_choice(sid, mode)
        if self._owner:
            if mode == "window":
                self._owner.float_on(sid)
            # Reopened a moment later: this call comes from the window that is about to close.
            threading.Timer(0.4, self._owner.reopen).start()
        return {"ok": True}

    # ---------------------------------------------------------------- 0.45.0: any screen, any shape

    def edge_place(self, what):
        """Float, fill the screen the window is on now, or take a shape (PLACES)."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may move the window"}
        if not self._owner or str(what) not in PLACES:
            return {"ok": False, "error": "Not a place"}
        return self._owner.place(self._key, str(what))

    def edge_grab(self):
        """Takes hold of the window. `width`: how many screen pixels wide the page is, so the page can
        turn its own measure of a move into ours."""
        if not self._ok_page() or not self._owner:
            return {"ok": False}
        return self._owner.grab(self._key)

    def edge_drag(self, dx, dy):
        """The window follows the finger: dx, dy in screen pixels since edge_grab()."""
        return self._handle("drag", dx, dy)

    def edge_stretch(self, dw, dh):
        return self._handle("stretch", dw, dh)

    def edge_drop(self):
        if not self._ok_page() or not self._owner:
            return {"ok": False}
        self._owner.drop(self._key)
        return {"ok": True}

    def _handle(self, how, a, b):
        if not self._ok_page() or not self._owner:
            return {"ok": False}
        try:
            a, b = int(round(float(a))), int(round(float(b)))
        except (TypeError, ValueError, OverflowError):
            return {"ok": False}
        return {"ok": self._owner.pull(self._key, how, a, b)}

    def edge_identify(self):
        if not self._ok_page():
            return None
        if self._owner:
            threading.Thread(target=self._owner.identify, name="edge-identify", daemon=True).start()
        return {"ok": True}

    def edge_capture(self, hidden):
        if not self._ok_page():
            return None
        self._core.prefs.set("edge_hide_capture", bool(hidden))
        if self._owner:
            self._owner.apply_capture()
        return {"ok": True, "hidden": bool(hidden)}

    def edge_diag(self):
        if not self._ok_page():
            return None
        c = self._core
        facts: dict = {}
        try:
            inst = c.current() if hasattr(c, "current") else None
            channel = getattr(c, "channel", None)
            cfg = (getattr(c, "cfg_state", {}) or {}).get(channel or "", {})
            stream = getattr(c, "stream", None)
            game = getattr(c, "game", None)
            running = bool(game and channel and game.game_running(channel))
            started = edgekit.process_started(inst.folder) if (inst and running) else None
            cfg_mtime = None
            try:
                cfg_mtime = inst.user_cfg.stat().st_mtime if inst else None
            except OSError:
                cfg_mtime = None
            facts = {
                "game_found": inst is not None, "channel": channel, "running": running,
                "version": None,
                "cfg_ok": inst is not None and not cfg.get("missing"),
                "cfg_missing": list((cfg.get("missing") or {}).keys()),
                "cfg_changed_after_start": bool(started and cfg_mtime and cfg_mtime > started + 2),
                "read_lines": edgekit.read_lines_in_log(inst.folder / "Game.log") if (inst and running) else None,
                "connected": bool(stream and stream.connected),
                "port": getattr(stream, "port", None),
                "ports": list(getattr(stream, "ports", []) or []),
                "frames": round(stream.fps) if stream and getattr(stream, "fps", 0) else None,
                "stream_error": getattr(stream, "error", None) if stream else None,
                "needs_restart": bool(getattr(c, "needs_restart", False)),
                "place_only": bool(getattr(c, "place_only", False)),
            }
        except Exception as e:
            log.debug("edge diag: %s", e)
        checks, fix = edgekit.diag_checks(facts)
        return {"checks": checks, "fix": fix, "hide_capture": bool(c.prefs.get("edge_hide_capture"))}


class EdgeWindow:
    """Opens and closes the Edge window, and since 0.33.0 the tabs given windows of their own.
    pywebview allows windows to be made after start()."""

    def __init__(self, core):
        self._core = core
        self._window = None
        self.error: str | None = None
        self.screen_found: bool | None = None
        self._pops: dict[str, object] = {}       # tab, or tab:panel -> its own window
        # How each lies over the game, kept for the next time (0.44.0). "Goes through" is never kept:
        # a window that cannot be tapped must be asked for each time.
        self._looks: dict[str, dict] = {k: {**edgekit.look_of(v), "through": False} for k, v in _json("edge_windows.json").items()
                                        if split_key(k) is not None}
        # Where each window was left (0.45.0), and the place one had when it was taken hold of.
        self._places: dict[str, tuple] = {k: r for k, v in _json("edge_places.json").items()
                                          if (k == MAIN or split_key(k) is not None) and (r := edgekit.good_rect(v))}
        self._held: dict[str, tuple] = {}
        self._later: dict[str, threading.Timer] = {}
        self._mode = "fill"
        self._fence = edgekit.Fence()
        self.locked = False
        self.typing = False
        self._guard = edgekit.FocusGuard(self._guarded_titles)

    @property
    def is_open(self) -> bool:
        return self._window is not None

    def _guarded_titles(self) -> list[str]:
        if self.typing or not self._core.prefs.get("edge_focus_guard"):
            return []
        return [TITLE] + [pop_title(t) for t in list(self._pops)]

    def _attach(self, w, home: str, title: str, on_closed=None, key: str = MAIN) -> None:
        """What every Edge window does: stays on its page, keeps the game in front, hides from capture,
        and is where it was left when it floats."""
        def closed(*_):
            if on_closed:
                on_closed()
        w.events.closed += closed

        # The window stays on its page: any other page on the site opens in the normal browser.
        def loaded(*_):
            try:
                url = w.get_current_url()
                what = where_to(url)
                if what is None:
                    return
                if what == "browser":
                    import webbrowser
                    log.info("edge window: opening %s in the browser", url)
                    webbrowser.open(url)
                w.load_url(home)
            except Exception as e:
                log.debug("edge window: page check failed: %s", e)
        try:
            w.events.loaded += loaded
        except Exception:
            pass

        # Clicking the Edge screen must not take the game out of focus, and screen capture does not see it.
        def shown(*_):
            def run():
                keep_game_in_front(title)
                self._put_back(key)
                self.apply_capture()
                self._guard.start()
            threading.Thread(target=run, name="edge-noactivate", daemon=True).start()
        try:
            w.events.shown += shown
        except Exception:
            pass

    def open(self) -> None:
        if self._window is not None:
            try:
                self._window.show()
            except Exception:
                pass
            return
        import webview
        choice = load_choice()
        try:
            screen = pick_chosen(list(webview.screens), choice["screen"])
        except Exception:
            screen = None
        self.screen_found = screen is not None
        holder: dict = {}
        api = EdgeApi(self._core, lambda: holder["w"].get_current_url() if holder.get("w") else None, owner=self)
        kw = dict(url=SITE + PATH, js_api=api, background_color="#0D0D0D")
        small = (edgekit.MIN_W, edgekit.MIN_H)
        self._mode = "fill" if screen is not None and choice["mode"] == "fill" else "window"
        if self._mode == "fill":
            kw.update(screen=screen, x=screen.x, y=screen.y, width=screen.width, height=screen.height, fullscreen=True)
        elif screen is not None:
            w_, h_ = min(screen.width, 1600), min(screen.height, 500)
            kw.update(screen=screen, x=screen.x + 40, y=screen.y + 40, width=w_, height=h_, min_size=small)
        else:
            kw.update(width=1280, height=760, min_size=small)
        try:
            w = webview.create_window(TITLE, **kw)
        except Exception as e:
            self.error = str(e)[:200]
            log.warning("could not open the Edge window: %s", e)
            return
        holder["w"] = w
        self._window = w
        self.error = None

        def gone():
            self._window = None
            self.lock(False)
            # The main window is where a window the mouse goes through is set back: never leave one
            # that cannot be reached.
            for key in list(self._pops):
                if self._looks.get(key, {}).get("through"):
                    self.set_look(key, {**self._looks[key], "through": False})
        self._attach(w, SITE + PATH, TITLE, gone)
        self._watch(w, MAIN)

    def close(self) -> None:
        w, self._window = self._window, None
        self.lock(False)
        for t in list(self._pops):
            self._close_pop(t)
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass
        self._guard.stop()

    def reopen(self) -> None:
        """Close and open again, on the screen and in the mode now chosen (edge.json)."""
        w, self._window = self._window, None
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass
        time.sleep(0.3)
        self.open()

    # ---- any screen, any shape (0.45.0)

    def _hwnd(self, key: str):
        return edgekit.find_window(TITLE if key == MAIN else pop_title(key))

    def mode_of(self, key: str) -> str:
        return self._mode if key == MAIN else "window"

    def _watch(self, w, key: str) -> None:
        """Keeps the place after Windows itself has moved or resized the window (its title bar, its edges)."""
        def moved(*_):
            t = self._later.pop(key, None)
            if t:
                t.cancel()
            t = self._later[key] = threading.Timer(0.8, self._keep_place, args=(key,))
            t.daemon = True
            t.start()
        for name in ("moved", "resized"):
            try:
                event = getattr(w.events, name)
                event += moved
            except Exception:
                pass

    def _put_back(self, key: str) -> None:
        """A floating window goes where it was left, when that is still on a screen."""
        rect = self._places.get(key)
        if self.mode_of(key) != "window" or not rect:
            return
        if edgekit.still_seen(rect, [m["work"] for m in edgekit.monitors()]):
            edgekit.move_window(self._hwnd(key), rect)

    def grab(self, key: str) -> dict:
        hwnd = self._hwnd(key) if self.mode_of(key) == "window" else None
        rect = edgekit.window_rect(hwnd)
        if not rect:
            return {"ok": False}
        self._held[key] = rect
        return {"ok": True, "width": edgekit.client_width(hwnd)}

    def pull(self, key: str, how: str, a: int, b: int) -> bool:
        """Moves ("drag") or resizes ("stretch") from where the window was taken hold of."""
        rect = self._held.get(key)
        if not rect or max(abs(a), abs(b)) > 60000:
            return False
        left, top, right, bottom = rect
        if how == "drag":
            to = (left + a, top + b, right + a, bottom + b)
        else:
            to = (left, top, max(left + edgekit.MIN_W, right + a), max(top + edgekit.MIN_H, bottom + b))
        return edgekit.move_window(self._hwnd(key), to)

    def drop(self, key: str) -> None:
        """Lets go, and keeps the place for next time."""
        self._held.pop(key, None)
        self._keep_place(key)

    def _keep_place(self, key: str) -> None:
        if self.mode_of(key) != "window":
            return
        rect = edgekit.good_rect(edgekit.window_rect(self._hwnd(key)))
        # A minimised window stands far off every screen: not a place to come back to.
        if rect and rect != self._places.get(key) and rect[0] > -30000:
            self._places[key] = rect
            _keep("edge_places.json", {k: list(v) for k, v in self._places.items()})

    def float_on(self, sid: str) -> None:
        """The member picked a screen for the floating window: a place kept on another one gives way."""
        rect = self._places.get(MAIN)
        if not rect or sid == "auto":
            return
        if self._screen_choice(edgekit.monitor_of(rect, edgekit.monitors())) != sid:
            self._places.pop(MAIN, None)
            _keep("edge_places.json", {k: list(v) for k, v in self._places.items()})

    def _screen_choice(self, monitor: dict | None) -> str:
        """The id edge.json keeps for the screen a window is on, as edge_screens() names it."""
        try:
            import webview
            screens = list(webview.screens)
        except Exception:
            screens = []
        left, top = monitor["rect"][:2] if monitor else (None, None)
        s = next((s for s in screens if (getattr(s, "x", 0), getattr(s, "y", 0)) == (left, top)), None)
        return screen_id(s) if s is not None else load_choice()["screen"]

    def place(self, key: str, what: str) -> dict:
        rect = edgekit.window_rect(self._hwnd(key))
        monitor = edgekit.monitor_of(rect, edgekit.monitors())
        if what in edgekit.SHAPES:
            if not monitor:
                return {"ok": False, "error": "Windows did not say which screen the window is on"}
            to = edgekit.shape_rect(monitor["work"], what)
            if self.mode_of(key) == "window":
                ok = edgekit.move_window(self._hwnd(key), to)
                self.drop(key)
                return {"ok": ok}
            self._places[key] = to
            _keep("edge_places.json", {k: list(v) for k, v in self._places.items()})
            what = "window"
        if key != MAIN:
            if what == "fill" and monitor:
                ok = edgekit.move_window(self._hwnd(key), monitor["work"])
                self.drop(key)
                return {"ok": ok}
            return {"ok": True}
        if what == self._mode:
            return {"ok": True}
        # A window's frame is made with the window, so filling or floating opens it anew. This call
        # comes from the page in the window that is about to close: answer first.
        save_choice(self._screen_choice(monitor), what)
        threading.Timer(0.4, self.reopen).start()
        return {"ok": True, "reopens": True}

    # ---- a tab in a window of its own

    def popouts(self) -> list[str]:
        return sorted(self._pops)

    def popout(self, tab: str) -> dict:
        if tab in self._pops:
            try:
                self._pops[tab].show()
            except Exception:
                pass
            return {"ok": True}
        import webview
        name, panel = split_key(tab) or (tab, None)
        url = SITE + PATH + "?tab=" + name + ("&panel=" + panel if panel else "") + "&solo=1"
        try:
            main = main_screen(list(webview.screens))
        except Exception:
            main = None
        holder: dict = {}
        api = EdgeApi(self._core, lambda: holder["w"].get_current_url() if holder.get("w") else None, owner=self, key=tab)
        kw = dict(url=url, js_api=api, background_color="#0D0D0D", resizable=True,
                  **(dict(width=560, height=420, min_size=(260, 160)) if panel else dict(width=1100, height=520, min_size=(edgekit.MIN_W, edgekit.MIN_H))))
        if main is not None:
            kw.update(screen=main, x=main.x + 80, y=main.y + 80)
        try:
            w = webview.create_window(pop_title(tab), **kw)
        except Exception as e:
            log.warning("could not open the %s window: %s", tab, e)
            return {"ok": False, "error": str(e)[:200]}
        holder["w"] = w
        self._pops[tab] = w
        self._attach(w, url, pop_title(tab), lambda: self._pops.pop(tab, None), key=tab)
        self._watch(w, tab)
        if self._looks.get(tab):
            threading.Thread(target=self._look_when_shown, args=(tab,), name="edge-look", daemon=True).start()
        log.info("edge: %s in a window of its own", tab)
        return {"ok": True}

    def looks(self) -> dict:
        """The open windows' looks, for the page."""
        return {k: self._looks.get(k) or edgekit.look_of(None) for k in list(self._pops)}

    def set_look(self, key: str, look) -> dict:
        look = edgekit.look_of(look)
        self._looks[key] = look
        _keep("edge_windows.json", {k: {**v, "through": False} for k, v in self._looks.items()})
        done = edgekit.apply_look(edgekit.find_window(pop_title(key)), look) if key in self._pops else False
        return {"ok": True, "applied": done, "look": look}

    def _look_when_shown(self, key: str) -> None:
        """A look kept from last time, once Windows has made the window."""
        for _ in range(30):
            hwnd = edgekit.find_window(pop_title(key))
            if hwnd:
                time.sleep(0.3)          # after keep_game_in_front has set its own style
                edgekit.apply_look(hwnd, self._looks[key])
                return
            if not edgekit.IS_WINDOWS:
                return
            time.sleep(0.1)

    def close_pop(self, key: str) -> None:
        self._close_pop(key)

    def _close_pop(self, tab: str) -> None:
        w = self._pops.pop(tab, None)
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass

    # ---- the cockpit lock, capture and identify

    def lock(self, on: bool) -> bool:
        self.locked = bool(on)
        rect = edgekit.window_rect(edgekit.find_window(TITLE)) if on else None
        return self._fence.set(on, rect)

    def apply_capture(self) -> None:
        hidden = bool(self._core.prefs.get("edge_hide_capture"))
        for title in [TITLE] + [pop_title(t) for t in list(self._pops)]:
            edgekit.set_capture_hidden(edgekit.find_window(title), hidden)

    def identify(self) -> None:
        """Each screen's number on it for three seconds."""
        try:
            import webview
            screens = list(webview.screens)
        except Exception:
            return
        wins = []
        for i, s in enumerate(screens):
            html = ("<html><body style='margin:0;background:#0D0D0D;color:#F0B443;display:flex;align-items:center;"
                    "justify-content:center;height:100vh;font:700 120px sans-serif'>" + str(i + 1) + "</body></html>")
            try:
                wins.append(webview.create_window("7Hills Link screen " + str(i + 1), html=html, screen=s,
                                                  x=s.x + s.width // 2 - 110, y=s.y + s.height // 2 - 90, width=220, height=180,
                                                  frameless=True, on_top=True, focus=False))
            except Exception as e:
                log.debug("identify: %s", e)
        time.sleep(3)
        for w in wins:
            try:
                w.destroy()
            except Exception:
                pass

    def status(self) -> dict:
        return {"open": self.is_open, "screen_found": self.screen_found, "mode": self._mode, "error": self.error,
                "popouts": self.popouts(), "locked": self.locked}


def pop_title(tab: str) -> str:
    name, _, panel = tab.partition(":")
    return TITLE + " · " + name.capitalize() + (" · " + panel.replace("-", " ").capitalize() if panel else "")
