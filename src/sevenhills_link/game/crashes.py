"""Why the game crashed, read from the report it writes itself.

When Star Citizen crashes, its crash handler ends Game.log like this (the wording is from logs
players have posted, 2024 to 2026):

    Cloud Imperium Games public crash handler taking over...
    ... Exception EXCEPTION_ACCESS_VIOLATION(0xC0000005) ...
    Run from internal: No
    Is fatal error: No
    Is GPU crash: No
    Is Timeout: No
    Is out of system memory: No
    Is out of video memory: No

Link reads the end of the newest logs in each channel, only reading, and says what kind of crash
it was and what usually helps. The game names the kind and not always the cause, and the texts say
so. A game that was closed from the Task Manager, or a PC that went down, leaves no report: then
there is nothing here, and Link does not guess.

Nothing leaves the PC.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

TAIL = 256 * 1024        # the report is the last thing in the file
SESSIONS = 20            # per channel, the newest
DAYS = 30

HANDLER = "crash handler taking over"
_TS = re.compile(r"<(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?Z>")
_FLAG = re.compile(r"Is (fatal error|GPU crash|timeout|out of system memory|out of video memory)\s*:\s*(yes|no|true|false|1|0)\b", re.I)
_CODE = re.compile(r"\b((?:STATUS|EXCEPTION|DXGI_ERROR|VK_ERROR)_[A-Z0-9_]*[A-Z0-9])(?:\s*\(?_?(0x[0-9A-Fa-f]{8})\)?)?")
_HEX = re.compile(r"\b0x[0-9A-Fa-f]{8}\b")
_READ = re.compile(r"IO Read Failed\b.*(?:cyclic redundancy|Data error)", re.I)

# kind: (title, what it means, what usually helps)
KINDS = {
    "video_memory": (
        "The graphics card ran out of memory",
        "The game asked for more video memory than the card had left.",
        ["Turn texture quality down a step in the game.", "Close other programs that use the graphics card, such as a browser with video."]),
    "memory": (
        "Windows ran out of memory",
        "Memory and the page file together were full. It happens even when some memory looks free.",
        ["Let Windows manage the page file, on an SSD with room to spare.", "Close other programs before you play."]),
    "gpu": (
        "The graphics card stopped answering",
        "The graphics driver gave up or was restarted while the game was drawing.",
        ["Clear the shader cache.", "Install the graphics driver again, or go back one version if it is new.",
         "Take off any overclock, and try the game without upscaling or on DirectX instead of Vulkan."]),
    "disk": (
        "The game could not read its own files",
        "Windows reported read errors on the game's files just before the crash.",
        ["Press Verify in the RSI Launcher.", "Check the drive for errors in Windows. If this comes back, the drive may be failing."]),
    "hang": (
        "The game froze",
        "Nothing happened in the game for so long that it closed itself.",
        ["Once is usually the game or the server. Just start it again.", "If it comes back, clear the shader cache and verify the files in the RSI Launcher."]),
    "access": (
        "The game hit a fault in its own memory",
        "The most common crash there is, and most often a bug in the game. The report does not say more than that.",
        ["Once is nothing to act on.", "If it comes back, clear the shader cache, verify the files in the RSI Launcher and turn overlays off."]),
    "fatal": (
        "The game stopped on an error of its own",
        "The game met something it could not go on from, and closed.",
        ["Start it again.", "If it comes back, verify the files in the RSI Launcher."]),
    "unknown": (
        "The game crashed",
        "The game wrote a crash report, but not one Link knows.",
        ["If it comes back, clear the shader cache and verify the files in the RSI Launcher."]),
}
# A code Link has no text for. Words, not a link: Link does not open the web browser for this.
UNKNOWN_CODE = (
    "Link does not know this code.",
    ["Copy the code and search for it on Google, together with \"Star Citizen\".",
     "If it comes back, clear the shader cache and verify the files in the RSI Launcher."])
NEWS = 86400             # the front page tells of a crash for a day, until the member has seen it


def _seconds(stamp: str) -> float:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()


def _kind(report: str, before: str) -> str:
    yes = {m.group(1).lower() for m in _FLAG.finditer(report) if m.group(2).lower() in ("yes", "true", "1")}
    up = report.upper()
    if "out of video memory" in yes or "OUT_OF_VIDMEM" in up or "OUT_OF_VIDEO" in up or "OUT_OF_DEVICE_MEMORY" in up:
        return "video_memory"
    if "out of system memory" in yes or "OUT_OF_SYSMEM" in up:
        return "memory"
    if "gpu crash" in yes or "GPU_CRASH" in up or "DXGI_ERROR_DEVICE" in up or "0X887A000" in up or "ERROR_DEVICE_LOST" in up:
        return "gpu"
    if _READ.search(before):
        return "disk"
    if "timeout" in yes or "WATCH_DOG" in up or "WATCHDOG" in up:
        return "hang"
    if "ACCESS_VIOLATION" in up or "0XC0000005" in up:
        return "access"
    if "fatal error" in yes or "FATAL_ERROR" in up:
        return "fatal"
    return "unknown"


def read_crash(path: Path) -> dict | None:
    """The crash a log ends with, or None: {"kind", "code", "at", "played"} (`at` in seconds since 1970)."""
    with open(path, "rb") as f:
        head = f.read(4096).decode("utf-8", errors="replace")
        size = f.seek(0, 2)
        f.seek(max(0, size - TAIL))
        tail = f.read().decode("utf-8", errors="replace")
    i = tail.lower().rfind(HANDLER)
    if i < 0:
        return None
    before, report = tail[:i], tail[i:]
    # A GPU crash is told just above the handler too; look a few lines up, no further.
    near = "\n".join(before.splitlines()[-12:])
    gpu = "\n".join(x for x in near.splitlines() if "GPU crash" in x or "DXGI_ERROR" in x)
    told = report + "\n" + gpu
    m = _CODE.search(told)
    x = _HEX.search(told)
    code = (m.group(1) + (f" ({m.group(2)})" if m.group(2) else "")) if m else (x.group(0) if x else None)
    stamps = _TS.findall(before[-20000:]) or _TS.findall(report)
    first = _TS.search(head)
    at = _seconds(stamps[-1]) if stamps else path.stat().st_mtime
    played = max(0, int(at - _seconds(first.group(1)))) if first and stamps else None
    return {"kind": _kind(told, before), "code": code, "at": at, "played": played}


def _logs(channel: Path, running: bool) -> list[Path]:
    found: list[tuple[float, Path]] = []
    backups = channel / "logbackups"
    try:
        paths = [p for p in backups.iterdir() if p.suffix.lower() == ".log"]
    except OSError:
        paths = []
    if not running:
        paths.append(channel / "Game.log")
    for p in paths:
        try:
            if p.is_file():
                found.append((p.stat().st_mtime, p))
        except OSError:
            continue
    return [p for _, p in sorted(found, key=lambda x: -x[0])]


def look(channels: dict[str, Path], running: set[str] | None = None, now: float | None = None) -> dict:
    """{"sessions": how many were read, "crashes": newest first}, for {"LIVE": folder, …}."""
    now = time.time() if now is None else now
    sessions, crashes = 0, []
    for name, folder in channels.items():
        for p in _logs(Path(folder), name in (running or set()))[:SESSIONS]:
            try:
                if now - p.stat().st_mtime > DAYS * 86400:
                    continue
                c = read_crash(p)
            except (OSError, ValueError):
                continue
            sessions += 1
            if c:
                crashes.append({**c, "channel": name, "log": str(p)})
    crashes.sort(key=lambda c: -c["at"])
    for c in crashes:
        c["title"], c["why"], c["do"] = KINDS[c["kind"]]
        if c["kind"] == "unknown" and c["code"]:
            c["why"], c["do"] = UNKNOWN_CODE
        c["times"] = sum(1 for x in crashes if x["kind"] == c["kind"])
    return {"sessions": sessions, "crashes": crashes}


def news(crashes: list[dict], seen: float, now: float | None = None) -> dict | None:
    """The newest crash, when the member has not seen it and it is no older than a day."""
    now = time.time() if now is None else now
    return crashes[0] if crashes and crashes[0]["at"] > seen and now - crashes[0]["at"] < NEWS else None


def load_seen(path: Path) -> float:
    try:
        return float(json.loads(Path(path).read_text(encoding="utf-8"))["seen"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def save_seen(path: Path, at: float) -> None:
    try:
        Path(path).write_text(json.dumps({"seen": max(at, load_seen(path))}), encoding="utf-8")
    except OSError:
        pass
