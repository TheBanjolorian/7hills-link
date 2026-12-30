"""Window and startup preferences, kept in %LOCALAPPDATA%\\7HillsLink\\app.json."""

from __future__ import annotations

import json
import sys

from .paths import data_dir

DEFAULTS = {
    "start_with_windows": True,   # opens minimized in the tray
    "tray": True,                 # minimize and close hide the window to the tray
    # Settings → Going live (0.31.0): when Link starts, Hidden or Offline goes back to Online.
    # Do not disturb is never touched. Voice's own start choices are in voice.json.
    "online_on_start": True,
    # (0.30.0: the music is gone, and with it "play_on_start" and "music_off_021"; an older
    # app.json that still has them is read without them.)
    "install_declined": False,    # "Run without installing" was pressed: do not offer to install again
    # Send the exact position on a planet or moon with the place (position.py). On unless the
    # member turns it off on the main view. (0.8.0 and 0.8.1 had "share_position", off by default.)
    "exact_position": True,
    # A short tone when a new chat message comes (chat.py, 0.20.0).
    "chat_tone": True,
    # Read the 7Net AI's answers aloud in the headphones (aivoice.py, 0.23.0).
    "ai_sound": True,
    # Read the blueprints the player receives from LIVE's Game.log and logbackups and add
    # them on 7hills.space/blueprints (blueprints.py). Off until the member turns it on.
    "blueprints": False,
    # Feed the 7Hills Deck Stream Deck plugin on this PC (deckfeed.py). On by default: it
    # only answers programs on this PC that hold the key in deck.json.
    "deck_feed": True,
    # Ship actions for the Stream Deck: the actions line in each install's user.cfg
    # (gamecfg.set_actions). Off until the member turns it on.
    "ship_actions": False,
    # The black box (blackbox.py): keeps the last 5 minutes of telemetry in memory and sends
    # 2 minutes to 7Net when the player dies, goes down or loses the ship. On by default
    # (Costas, 2026-12-05).
    "blackbox": True,
    # Game log events (gamelog.py): deaths, destroyed vehicles, quantum jumps, contracts and
    # crimes from LIVE's Game.log and the last 30 days of logbackups, for 7Net's evening and
    # battle reports. On by default (Costas, 2026-12-06).
    "gamelog": True,
    # Cockpit, Link's second window (cockpit.py), shows. The member's own word: hidden, it stays
    # hidden until they ask for it again. On from the start since 0.48.0; until 0.47.0 this was "open
    # the Edge window when Link starts" and off, and whoever had Link before then keeps what they had
    # (settle_cockpit). "cockpit_settled" says that this has been seen to.
    "edge_window": True, "cockpit_settled": False,
    # While the game is in front Cockpit lies over it (0.48.0).
    "edge_on_top": True,
    # Edge v2 (0.33.0, decided 2026-12-14): the Edge page's power and countermeasure buttons press
    # the player's own keyboard binds into the game (edgewin.KEY_ACTIONS); the Edge windows stay
    # out of screen capture (they show where the player is); and a tap that took the game's focus
    # anyway gives it straight back (edgekit.FocusGuard). All on by default.
    "edge_keys": True,
    "edge_hide_capture": True,
    "edge_focus_guard": True,
    # Edge v3 (0.34.0, decided 2026-12-14): read the RS number and the scan panel off the screen
    # while Edge's Mining tab is open (miningread.py). Nothing leaves the PC. On by default.
    "mining_read": True,
    # The game's settings (game/manager.py, 0.27.0, moved from 7Bind): back up the game's settings when
    # it closes, and send the backups to 7Net. Both on by default (Costas, 2026-12-10).
    "game_backup": True,
    "game_cloud": True,
    # 0.61.0: Link may change the member's bindings in the game (Assist → Bindings). Off: it never writes
    # them and asks nothing about them, for whoever has another program for that. On, as it always was.
    "game_change": True,
    # 0.61.0: a channel that is installed and has no settings yet gets LIVE's (Assist → Backup → Copy).
    # Off until the member turns it on: it writes without being asked.
    "game_fill": False,
    # 0.35.0: the sticks are read through DirectInput, shared (game/dinput.py), for the talk
    # buttons and Assist. On: read them the old way, through SDL, for a stick that
    # misbehaves (Settings → Voice). Off by default.
    "sticks_sdl": False,
    # 0.35.1: Cockpit's demo (a made-up flight while the game sends nothing) plays only when this is
    # on (Settings → Cockpit). Off by default (Costas, 2026-12-16); 7Net reads it from
    # edge_status()["demo"].
    "edge_demo": False,
    # 0.44.0: a short banner over the game: the rock you scanned, an SOS, a refinery job that is done,
    # an event about to start (overlay.py). Off until the member turns it on.
    "edge_banner": False,
    # 0.60.0: SPLASH and DESTROYED when you take somebody down or are taken down (killfeed.py): Cockpit
    # when it fills a screen, Cockpit when it floats, and Live. On in Cockpit from the start since 0.61.0
    # (Costas, 2026-12-30), off on Live. "kill_settled": the file was written by a Link that knows this.
    "kill_edge": True,
    "kill_float": True,
    "kill_live": False,
    "kill_settled": True,
    # 0.57.0: Off sends no telemetry any more. Whoever has it on is told once.
    "off_told": False,
    # 0.44.0: the start guide on the front page: seen once, and done or put away.
    "guide_seen": False, "guide_done": False,
    # Assist (assist.py, 0.38.0): what Link may press in the game for the member. The main switch
    # and the helmet's own; both off until the member turns them on (Costas, 2026-12-18).
    "assist": False, "external_ok": False, "bindings": False, "read_profile": False,
    "assist_helmet": False,
    # Auto drop-out (dropout.py, 0.40.0): Link may leave quantum for the member at a snare spot.
    # The standing switch on the front; each jump is armed on 7Net. Off until the member turns it on.
    "assist_dropout": False,
}


class Prefs:
    def __init__(self) -> None:
        self.path = data_dir() / "app.json"
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}
        if not isinstance(stored, dict):
            stored = {}
        self.values = {k: bool(stored.get(k, v)) for k, v in DEFAULTS.items()}
        # 0.60 had all three off and wrote them down with any other setting, so there "all off" says nothing
        # and gets the new start. Whoever had turned one on had chosen: all three stay as they were.
        if "kill_settled" not in stored and not any(stored.get(k) for k in ("kill_edge", "kill_float", "kill_live")):
            self.values["kill_edge"], self.values["kill_float"] = DEFAULTS["kill_edge"], DEFAULTS["kill_float"]
        # Kept by a Link from before Cockpit: a missing "edge_window" meant off there.
        self.before_cockpit = bool(stored) and "cockpit_settled" not in stored
        if self.before_cockpit:
            self.values["edge_window"] = bool(stored.get("edge_window", False))

    def settle_cockpit(self, had_link: bool, edge_screen: bool) -> None:
        """Once, at the first start of 0.48.0: Cockpit shows by itself for whoever installs Link now.
        Whoever had it before is not surprised by a new window: it shows if it opened with Link, or
        when there is an Edge screen for it. Else the card on the front page says where it is."""
        if self.values["cockpit_settled"]:
            return
        if self.before_cockpit or had_link:
            on = (self.before_cockpit and self.values["edge_window"]) or edge_screen
            self.values["edge_window"] = bool(on)
        self.set("cockpit_settled", True)

    def get(self, key: str) -> bool:
        return self.values[key]

    def set(self, key: str, value: bool) -> None:
        if key not in DEFAULTS:
            raise KeyError(key)
        self.values[key] = bool(value)
        try:
            self.path.write_text(json.dumps(self.values), encoding="utf-8")
        except OSError:
            pass
        if key == "start_with_windows":
            apply_startup(self.values[key])

    def as_dict(self) -> dict:
        return dict(self.values)


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "7HillsLink"


def can_autostart() -> bool:
    """Windows: the packaged exe (a Run entry). Linux: always (an XDG autostart entry)."""
    return (sys.platform == "win32" and bool(getattr(sys, "frozen", False))) or sys.platform.startswith("linux")


def _linux_autostart(on: bool) -> bool:
    import os
    from pathlib import Path
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart"
    entry = base / "7hills-link.desktop"
    if not on:
        try:
            entry.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            return False
        return True
    if getattr(sys, "frozen", False):
        cmd = f'"{sys.executable}" --autostart'
    else:
        src = Path(__file__).resolve().parent.parent   # .../src, so the module is found from anywhere
        cmd = f'env PYTHONPATH="{src}" "{sys.executable}" -m sevenhills_link --autostart'
    try:
        base.mkdir(parents=True, exist_ok=True)
        entry.write_text("[Desktop Entry]\nType=Application\nName=7Hills Link\n"
                         "Comment=Star Citizen telemetry for 7hills.space\n"
                         f"Exec={cmd}\nX-GNOME-Autostart-enabled=true\nTerminal=false\n", encoding="utf-8")
        return True
    except OSError:
        return False


def apply_startup(on: bool, exe=None) -> bool:
    """Add or remove start-on-login. Windows: the per-user Run entry for the
    packaged exe. Linux: ~/.config/autostart/7hills-link.desktop.

    The entry points at the current exe (or Python and the source folder), so
    it follows the client if it moves (it is rewritten on every start).
    """
    if sys.platform.startswith("linux"):
        return _linux_autostart(on)
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'"{exe or sys.executable}" --autostart')
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
