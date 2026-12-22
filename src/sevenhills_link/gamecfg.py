"""Switch on the game's local telemetry server.

Adds three lines to <channel>\\user.cfg (keeping everything already there) and
sets GRPC_CLIENT_SERVER_ENABLED for the Windows user. The game reads both at
start, so it must be restarted after the first setup.

On Linux (Wine/Proton) the variable has to be in the game's launch environment
(launcher script, Lutris or Steam launch options); the client cannot set it, so
it tells the player what to add and reads the running game's environment to check.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# The game's own port: 4.x LIVE always listens here, 5.0 unless user.cfg says something else.
# StarDeck (CIG's Stream Deck plugin) and other tools look here and do not read user.cfg.
DEFAULT_PORT = 2942
OLD_PORT = 50051        # what 7Hills Link wrote until 0.46.0; still tried, and moved (move_port)
PORT_ENV = "SEVENHILLS_SC_PORT"   # force one port (also set by --port)
WANTED = {
    "grpc.client.server.enabled": "1",
    "grpc.client.server.port": str(DEFAULT_PORT),
    "server.game.telemetry.enabled": "1",
}
# The game's telemetry passphrase (5.0+). Help text in the exe: "Up to 128 characters. When empty
# while Game Telemetry is on, the game generates one and saves it in the profile." 7Hills Link sets
# its own here so the member never has to copy it (passphrase.py). Not part of WANTED: a user.cfg
# without it is still "switched on", and older builds ignore the line.
PASS_KEY = "server.game.telemetry.passphrase"
# The game's own FPS, ping and server numbers in the telemetry frame (GameFrame.debug, 5.0), for
# the Edge window's bottom bar (0.34.0). Optional like the passphrase: written only for members
# who use the Edge window, and a user.cfg without it still counts as switched on.
DEBUG_KEY = "server.game.telemetry.debug.displayinfo"
ENV_NAME = "GRPC_CLIENT_SERVER_ENABLED"
ENV_HOWTO = (
    f"Add {ENV_NAME}=true to the game's launch environment: "
    f"'export {ENV_NAME}=true' in your launch script, Lutris → Configure → System options → Environment variables, "
    f"or Steam launch options '{ENV_NAME}=true %command%'. Then restart the game."
)

BLOCK = "-- 7Hills Link: game telemetry for 7Net"     # the comment over the lines Link adds
_LINE = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*=?\s*(.*?)\s*$")


class NeedsAdmin(Exception):
    """user.cfg is in a folder this Windows user may not write to."""


def read_cfg(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith(("--", ";", "#", "//")):
            continue
        m = _LINE.match(s)
        if m:
            out[m.group(1).lower()] = m.group(2)
    return out


def port_of(path: Path) -> int:
    v = read_cfg(path).get("grpc.client.server.port", "")
    try:
        p = int(v)
        return p if 1 <= p <= 65535 else DEFAULT_PORT
    except ValueError:
        return DEFAULT_PORT


def ports_for(path: Path) -> list[int]:
    """Ports to try, in order: a forced port alone, else the user.cfg port, then the two the game
    has used (2942 and 50051). The stream stays on the first one that sends, so a game version
    that listens somewhere else of these needs no new build."""
    forced = os.environ.get(PORT_ENV, "").strip()
    if forced.isdigit() and 1 <= int(forced) <= 65535:
        return [int(forced)]
    out = [port_of(path)]
    for p in (DEFAULT_PORT, OLD_PORT):
        if p not in out:
            out.append(p)
    return out


def missing(path: Path) -> dict[str, str]:
    """Settings that are absent or set to something else."""
    cur = read_cfg(path)
    out = {}
    for k, v in WANTED.items():
        if k == "grpc.client.server.port":
            if k not in cur:  # any port the player chose is fine
                out[k] = v
        elif cur.get(k) != v:
            out[k] = v
    return out


def patched_text(text: str, changes: dict[str, str]) -> str:
    """Replace lines for keys we change, append the rest. Comments and other lines stay."""
    lines = text.splitlines()
    done: set[str] = set()
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith(("--", ";", "#", "//")):
            continue
        m = _LINE.match(s)
        if m and m.group(1).lower() in changes:
            key = m.group(1).lower()
            lines[i] = f"{key} = {changes[key]}"
            done.add(key)
    extra = [f"{k} = {v}" for k, v in changes.items() if k not in done]
    if extra:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(BLOCK)
        lines.extend(extra)
    return "\n".join(lines) + "\n"


_PORT_LINE = re.compile(rb"^(\s*grpc\.client\.server\.port\s*=?\s*)(\S+)(\s*)$", re.IGNORECASE)


def _moved_port(data: bytes) -> bytes | None:
    """The file with Link's own 50051 changed to 2942, or None when there is nothing to change.

    Only a line in Link's own block (under BLOCK, up to the next empty line or comment), and only
    when it is the port line the game goes by (the last one). A port the player wrote is theirs.
    Works on bytes: this runs without being asked, so nothing else in the file may change."""
    lines = data.splitlines(keepends=True)
    ours, last = False, None
    for i, line in enumerate(lines):
        s = line.strip()
        if s.lower().startswith(b"-- 7hills link"):
            ours = True
        elif not s or s.startswith((b"--", b";", b"#", b"//")):
            ours = False
        else:
            m = _PORT_LINE.match(line)
            if m:
                last = (i, m, ours)
    if not last or not last[2] or last[1].group(2) != str(OLD_PORT).encode():
        return None
    i, m, _ = last
    lines[i] = m.group(1) + str(DEFAULT_PORT).encode() + m.group(3)
    return b"".join(lines)


def on_old_port(path: Path) -> bool:
    """Link itself put this install on 50051, where StarDeck does not look (until 0.46.0)."""
    try:
        return _moved_port(path.read_bytes()) is not None
    except OSError:
        return False


def move_port(path: Path) -> bool:
    """Move Link's own 50051 to the game's own port. True if the file changed. Raises NeedsAdmin when not allowed."""
    try:
        new = _moved_port(path.read_bytes())
    except FileNotFoundError:
        return False
    if new is None:
        return False
    try:
        path.write_bytes(new)
    except PermissionError as e:
        raise NeedsAdmin(str(path)) from e
    return True


def passphrase_in(path: Path) -> str | None:
    """The passphrase line in user.cfg, if there is one."""
    v = read_cfg(path).get(PASS_KEY, "").strip().strip('"')
    return v or None


def set_passphrase(path: Path, value: str) -> bool:
    """Write the passphrase line. True if the file changed. Raises NeedsAdmin when not allowed."""
    if passphrase_in(path) == value:
        return False
    old = path.read_text(encoding="utf-8", errors="ignore") if path.exists() else ""
    try:
        path.write_text(patched_text(old, {PASS_KEY: value}), encoding="utf-8")
    except PermissionError as e:
        raise NeedsAdmin(str(path)) from e
    return True


# With this line at 1 the game takes telemetry connections from the whole network, not only from
# this PC: anyone on the same network who has the passphrase can read the stream and, with ship
# actions on, press buttons in the ship. 7Hills Link never writes it at 1 (it reads the game on
# this PC); it warns when it finds it and can set it back to 0 (0.38.1).
EXTERNAL_KEY = "grpc.client.server.external"


def external_on(path: Path) -> bool:
    return read_cfg(path).get(EXTERNAL_KEY, "").strip() == "1"


def set_local_only(path: Path) -> bool:
    """Make the game listen on this PC only. True if the file changed. Raises NeedsAdmin when not allowed."""
    if not external_on(path):
        return False
    old = path.read_text(encoding="utf-8", errors="ignore")
    try:
        path.write_text(patched_text(old, {EXTERNAL_KEY: "0"}), encoding="utf-8")
    except PermissionError as e:
        raise NeedsAdmin(str(path)) from e
    return True


def apply(path: Path, passphrase: str | None = None, debug_info: bool = False) -> bool:
    """Write the missing settings, the passphrase line if the file has none, and (debug_info) the
    optional FPS and ping line if the file has none. True if the file changed. Raises NeedsAdmin
    when not allowed."""
    changes = missing(path)
    if passphrase and not passphrase_in(path):
        changes[PASS_KEY] = passphrase
    if debug_info and DEBUG_KEY not in read_cfg(path):
        changes[DEBUG_KEY] = "1"
    if not changes:
        return False
    old = path.read_text(encoding="utf-8", errors="ignore") if path.exists() else ""
    try:
        path.write_text(patched_text(old, changes), encoding="utf-8")
    except PermissionError as e:
        raise NeedsAdmin(str(path)) from e
    return True


def apply_elevated(path: Path, actions: bool | None = None, only: str | None = None) -> bool:
    """Ask Windows (UAC) to run this program again as administrator just to write user.cfg.
    With `actions` it writes only the ship actions line (see set_actions). `only`:
    "replace-passphrase" writes the kept passphrase over the file's own, "local-only" sets the
    game to listen on this PC only (0.38.1), "default-port" moves Link's old port (0.46.1)."""
    if os.name != "nt":
        return False
    import ctypes
    extra = "" if actions is None else f" --actions {1 if actions else 0}"
    if only in ("replace-passphrase", "local-only", "default-port"):
        extra = " --" + only
    if getattr(sys, "frozen", False):
        exe, args = sys.executable, f'--write-cfg "{path}"{extra}'
    else:
        exe, args = sys.executable, f'-m sevenhills_link --write-cfg "{path}"{extra}'
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 0)
    return rc > 32


# ------------------------------------------------------------------ ship actions (Stream Deck)

# Lets other programs on this PC send the game actions (TriggerGameAction, 5.0 and later):
# the 7Hills Deck plugin uses it for gear, power, NAV/SCM and the like. 7Hills Link itself
# never sends actions; it only writes this line when the member turns "Ship actions" on.
ACTIONS_KEY = "server.game.telemetry.trigger.actions.enabled"


def actions_on(path: Path) -> bool:
    return read_cfg(path).get(ACTIONS_KEY) == "1"


def set_actions(path: Path, on: bool) -> bool:
    """Write the ship actions line (1 or 0). True if the file changed. Raises NeedsAdmin when not allowed."""
    want = "1" if on else "0"
    cur = read_cfg(path).get(ACTIONS_KEY)
    if cur == want or (not on and cur is None):
        return False
    old = path.read_text(encoding="utf-8", errors="ignore") if path.exists() else ""
    try:
        path.write_text(patched_text(old, {ACTIONS_KEY: want}), encoding="utf-8")
    except PermissionError as e:
        raise NeedsAdmin(str(path)) from e
    return True


# ------------------------------------------------------------------ environment

def env_enabled() -> bool | None:
    """True/False on Windows. Elsewhere: what the running game has, True if this
    client's own environment has it, None when the game is not running to check."""
    if os.name != "nt":
        from .detect import running_game_env
        game = running_game_env(ENV_NAME)
        if game is not None:
            return game.lower() == "true"
        if os.environ.get(ENV_NAME, "").lower() == "true":
            return True
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            v, _ = winreg.QueryValueEx(k, ENV_NAME)
            return str(v).lower() == "true"
    except OSError:
        return False


def env_manual() -> bool:
    """The player has to set the variable in the game's launch config themselves (not Windows)."""
    return os.name != "nt"


def enable_env() -> bool:
    """Set GRPC_CLIENT_SERVER_ENABLED=true for this Windows user and tell running programs."""
    if os.name != "nt":
        return False
    import ctypes
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, ENV_NAME, 0, winreg.REG_SZ, "true")
    HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG = 0xFFFF, 0x001A, 0x0002
    ctypes.windll.user32.SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", SMTO_ABORTIFHUNG, 5000, None)
    return True
