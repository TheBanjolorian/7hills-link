"""The game's shader cache: how big it is, and emptying it (one button).

The game keeps what it has compiled for the graphics card here, one folder per build:

    %LOCALAPPDATA%\\Star Citizen\\<build>\\shaders

A patch can leave old or broken shaders behind, which shows as stutter, graphics errors and
crashes. The game makes them again at the next start, so that start takes longer. Beside them in
the build's folder lie the graphics settings, and beside the builds the game's crash files: only
what is inside a folder named `shaders`, straight in a build's folder, is ever deleted.

The folder does not say which channel a build belongs to, so the button takes them all. Never
while the game runs, in any channel.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .. import detect
from ..log import log

GAME = "star citizen"
SHADERS = "shaders"


class Running(Exception):
    """The game is on: its shaders are in use."""


def _dirs(at: Path) -> list[Path]:
    """The folders in a folder. A link to somewhere else is not one of them."""
    out = []
    try:
        for p in at.iterdir():
            try:
                if p.is_dir() and not p.is_symlink() and p.resolve().parent == at.resolve():
                    out.append(p)
            except OSError:
                continue
    except OSError:
        pass
    return sorted(out)


def roots(channels: list[Path] | None = None) -> list[Path]:
    """`Star Citizen` under the local app data: Windows' own, or the one in the game's Wine prefix."""
    local: list[Path] = []
    if os.name == "nt":
        if os.environ.get("LOCALAPPDATA"):
            local.append(Path(os.environ["LOCALAPPDATA"]))
    else:
        for folder in channels or []:
            for up in Path(folder).parents:
                if up.name.lower() == "drive_c":
                    local += [u / "AppData" / "Local" for u in _dirs(up / "users")]
                    break
    found: list[Path] = []
    for base in local:
        found += [d for d in _dirs(base) if d.name.lower() == GAME and d not in found]
    return found


def folders(channels: list[Path] | None = None) -> list[Path]:
    return [s for root in roots(channels) for build in _dirs(root) for s in _dirs(build) if s.name.lower() == SHADERS]


def _size(folder: Path) -> tuple[int, int]:
    size = count = 0
    for at, _, names in os.walk(folder):
        for n in names:
            try:
                size += os.lstat(os.path.join(at, n)).st_size
                count += 1
            except OSError:
                pass
    return size, count


def look(channels: list[Path] | None = None) -> dict:
    """{"builds", "bytes", "files"}: what there is to clear."""
    sizes = [s for s in (_size(f) for f in folders(channels)) if s[1]]
    return {"builds": len(sizes), "bytes": sum(s[0] for s in sizes), "files": sum(s[1] for s in sizes)}


def clear(channels: list[Path] | None = None) -> dict:
    """Empty every shader folder. {"bytes", "files"}: what went, and "left": files that would not go."""
    if detect.running_game_folders():
        raise Running()
    gone = files = left = 0
    for folder in folders(channels):
        size, count = _size(folder)
        try:
            inside = list(folder.iterdir())
        except OSError:
            left += count
            continue
        for p in inside:
            try:
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink()
            except OSError:
                pass
        size_after, count_after = _size(folder)
        gone += size - size_after
        files += count - count_after
        left += count_after
    log.info("shader cache cleared: %d files, %d MB, %d left", files, gone // 1_000_000, left)
    return {"bytes": gone, "files": files, "left": left}
