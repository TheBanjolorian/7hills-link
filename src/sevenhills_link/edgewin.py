"""Cockpit, Link's second window: www.7hills.space/edge beside Link, over the game or on an Edge screen.

It was called the Edge window until 0.47.0 (renamed 2026-12-23: most members have no Edge, and on a
Windows PC the word is Microsoft's browser). The files, the settings and the bridge keep the old word,
so what a PC has kept still counts and older pages still work. When it shows, and where, is cockpit.py.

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
  one every MIN_KEY_GAP_S, each press logged. Off with Settings › Cockpit › Key presses.
- edge_lock(on): the cockpit lock; the mouse is fenced off the Edge screen while it is on.
- edge_popout(tab) / edge_status()["popouts"]: a tab in a window of its own (/edge?tab=<id>&solo=1).
- edge_diag(): why there is (no) game data, in plain words, for the page's status panel.
- edge_screens() / edge_set_screen(id, mode) / edge_identify(): which screen, filled or floating.
- edge_capture(hidden): keep Cockpit's windows out of screen capture (on by default: it shows where
  the player is).
- edge_typing(on): a text box on the page is written in: the window has the keyboard until it is not,
  and then the game gets it back (0.63.1; before, only the focus guard left the window be).
- edge_status()["warnings"] / edge_copy(text) (0.34.2): Assist's watch on the page, and the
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

0.45.0: the window on any screen, in any shape (decided 2026-12-21). The page lays itself out for
the window it gets, wide, ordinary or upright, so the window need not fill the Edge screen:

- edge_place(what): "window" lets it float, "fill" fills the screen it is on now, and "wide",
  "standard" or "upright" give it that shape;
- edge_grab() / edge_drag(dx, dy) / edge_stretch(dw, dh) / edge_drop(): the page's own handles. A
  window that never becomes active is not drawn while Windows itself moves it, so Link moves it;
- where each window was left is kept in edge_places.json, tabs in windows of their own included.

0.48.0 (decided 2026-12-23): Cockpit is a part of Link.

- edge_hide(): hides the window. Link's front page then has a card that brings it back;
- edge_sign_in() / edge_account(user_id) / edge_proof(code): the page is signed in with this PC's own
  key (cockpitlogin.py), so the member never signs in twice;
- the window's ✕ hides it too. Hidden, it is ready to come back; after five minutes it is closed;
- without the game it is an ordinary window that can be typed in; with it, it is as below.

0.54.0 (decided 2026-12-25): the talk panel on Chat, a button to hold for every channel and player.

- edge_talk(id, down): a channel, one player ("to:<profile id>") or all squads ("event:all"). Said
  again every second while it is held, and let go by itself when that stops;
- edge_people(): the players the panel may list;
- edge_voice() also has the event of each event channel, the players that are joined for a talk, all
  squads, a fault on the microphone, and whether a talk key was just pressed while comms are muted.

Focus (0.33.0): WS_EX_NOACTIVATE on the window alone was not enough, as WebView2 draws into child
windows of its own process and a tap on those activated them. Now every child window gets the
style too, again as WebView2 adds them, and a focus guard gives the focus straight back to the
game if a tap took it anyway (edgekit.FocusGuard).
"""

from __future__ import annotations

import json
import logging
import queue
import re
import threading
import time
import urllib.parse
from types import SimpleNamespace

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
# Never from Cockpit, whatever the game lists: what ends the ship, throws you or the cargo out, or fires.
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
# looked up in the game's list of binds (game/catalogue.py): the first name it has, else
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
TAB_IDS = frozenset({"flight", "mfd", "foot", "blueprints", "crew", "org", "chat", "nav", "map", "reach", "mining", "snare", "ai", "fight"})
# One panel in a window of its own (0.44.0): /edge?tab=<tab>&panel=<id>&solo=1.
_PANEL = re.compile(r"^[a-z][a-z0-9-]{1,23}$")


def _edge_store():
    from .paths import data_dir
    return data_dir() / "edge.json"


def load_choice() -> dict:
    """Cockpit's screen ("auto" or a screen id) and mode ("fill" or "window"). "auto" with "fill" is
    an Edge screen when there is one, else a floating window."""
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


# Pages Cockpit may show besides /edge: the sign-in and what it passes through.
SIGN_IN_PATHS = ("/login", "/auth", "/api/auth", "/verify", "/no-access", "/blocked")
# Where the sign-in lands afterwards: the window goes straight back to /edge.
LANDING_PATHS = ("/", "/dashboard", "/start")
# Where the page is signed in with this PC's own key (0.48.0, cockpitlogin.py).
SIGN_IN = "/auth/cockpit"


def _path_of(url: str) -> str:
    return url[len(SITE):].split("#", 1)[0].split("?", 1)[0] or "/"


def where_to(url: str | None) -> str | None:
    """What Cockpit does with a page it has loaded (decided 2026-12-07: the window stays on /edge,
    so a link can never leave it with no way back):
    None      stay (an /edge page, the sign-in, or a page off the site such as Discord's sign-in)
    "back"    go back to /edge (where the sign-in lands)
    "sign_in" 7Net asks who this is: Link signs the window in itself (0.48.0). Not when the member
              chose to sign in with Discord here, the way out when Link's own way fails
    "browser" open it in the normal browser, then go back to /edge (any other page on the site)"""
    u = str(url or "")
    if not from_site(u):
        return None
    path = _path_of(u)
    if path == PATH or path.startswith(PATH + "/"):
        return None
    if path == "/login":
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
        return None if q.get("discord") == ["1"] else "sign_in"
    if any(path == p or path.startswith(p + "/") for p in SIGN_IN_PATHS):
        return None
    if path in LANDING_PATHS:
        return "back"
    return "browser"


def sign_in_url(home: str) -> str:
    """The page that signs the window in with this PC's key and then goes on to `home`, an /edge page."""
    return SITE + SIGN_IN + "?next=" + urllib.parse.quote(home[len(SITE):] or PATH, safe="")


def wants_keyboard(url: str | None) -> bool:
    """Is this a sign-in form, on 7Net or off it (Discord)? Then the window may take the keyboard."""
    u = str(url or "")
    return u.startswith("https://") and (not from_site(u) or _path_of(u) == "/login")


# The first click in a window that is not in front brings it there, and Windows then gives the focus to the
# first button on the page instead of the text box that was clicked (seen in the build, 2026-12-23). The box
# gets it back.
KEEP_CLICKED = """(() => {
  let box = null, at = 0
  addEventListener('pointerdown', e => { box = e.target.closest && e.target.closest('input, textarea, select, [contenteditable]'); at = Date.now() }, true)
  addEventListener('focusin', e => { if (box && e.target !== box && Date.now() - at < 600) { const b = box; box = null; b.focus() } }, true)
})()"""


def stay_home(w, home: str, page=None) -> None:
    """The window stays on its page: any other page on the site opens in the normal browser. page: told every address."""
    def loaded(*_):
        try:
            url = w.get_current_url()
            if page:
                page(url)
            what = where_to(url)
            if what is None:
                w.evaluate_js(KEEP_CLICKED)
                return
            if what == "browser":
                import webbrowser
                log.info("cockpit: opening %s in the browser", url)
                webbrowser.open(url)
            w.load_url(sign_in_url(home) if what == "sign_in" else home)
        except Exception as e:
            log.debug("cockpit: page check failed: %s", e)
    try:
        w.events.loaded += loaded
    except Exception:
        pass


def has_voice(w) -> bool:
    """Is the member in a VC channel in this very window (0.65.0)? 7Net's page marks itself (components/talk/talkVoice.ts)."""
    try:
        return bool(from_site(w.get_current_url()) and w.evaluate_js("document.documentElement.hasAttribute('data-vc')"))
    except Exception:
        return False


TITLE = "7Hills Link Cockpit"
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


def pick_chosen(screens: list, choice: str, mm: dict | None = None) -> object | None:
    """The screen the player chose (Edge v2), else the automatic pick."""
    if choice and choice != "auto":
        for s in screens or []:
            if screen_id(s) == choice:
                return s
    return pick_screen(screens, mm)


def is_main_screen(s) -> bool:
    """Windows' main screen: its corner is where the desktop's coordinates start."""
    return (getattr(s, "x", None), getattr(s, "y", None)) == (0, 0)


def main_screen(screens: list) -> object | None:
    """The screen the game is most likely on: Windows' main one, else the first that is not an Edge screen."""
    return next((s for s in screens or [] if is_main_screen(s)), None) \
        or next((s for s in screens or [] if not is_edge_screen(s)), None)


def pick_screen(screens: list, mm: dict | None = None) -> object | None:
    """The Edge screen: the widest one for its height, if it is at least 3:1 (32:9 is 3.56).
    None when there is no such screen; the window then opens as a normal window.
    Never Windows' main screen (0.46.0): a 32:9 monitor is as wide as an Edge screen, and the window
    lay over the game there. Nor such a monitor beside the main one (0.48.0, when Cockpit began to
    move in by itself): `mm` has how wide each screen is, by its corner, and edgekit.desk_strip()
    tells them apart. Whoever wants it on such a screen picks it in the window's top bar."""
    best, best_ratio = None, 0.0
    for s in screens or []:
        w, h = getattr(s, "width", 0) or 0, getattr(s, "height", 0) or 0
        if is_main_screen(s) or not edgekit.desk_strip(w, h, (mm or {}).get((getattr(s, "x", 0), getattr(s, "y", 0)))):
            continue
        if w / h > best_ratio:
            best, best_ratio = s, w / h
    return best


def screens_now() -> tuple[list, dict]:
    """The screens there are, and how many millimetres wide each is, by its corner. Windows is asked
    itself; pywebview's list, on other systems, does not say how large they are."""
    seen = edgekit.monitors()
    if seen:
        screens = [SimpleNamespace(x=a, y=b, width=c - a, height=d - b) for a, b, c, d in (m["rect"] for m in seen)]
        # Only a low, wide one has to be measured.
        return screens, {(s.x, s.y): edgekit.screen_mm(m.get("device")) for s, m in zip(screens, seen) if is_edge_screen(s)}
    try:
        import webview
        return list(webview.screens), {}
    except Exception:
        return [], {}


def monitor_id(monitor: dict) -> str:
    """screen_id() for one of edgekit's screens."""
    a, b, c, d = monitor["rect"]
    return screen_id(SimpleNamespace(x=a, y=b, width=c - a, height=d - b))


MAIN = "main"        # Cockpit itself among the places and handles; the others go by their key
PLAY = "game"        # its other place: over the game (0.48.0)
LINK = "link"        # Link's own window, kept too so that the two still stand side by side next time
PANE = "talk-pane"   # Talk inside Link's own window (0.65.0, talkpane.py): no place and no look of its own
PLACES = ("fill", "window", "wide", "standard", "upright")


VC_OPEN_S = 60.0            # a VC channel pressed in Link's window, for Cockpit to open on: it may have to start first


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
            # 0.60.0: Link can show the fight in a window of its own, and where SPLASH may pop up (killfeed.py):
            # the page gets its moving pictures ready only then.
            "kills": [p for p in ("edge", "float", "live") if self._core.prefs.get("kill_" + p)],
            # What the ship is short of after the hangar was asked to open, and the queue (rrr.py).
            "rrr": self._rrr(),
            "hide_capture": bool(self._core.prefs.get("edge_hide_capture")),
            # Edge v3 (0.34.0): the bottom bar's server and session time.
            "session": self._session(),
            # 0.34.2: Assist's watch, for a strip above the bottom bar: a flight control without
            # its stick, sticks in another order this session (with the console command), a lost stick.
            "warnings": self._warnings(),
            # 0.35.1: the demo plays only when it is on in Settings → Cockpit (off by default).
            "demo": bool(self._core.prefs.get("edge_demo")),
            # 0.40.0: auto drop-out for the Snare tab: the front's switch, and the jump that is armed.
            "dropout": self._dropout_status(),
            # 0.63.0: why the map has no exact position of you, or "ok" (core.position_state).
            "position": self._position_state(),
            # 0.64.0: a VC channel that was pressed in Link's own window: told once, to the window that shows it.
            "open_vc": self._owner.take_vc(self._key) if self._owner else None,
        }

    def _position_state(self):
        try:
            return self._core.position_state()
        except Exception:  # noqa: BLE001
            return None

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
        mouse goes through cannot be tapped, so it is set back from Cockpit itself."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may change windows"}
        if not self._owner or split_key(key) is None:
            return {"ok": False, "error": "Not a Cockpit window"}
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
        """Inputs with more than one action on them in the player's own binds (actionmaps.conflicts)."""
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
        """The voice nets for the page: one touch talk button per net, as the Stream Deck gets, and what the
        talk panel on Chat needs beside them (0.54.0)."""
        if not self._ok_page():
            return None
        voice = getattr(self._core, "voice", None)
        return voice.page_payload() if voice else {"on": False, "deaf": False, "nets": []}

    def edge_ptt(self, net_id, down):
        """A touch talk button held (down) or let go on the page."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may talk"}
        voice = getattr(self._core, "voice", None)
        if not voice:
            return {"ok": False, "error": "Voice is not running"}
        voice.ptt(str(net_id or ""), bool(down))
        return {"ok": True}

    def edge_talk(self, net_id, down):
        """The same for the talk panel (0.54.0): a channel, one player ("to:<profile id>") or all squads
        ("event:all"). The page says it again every second while the button is held; when that stops
        Link lets go by itself, so a page that is lost never leaves the microphone open."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may talk"}
        voice = getattr(self._core, "voice", None)
        if not voice:
            return {"ok": False, "error": "Voice is not running"}
        voice.page_ptt(str(net_id or ""), bool(down))
        return {"ok": True}

    def edge_step(self, by):
        """The arrows beside the talk button on the page (0.64.0): the next (1) or the previous (-1) active channel,
        as with the keys in the game."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may change the channel"}
        voice = getattr(self._core, "voice", None)
        if not voice or by not in (1, -1):
            return {"ok": False, "error": "Voice is not running"}
        return {"ok": bool(voice.step_active(int(by)))}

    def edge_people(self):
        """The players the talk panel may list (0.54.0). It asks every ten seconds while it is open."""
        if not self._ok_page():
            return None
        voice = getattr(self._core, "voice", None)
        return {"people": voice.page_people() if voice else None}

    def edge_net_mute(self, net_id, on=None):
        """The speaker button on a net on the page (0.39.6): mute that one net for the member,
        or hear it again (on None: the other way round). The page reads the result from edge_voice()."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may change comms"}
        voice = getattr(self._core, "voice", None)
        if not voice:
            return {"ok": False, "error": "Voice is not running"}
        now = voice.set_silenced(str(net_id or ""), None if on is None else bool(on), "Cockpit")
        if now is None:
            return {"ok": False, "error": "No such channel"}
        return {"ok": True, "silenced": now}

    def edge_comms(self, what):
        """Mute comms and Comms - / + on the page (0.30.0): "toggle", "down" or "up". The page
        shows the result from edge_voice() ("deaf", "voices") and draws its red frame from it."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may change comms"}
        voice = getattr(self._core, "voice", None)
        if not voice:
            return {"ok": False, "error": "Voice is not running"}
        w = str(what or "")
        if w == "toggle":
            voice.toggle_mute("Cockpit")
        elif w in ("down", "up"):
            voice.step_voices(-1 if w == "down" else 1, "Cockpit")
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
            return {"ok": False, "status": "REFUSED", "error": "Not one of Cockpit's buttons"}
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
            return None, "7Hills Link cannot read the bindings right now"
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
        reason = None if on else "Key presses are off in 7Hills Link (Settings, Cockpit)"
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
            return {"ok": False, "error": "Not one of Cockpit's key buttons"}
        if not self._core.prefs.get("edge_keys"):
            return {"ok": False, "error": "Key presses are off in 7Hills Link"}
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
            self._owner.type_in(self._key, bool(on))
        return {"ok": True}

    def edge_popout(self, tab, panel=None):
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may open windows"}
        t = str(tab or "") + (":" + str(panel) if panel else "")
        if split_key(t) is None:
            return {"ok": False, "error": "Not one of Cockpit's tabs"}
        if not self._owner:
            return {"ok": False, "error": "Not in Cockpit"}
        return self._owner.popout(t)

    # ---------------------------------------------------------------- 0.48.0: hidden, and signed in by Link

    def edge_hide(self):
        """Hide Cockpit in the window's own menu: on an Edge screen the window has no ✕."""
        if not self._ok_page() or not self._owner or self._key != MAIN:
            return {"ok": False}
        # A moment later: this call comes from the window that is about to go.
        threading.Timer(0.2, self._owner.asked_to_hide).start()
        return {"ok": True}

    def edge_sign_in(self, again=False):
        """The page needs a sign-in: {state: "code" | "wait" | "browser" | "error"} (cockpitlogin.py).
        It asks again until there is a code. `again`: the member pressed "Try again"."""
        if not self._ok_page():
            return None
        s = getattr(self._core, "signin", None)
        return s.ask(bool(again)) if s else {"state": "error", "error": "Not in this version"}

    def edge_account(self, user_id):
        """Who the page is signed in as: {other: true} when that is not the member Link is linked to,
        {ask} when this PC still has to be confirmed and this window can do it."""
        if not self._ok_page():
            return None
        s = getattr(self._core, "signin", None)
        return s.account(str(user_id or "")) if s else {}

    def edge_proof(self, code):
        """The proof 7Net gave the signed-in page, for Link to hand in with its key."""
        if not self._ok_page():
            return {"ok": False, "error": "Only www.7hills.space may confirm this PC"}
        s = getattr(self._core, "signin", None)
        why = s.take(str(code or "")) if s else "Not in this version"
        return {"ok": why is None, "error": why}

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
    """Cockpit's window: made, shown, hidden, placed and closed, and since 0.33.0 the tabs given
    windows of their own. When it should show is cockpit.py's to say. pywebview allows windows to be
    made after start()."""

    def __init__(self, core):
        self._core = core
        self._window = None
        self.error: str | None = None
        self.screen_found: bool | None = None
        self.link = None             # Link's own window (cockpit.LinkWindow), to stand beside
        self.pane = None             # Talk in Link's own window (talkpane.TalkPane)
        self.on_hide = None          # called when the member hides the window from the window: how ("cross" or "menu")
        self._making = threading.RLock()
        self._hidden_at: float | None = None     # hidden since, None while it shows
        self._turning = False        # closed for a moment, to come back on another screen or in another frame
        self._leaving = None         # the window Link closes itself: its ✕ must not hide it instead
        self._screen: str | None = None          # the screen it fills
        self._game: tuple | None = None          # the screen the game is on while it runs
        self._top: bool | None = False           # lies over the game now; None: just shown, not looked at yet
        self._loose: tuple | None = None         # a place that was only made up for now, not one to keep
        self._keyboard = False       # the page is a sign-in form: it may take the keyboard
        self._pops: dict[str, object] = {}       # tab, or tab:panel -> its own window
        # How each lies over the game, kept for the next time (0.44.0). "Goes through" is never kept:
        # a window that cannot be tapped must be asked for each time.
        self._looks: dict[str, dict] = {k: {**edgekit.look_of(v), "through": False} for k, v in _json("edge_windows.json").items()
                                        if split_key(k) is not None}
        # Where each window was left (0.45.0), and the place one had when it was taken hold of.
        self._places: dict[str, tuple] = {k: r for k, v in _json("edge_places.json").items()
                                          if (k in (MAIN, PLAY, LINK) or split_key(k) is not None) and (r := edgekit.good_rect(v))}
        self._held: dict[str, tuple] = {}
        self._later: dict[str, threading.Timer] = {}
        self._mode = "fill"
        self._vc_words: queue.SimpleQueue = queue.SimpleQueue()
        self._vc_teller: threading.Thread | None = None
        self._vc_open: tuple[str, float, str] | None = None
        self._fence = edgekit.Fence()
        self.locked = False
        self.typing = ""             # the window a text box is written in now (MAIN, or a key of _pops)
        self._guard = edgekit.FocusGuard(self._guarded_titles)

    @property
    def is_open(self) -> bool:
        """Can the member see it, or is it on its way back from another screen?"""
        return self._turning or (self._window is not None and self._hidden_at is None)

    def type_in(self, key: str, on: bool) -> None:
        """A text box in this window was tapped, or left (0.63.1). During the game no window here can be
        the active one, so what was typed went to the game: a box had a cursor and took no letters. While
        one is written in its window is an ordinary one, in front; after it the game has the keyboard again.
        Talk in Link's own window needs none of it: that one is an ordinary window all the time."""
        if key == PANE:
            return
        if not on and self.typing != key:
            return                       # the box that is written in is in another window
        self.typing = key if on else ""
        if not self._game:
            return
        hwnd = self._hwnd(key)
        if on:
            edgekit.no_activate_tree(hwnd, False)
            edgekit.give_focus(hwnd)
            return
        # Only from our own window: one the member went on to by themself is left alone.
        frame = edgekit.game_frame()
        if frame and edgekit.has_focus(hwnd):
            edgekit.give_focus(frame["hwnd"])
        edgekit.no_activate_tree(hwnd, True)

    def _may_type(self) -> bool:
        """May Cockpit itself have the keyboard during the game?"""
        return self._keyboard or self.typing == MAIN

    def _guarded_titles(self) -> list[str]:
        if self.typing or self._keyboard or not self._core.prefs.get("edge_focus_guard"):
            return []
        return [TITLE] + [pop_title(t) for t in list(self._pops)]

    def _attach(self, w, home: str, title: str, on_closed=None, key: str = MAIN) -> None:
        """What every window here does: stays on its page, leaves the game its focus, hides from
        capture, and is where it was left when it floats."""
        def closed(*_):
            if on_closed:
                on_closed()
        w.events.closed += closed

        stay_home(w, home, self._page if key == MAIN else None)

        # A click must not take the game out of focus, and screen capture does not see the window.
        once = threading.Lock()

        def shown(*_):
            if not once.acquire(blocking=False):
                return

            def run():
                if key != MAIN:
                    keep_game_in_front(title)
                    self._put_back(key)
                self.apply_capture()
                if key != MAIN or self._game:
                    self._guard.start()
                if key == MAIN:
                    self._keep_dressed(w)
            threading.Thread(target=run, name="edge-noactivate", daemon=True).start()
        try:
            w.events.shown += shown
            if w.events.shown.is_set():      # it was quicker than this line
                shown()
        except Exception:
            pass

    # ---- shown, hidden, closed (0.48.0)

    def _target(self) -> tuple[str, object]:
        """How the window should stand now: ("fill", the screen) or ("window", the screen picked for it, or None)."""
        choice = load_choice()
        screens, mm = screens_now()
        s = pick_chosen(screens, choice["screen"], mm)
        return ("fill" if s is not None and choice["mode"] == "fill" else "window"), s

    @property
    def fills(self) -> bool:
        return self._mode == "fill"

    def fills_next(self) -> bool:
        """Would it fill a screen if it opened now, an Edge screen or one the member picked?"""
        return self._target()[0] == "fill"

    def minimised(self) -> bool:
        return self.is_open and edgekit.is_minimised(self._hwnd(MAIN))

    def misplaced(self) -> bool:
        """Is there another screen for it now: an Edge screen was connected, or the one it fills is gone?"""
        if self._window is None:
            return False
        mode, s = self._target()
        if (mode, screen_id(s) if mode == "fill" else None) != (self._mode, self._screen):
            return True
        # Windows moves a window off a screen that goes to sleep, and does not always move it back.
        m = edgekit.monitor_of(edgekit.window_rect(self._hwnd(MAIN)), edgekit.monitors()) if mode == "fill" else None
        return m is not None and monitor_id(m) != self._screen

    def open(self) -> None:
        """Shows the window: the one that is hidden, else a new one."""
        with self._making:
            w = self._window
            if w is not None and self._hidden_at is not None and self.misplaced():
                self._let_go(w)
                w = None
            if w is None:
                self._make()
                return
            self._keep_now()
            self._hidden_at, self._top = None, None
            hwnd = self._hwnd(MAIN)
            small = edgekit.is_minimised(hwnd)
            if not small:
                self._stand()            # out of sight, so that it does not jump
            if not edgekit.show_quietly(hwnd):
                try:
                    w.show()
                except Exception:
                    pass
            if small:
                self._stand()            # a minimised window has no place until it is brought back

    def _make(self) -> None:
        import webview
        mode, screen = self._target()
        self.screen_found = screen is not None
        self._mode, self._screen = mode, screen_id(screen) if mode == "fill" else None
        self._hidden_at, self._keyboard = None, False
        holder: dict = {}
        api = EdgeApi(self._core, lambda: holder["w"].get_current_url() if holder.get("w") else None, owner=self)
        kw = dict(url=SITE + PATH, js_api=api, background_color="#0D0D0D")
        small = (edgekit.MIN_W, edgekit.MIN_H)
        # pywebview measures a new window in Windows' own units (96 to the inch), everything here in pixels.
        k = edgekit.scale()
        in_front = edgekit.game_window()       # it keeps the focus, whatever happens while the window is made
        rect = None
        if mode == "fill":
            kw.update(screen=screen, x=round(screen.x / k), y=round(screen.y / k), width=round(screen.width / k),
                      height=round(screen.height / k), fullscreen=True)
        else:
            rect = self._rect()
            if rect:
                # Made out of sight, so that it is first seen where it belongs, and without the focus.
                kw.update(x=round(rect[0] / k), y=round(rect[1] / k), width=round((rect[2] - rect[0]) / k),
                          height=round((rect[3] - rect[1]) / k), min_size=small, hidden=True, focus=False)
            else:
                kw.update(width=1280, height=760, min_size=small)
        try:
            w = webview.create_window(TITLE, **kw)
        except Exception as e:
            self.error = str(e)[:200]
            log.warning("could not open Cockpit: %s", e)
            return
        holder["w"] = w
        self._window, self._top = w, None
        self.error = None
        w.focus = True                         # from here _stand() decides, not pywebview

        def gone():
            if self._window is w:
                self._window = None
            self.lock(False)
            self._within_reach()
        self._attach(w, SITE + PATH, TITLE, gone)
        self._watch(w, MAIN)
        self._mind(w)
        self._stand(rect)
        if rect:
            edgekit.show_quietly(self._hwnd(MAIN))
        if in_front:
            edgekit.give_focus(in_front)
        log.info("cockpit: open, %s", "fills " + self._screen if mode == "fill" else "floats at " + str(rect) if rect else "floats")

    def _mind(self, w) -> None:
        """The window's own ✕ hides it. So does minimising it while the game runs: it has no button
        on the taskbar to come back from then."""
        def closing(*_):
            # On Windows' own thread: say no at once, and do the rest elsewhere.
            if self._leaving is w or edgekit.shutting_down():
                return True
            threading.Thread(target=self.asked_to_hide, args=("cross",), name="cockpit-cross", daemon=True).start()
            return False

        def minimised(*_):
            if self._game and self._window is w and self._hidden_at is None:
                self.asked_to_hide("cross")
        for name, act in (("closing", closing), ("minimized", minimised)):
            try:
                event = getattr(w.events, name)
                event += act
            except Exception:
                pass

    def asked_to_hide(self, how: str = "menu") -> None:
        """The member hid the window from the window itself."""
        if self.on_hide:
            self.on_hide(how)
        else:
            self.hide()

    def hide(self) -> None:
        """Takes the window away but keeps it ready: shown again, it is there at once."""
        with self._making:
            w = self._window
            if w is None or self._hidden_at is not None:
                return
            self._keep_now()
            self._hidden_at = time.monotonic()
            self.lock(False)
            self._within_reach()
            try:
                w.hide()
            except Exception as e:
                log.debug("cockpit: hide: %s", e)

    def tidy(self, after_s: float) -> None:
        """Closes a window that has been hidden that long: it held on to memory and asked 7Net things. Not while the
        member is in a VC channel there (0.65.0)."""
        w, since = self._window, self._hidden_at
        if w is None or since is None or time.monotonic() - since < after_s:
            return
        voice = has_voice(w)             # asked outside the lock: the page may be slow to answer
        with self._making:
            if self._window is w and self._hidden_at == since:
                if voice:
                    self._hidden_at = time.monotonic()       # looked at again after as long
                    return
                log.info("cockpit: closed, it was hidden for %d s", round(after_s))
                self._let_go(self._window)

    def close(self) -> None:
        """Closes it, and the windows of its own tabs with it."""
        with self._making:
            self.lock(False)
            for t in list(self._pops):
                self._close_pop(t)
            if self._window is not None:
                self._keep_now()
                self._let_go(self._window)
            self._guard.stop()

    def forget(self) -> None:
        """The PC was unlinked. 7Net has ended the window's sign-in; what the window itself has kept
        of it goes too, as far as it is open to be asked."""
        w = self._window
        if w is not None:
            try:
                w.clear_cookies()
            except Exception as e:
                log.debug("cockpit: cookies: %s", e)
        self.close()

    def _let_go(self, w) -> None:
        """Closes a window for real: left to itself, it would only hide."""
        self._leaving = w
        if self._window is w:
            self._window = None
        self._hidden_at = None
        try:
            w.destroy()
        except Exception:
            pass

    def reopen(self) -> None:
        """Close and open again, on the screen and in the mode now chosen (edge.json)."""
        with self._making:
            hidden = self._hidden_at is not None
            self._turning = not hidden
            try:
                if self._window is not None:
                    self._let_go(self._window)
                    time.sleep(0.3)
                if not hidden:
                    self._make()
            finally:
                self._turning = False

    def _within_reach(self) -> None:
        """Cockpit itself is where a window the mouse goes through is set back: never leave one that
        cannot be reached."""
        for key in list(self._pops):
            if self._looks.get(key, {}).get("through"):
                self.set_look(key, {**self._looks[key], "through": False})

    # ---- how it stands: an ordinary window on the desktop, over the game while that runs (0.48.0)

    def follow_game(self, screen: tuple | None) -> None:
        """The screen the game is on while it runs, None when it is closed."""
        with self._making:
            if screen == self._game:
                return
            self._keep_now()             # the last move belongs to where the window stands now
            self._game = screen
            if screen:
                self._guard.start()          # only the game has a focus to give back
            elif not self._pops:
                self._guard.stop()
            if self._window is not None and self._hidden_at is None:
                self._stand()

    def _stand(self, rect: tuple | None = None) -> None:
        """Dresses the window for where it is used, and puts it there."""
        hwnd = self._hwnd(MAIN)
        edgekit.dress(hwnd, self._game is not None, self._may_type())
        if self._mode == "window":
            rect = rect or self._rect()
            if rect:
                edgekit.move_window(hwnd, rect)
        if not self._game:
            if self._top:
                edgekit.set_topmost(hwnd, False)
            self._top = False

    def lie(self, front: str, window) -> None:
        """Over the game while the game is in front, and behind whatever else the member turns to.
        `front`: whose window is in front (edgekit.in_front), `window`: that window."""
        hwnd = self._hwnd(MAIN)
        if self._window is None or self._hidden_at is not None or front == "none" or (window and window == hwnd):
            return
        if self._top is None and front != "game":
            return                       # the member asked for it a moment ago: it stays where it can be seen
        over = (front == "game" and self._mode == "window" and bool(self._core.prefs.get("edge_on_top"))
                and edgekit.overlap(edgekit.window_rect(hwnd), self._game))
        if over == self._top and (not over or edgekit.is_topmost(hwnd)):
            return
        self._top = over
        edgekit.set_topmost(hwnd, over, None if over else window)

    def _page(self, url) -> None:
        """A new page in the window: a sign-in form may take the keyboard, nothing else during the game."""
        self._keyboard = wants_keyboard(url)
        if self.typing == MAIN:
            self.typing = ""             # its box went with the page before
        if self._window is not None and self._hidden_at is None:
            edgekit.dress(self._hwnd(MAIN), self._game is not None, self._keyboard)

    def _keep_dressed(self, w) -> None:
        """WebView2 makes windows of its own inside this one, in its own process and its own time: a
        click on one that is not dressed too would take the focus. Looked at often for ten seconds,
        then every half minute."""
        i = 0
        while edgekit.IS_WINDOWS and self._window is w:
            if self._hidden_at is None:
                edgekit.no_activate_tree(self._hwnd(MAIN), self._game is not None and not self._may_type())
            time.sleep(0.25 if i < 40 else 30)
            i += 1

    def _rect(self) -> tuple | None:
        """Where the floating window goes now: where it was left, on the desktop and over the game each
        for itself, else a first place. None when Windows does not tell which screens there are."""
        screens = edgekit.monitors()
        if not screens:
            return None
        k = edgekit.scale()
        desk, play = self._places.get(MAIN), self._places.get(PLAY)
        desk = desk if desk and edgekit.still_seen(desk, [m["work"] for m in screens]) else None
        choice = load_choice()
        picked = next((m for m in screens if choice["mode"] == "window" and monitor_id(m) == choice["screen"]), None)
        picked = edgekit.shape_rect(picked["work"], "standard") if picked else None
        link = self.link.rect() if self.link else None
        if not self._game:
            return desk or picked or (self._beside(link, screens, k) if link else self._alone(screens, k))
        if play and edgekit.still_seen(play, [m["rect"] for m in screens]):
            return play
        # On another screen than the game it stays, or stands beside Link there.
        for rect in (self._here(), desk, picked):
            if rect and not edgekit.overlap(rect, self._game):
                return rect
        if link and not desk and not edgekit.overlap(edgekit.monitor_of(link, screens)["rect"], self._game):
            return self._beside(link, screens, k)
        return edgekit.over_game(self._game, k)

    def _here(self) -> tuple | None:
        """Where the floating window is, None while it cannot be seen."""
        hwnd = self._hwnd(MAIN) if self._window is not None and self._mode == "window" else None
        return edgekit.window_rect(hwnd) if edgekit.on_screen(hwnd) else None

    def _beside(self, link: tuple, screens: list, k: float) -> tuple:
        """The first place: Link and Cockpit as a pair. Kept at once, so that Cockpit comes back here
        after a game even when Link's own window is gone by then."""
        pair, rect = edgekit.beside(edgekit.monitor_of(link, screens)["work"], link, k)
        if pair != link:
            self.link.move(pair)
        if MAIN in self._places:
            self._loose = rect           # its own place is on a screen that is gone now: kept until that is back
        else:
            self._remember(MAIN, rect)
            self._remember(LINK, pair)
        return rect

    def _alone(self, screens: list, k: float) -> tuple:
        """Link's own window is not there to stand beside. Not a place to keep: the next time it is."""
        self._loose = edgekit.alone(next((m for m in screens if m.get("main")), screens[0])["work"], k)
        return self._loose

    # ---- any screen, any shape (0.45.0)

    def _hwnd(self, key: str):
        if key == LINK:
            return self.link.hwnd() if self.link else None
        if key == MAIN:
            return edgekit.handle_of(self._window) or edgekit.find_window(TITLE)
        return edgekit.find_window(pop_title(key))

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

    def keep_link(self, w) -> None:
        """Link's own window is kept where it was left too (0.48.0), so that the two do not lie over
        each other the next time."""
        self._watch(w, LINK)

    def link_place(self) -> tuple | None:
        return self._places.get(LINK)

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

    def _keep_now(self) -> None:
        """A move Windows has just told about, kept at once instead of in a moment."""
        t = self._later.pop(MAIN, None)
        if t:
            t.cancel()
            self._keep_place(MAIN)

    def _keep_place(self, key: str) -> None:
        if self.mode_of(key) != "window" or (key == MAIN and self._hidden_at is not None):
            return
        hwnd = self._hwnd(key)
        rect = edgekit.good_rect(edgekit.window_rect(hwnd))
        # A minimised window stands far off every screen: not a place to come back to.
        if not rect or rect[0] <= -30000 or (key == MAIN and rect == self._loose) or (key == LINK and edgekit.is_maximised(hwnd)):
            return
        self._remember(key, rect)

    def _remember(self, key: str, rect: tuple) -> None:
        """While the game runs Cockpit has a place of its own. Moved to another screen than the game's,
        it stands well there on the desktop too."""
        keys = [key]
        if key == MAIN and self._game:
            keys = [PLAY] if edgekit.overlap(rect, self._game) else [PLAY, MAIN]
        if all(self._places.get(k) == rect for k in keys):
            return
        self._places.update({k: rect for k in keys})
        self._save_places()

    def _save_places(self) -> None:
        _keep("edge_places.json", {k: list(v) for k, v in list(self._places.items())})

    def float_on(self, sid: str) -> None:
        """The member picked a screen for the floating window: a place kept on another one gives way."""
        if sid == "auto":
            return
        screens = edgekit.monitors()
        gone = [k for k in (MAIN, PLAY) if k in self._places and self._screen_choice(edgekit.monitor_of(self._places[k], screens)) != sid]
        for k in gone:
            self._places.pop(k, None)
        if gone:
            self._save_places()

    def _screen_choice(self, monitor: dict | None) -> str:
        """The id edge.json keeps for the screen a window is on, as edge_screens() names it."""
        return monitor_id(monitor) if monitor else load_choice()["screen"]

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
            self._remember(key, to)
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

    # ---- the VC channel of Talk (0.64.0, voicenet.VC)

    def show_vc(self, room: str, key: str = MAIN) -> None:
        """A VC channel was pressed in Link's own window: Cockpit, or the pane in Link (0.65.0), opens Talk on it. Going in
        is pressed there."""
        self._vc_open = (room, time.monotonic(), key)

    def take_vc(self, key: str = MAIN) -> str | None:
        got = self._vc_open
        if got is None or got[2] != key:
            return None
        self._vc_open = None
        return got[0] if time.monotonic() - got[1] < VC_OPEN_S else None

    def tell_vc(self, word: dict) -> None:
        """The talk key for the VC channel went down or up, or the way to talk there was changed: told to every window,
        since any of them may have the voice. From a thread of its own, for the page answers when it has time."""
        self._vc_words.put(dict(word))
        with self._making:
            if self._vc_teller is None:
                self._vc_teller = threading.Thread(target=self._tell_windows, name="cockpit-vc", daemon=True)
                self._vc_teller.start()

    def _tell_windows(self) -> None:
        while True:
            word = self._vc_words.get()
            js = "window.dispatchEvent(new CustomEvent('7net-link-vc', {detail: " + json.dumps(word) + "}))"
            for w in [self._window, *list(self._pops.values())]:
                try:
                    if w is not None and from_site(w.get_current_url()):
                        w.evaluate_js(js)
                except Exception as e:  # noqa: BLE001 - a window on its way out
                    log.debug("cockpit: vc: %s", e)
            try:
                if self.pane is not None:
                    self.pane.tell(js)
            except Exception as e:  # noqa: BLE001
                log.debug("talk: vc: %s", e)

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

    def toggle_pop(self, tab: str) -> None:
        """The key for the fight (0.60.0): opens the window, and closes it the next time."""
        if tab in self._pops:
            self._close_pop(tab)
        else:
            self.popout(tab)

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
