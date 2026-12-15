"""Joystick Gremlin as far as Link can tell from the outside (0.35.0): whether it runs, and what
its log says since it last started. Read only; Link never changes Gremlin or its profile.

Gremlin R13 keeps its log and settings in %USERPROFILE%\\joystick gremlin\\ (system.log, user.log,
config.json). The error that matters for the game is "Could not find vJoy matching guid {...}": a
mapping points at a vJoy device this PC does not have (vJoy reinstalled or set up again gives the
device a new GUID), so what that mapping should send never reaches the game. Seen on Costas's PC
on 2026-12-15: 8 such errors at every profile activation since October.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

_VJOY = re.compile(r"Could not find vJoy matching guid (\{[0-9A-Fa-f-]+\})")
_START = ("Gremlin UI launching", "Starting Joystick Gremlin")
_PROCESSES = {"joystick_gremlin.exe", "joystickgremlin.exe", "joystick gremlin.exe"}
TAIL = 512 * 1024
CACHE_S = 10.0


def folder() -> Path:
    return Path(os.environ.get("USERPROFILE") or str(Path.home())) / "joystick gremlin"


def running() -> bool | None:
    """True or False; None when it cannot be told."""
    try:
        import psutil  # type: ignore
    except Exception:  # noqa: BLE001
        return None
    try:
        for p in psutil.process_iter(["name"]):
            if (p.info.get("name") or "").lower() in _PROCESSES:
                return True
    except Exception:  # noqa: BLE001
        return None
    return False


def read_log(text: str) -> dict:
    """What system.log says since Gremlin last started: errors, and the vJoy devices it misses."""
    lines = text.splitlines()
    start = 0
    started = None
    for i, line in enumerate(lines):
        if any(s in line for s in _START):
            start, started = i, line[:19]
    errors, missing, last = 0, [], None
    for line in lines[start:]:
        if " ERROR " not in line and "\tERROR" not in line and " ERROR\t" not in line:
            continue
        errors += 1
        last = line.strip()[:200]
        m = _VJOY.search(line)
        if m and m.group(1).upper() not in missing:
            missing.append(m.group(1).upper())
    return {"since": started, "errors": errors, "vjoy_missing": missing, "last_error": last}


class Status:
    """Cached for a few seconds: the Game tab asks once a second."""

    def __init__(self, where: Path | None = None) -> None:
        self.where = where
        self._at = 0.0
        self._val: dict | None = None

    def get(self) -> dict | None:
        """None when Gremlin is not on this PC."""
        if self._val is not None and time.time() - self._at < CACHE_S:
            return self._val
        self._at = time.time()
        f = (self.where or folder()) / "system.log"
        if not f.is_file():
            self._val = None
            return None
        try:
            with open(f, "rb") as fh:
                size = fh.seek(0, 2)
                fh.seek(max(0, size - TAIL))
                text = fh.read().decode("utf-8", errors="replace")
        except OSError:
            text = ""
        self._val = {"running": running(), **read_log(text)}
        return self._val
