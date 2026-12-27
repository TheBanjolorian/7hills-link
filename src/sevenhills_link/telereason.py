"""Why the game sends no telemetry, in one word for 7Net and the headline (0.42.0).

On 2026-12-20 three of seven members who share Full had Star Citizen running without telemetry.
Link sent their place only ("place only") and showed a green headline, 7Net showed them "On foot"
with health "Private", and nobody could tell why without screenshots. Now every upload without a
frame carries {"why": <word>} and the headline says what to do.

The words (7Net knows the same ones, lib/telemetry-reason.mjs; anything else is stored as unknown):
    off         the telemetry lines are missing in user.cfg
    env         the Windows setting GRPC_CLIENT_SERVER_ENABLED is missing (Linux: the launch env)
    passphrase  the game wants its telemetry passphrase, or refused ours
    restart     user.cfg changed after the game started: the game reads it at start only
    launcher    the game started without the setting in its own environment (read from the game
                process), or nothing has listened on the ports for a while: the RSI Launcher still
                runs with the environment it had before the setting was made, and hands that to the game
    proto       the game's definitions could not be read from its exe
    starting    the game started a moment ago, or its server answers but sends nothing until the
                player is loaded in
Not a fault, and never from reason() (sharing.py, 0.57.0):
    private     sharing is Off: the telemetry stays on this PC
    paused      the owner of 7Net has stopped telemetry sharing for everyone
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from . import detect, gamecfg

# How long after the game starts a silent telemetry server still counts as "starting". The game
# answers in its menus already; a minute and a half leaves room for a slow first load.
ANSWER_GRACE_S = 90.0
FACTS_EVERY_S = 10.0     # the process list and the game's environment are read at most this often


@dataclass
class Facts:
    connected: bool               # frames arrive
    game_running: bool
    cfg_ok: bool                  # user.cfg has the telemetry lines
    env_ok: bool | None           # Windows: the user setting exists. None: not known
    passphrase: str | None        # 'needed' / 'rejected' while the game refuses us
    proto_error: bool
    game_started: float | None    # the game process's start, epoch seconds
    cfg_written: float | None     # user.cfg's last change, epoch seconds
    game_env: str | None          # GRPC_CLIENT_SERVER_ENABLED in the running game's own environment. None: not readable
    stream_error: str | None = None   # the stream's last gRPC error: UNAVAILABLE = nothing listens on the ports


def reason(f: Facts, now: float | None = None) -> str | None:
    """The word for why no telemetry arrives, or None while it does or the game is not running."""
    now = time.time() if now is None else now
    if f.connected or not f.game_running:
        return None
    if not f.cfg_ok:
        return "off"
    if f.env_ok is False:
        return "env"
    if f.passphrase in ("needed", "rejected"):
        return "passphrase"
    if f.game_started and f.cfg_written and f.cfg_written > f.game_started + 1.0:
        return "restart"
    if f.game_env is not None and f.game_env.strip().lower() != "true":
        return "launcher"
    if f.proto_error:
        return "proto"
    if f.game_started and now - f.game_started < ANSWER_GRACE_S:
        return "starting"
    # The server answers but sends nothing yet: the stream starts once the player is loaded in,
    # and a first load can take minutes. Only "nothing listens at all" points at the launcher.
    if f.stream_error != "UNAVAILABLE":
        return "starting"
    return "launcher"


def game_process(folder: Path | None):
    """The running StarCitizen.exe of this channel folder, or None."""
    if folder is None:
        return None
    want = _norm(folder)
    for p in detect._game_processes():
        try:
            if detect.IS_WINDOWS:
                exe = p.info.get("exe")
                d = detect._channel_dir_from_exe(Path(exe)) if exe else None
            else:
                d = detect._wine_folder(p)
            if d and _norm(d) == want:
                return p
        except Exception:  # noqa: BLE001
            continue
    return None


def process_facts(folder: Path | None) -> tuple[float | None, str | None]:
    """(start time, GRPC_CLIENT_SERVER_ENABLED in its environment) of the channel's running game.
    Either is None when it cannot be read: the game not running, or Windows refusing access to it."""
    p = game_process(folder)
    if p is None:
        return None, None
    try:
        started = float(p.create_time())
    except Exception:  # noqa: BLE001
        started = None
    try:
        env = (p.environ() or {}).get(gamecfg.ENV_NAME)
        env = env if env is not None else "missing"
    except Exception:  # noqa: BLE001 (AccessDenied: the anti-cheat may guard the process)
        env = None
    return started, env


def cfg_written(path: Path | None) -> float | None:
    try:
        return path.stat().st_mtime if path else None
    except OSError:
        return None


def _norm(p: Path) -> str:
    try:
        return str(p.resolve()).lower()
    except OSError:
        return str(p).lower()


class Watch:
    """Keeps the slow facts (process list, the game's environment) for FACTS_EVERY_S seconds."""

    def __init__(self) -> None:
        self._at = 0.0
        self._key: str | None = None
        self._started: float | None = None
        self._env: str | None = None

    def process(self, folder: Path | None, now: float | None = None) -> tuple[float | None, str | None]:
        now = time.time() if now is None else now
        key = str(folder) if folder else None
        if key != self._key or now - self._at >= FACTS_EVERY_S:
            self._key, self._at = key, now
            try:
                self._started, self._env = process_facts(folder)
            except Exception:  # noqa: BLE001
                self._started, self._env = None, None
        return self._started, self._env
