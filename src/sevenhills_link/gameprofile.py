"""The telemetry settings the game keeps in the player's own profile (0.39.2). Read only.

Star Citizen 5.0 saves what the player sets under Options → Comms, FOIP, VR & Head Tracking in
<channel>\\USER\\Client\\<n>\\Profiles\\default\\attributes.xml, as rows like
<Attr name="GameTelemetryPassphrase" value="..."/>. CIG's own Stream Deck plugin reads the
passphrase from there (cig-oss/sc-stardeck-plugin, game_install.rs); seen on a PTU install on
2026-12-18 with the four rows below.

Link reads this file only after the member switched "Read the passphrase from the game" on
(Settings → Game). It never writes it, never logs the passphrase and never sends it anywhere.
"""

from __future__ import annotations

import re
from pathlib import Path

PASSPHRASE = "GameTelemetryPassphrase"
FLAGS = {"telemetry": "GameTelemetryEnabled", "debug": "GameTelemetryDebugInfo", "actions": "GameTelemetryTriggerActions"}
MAX_LEN = 128           # the game refuses a longer passphrase
MAX_BYTES = 2 << 20     # a profile is a few hundred kB at most

_ATTR = re.compile(r"<Attr\b[^>]*>", re.I)
_NAME = re.compile(r'\bname\s*=\s*"([^"]*)"')
_VALUE = re.compile(r'\bvalue\s*=\s*"([^"]*)"')
_ENTITIES = (("&quot;", '"'), ("&apos;", "'"), ("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&"))


def _child(folder: Path, name: str) -> Path | None:
    """A folder entry by name, whatever its letter case (the game writes USER, user, Client, client)."""
    try:
        for entry in folder.iterdir():
            if entry.name.lower() == name.lower():
                return entry
    except OSError:
        pass
    return None


def profile_files(channel_folder: Path) -> list[Path]:
    """Every client's default profile under a channel folder (…\\StarCitizen\\PTU), the newest first."""
    user = _child(Path(channel_folder), "USER")
    clients = _child(user, "Client") if user else None
    if not clients:
        return []
    found = []
    try:
        entries = list(clients.iterdir())
    except OSError:
        return []
    for client in entries:
        profiles = _child(client, "Profiles")
        default = _child(profiles, "default") if profiles else None
        file = _child(default, "attributes.xml") if default else None
        if file and file.is_file():
            try:
                found.append((file.stat().st_mtime, str(file), file))
            except OSError:
                continue
    return [f for _, _, f in sorted(found, key=lambda x: (-x[0], x[1]))]


def _unescape(value: str) -> str:
    for a, b in _ENTITIES:
        value = value.replace(a, b)
    return value


def parse(xml: str) -> dict:
    """{"passphrase": str | None, "telemetry": bool | None, "debug": ..., "actions": ...} from a
    profile's text. None = the row is not there (or, for the passphrase, empty or not usable)."""
    rows: dict[str, str] = {}
    for tag in _ATTR.findall(xml or ""):
        n, v = _NAME.search(tag), _VALUE.search(tag)
        if n and v and n.group(1) not in rows:
            rows[n.group(1)] = _unescape(v.group(1))
    phrase = (rows.get(PASSPHRASE) or "").strip()
    if not phrase or len(phrase) > MAX_LEN or any(not (0x20 <= ord(c) <= 0x7E) for c in phrase):
        phrase = None
    out: dict = {"passphrase": phrase}
    for key, name in FLAGS.items():
        v = rows.get(name)
        out[key] = None if v is None else v.strip().lower() in ("1", "true", "yes")
    return out


def read(channel_folder: Path) -> dict | None:
    """The newest profile's telemetry rows for one install, or None when there is no profile."""
    for file in profile_files(channel_folder):
        try:
            if file.stat().st_size > MAX_BYTES:
                continue
            return parse(file.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
    return None
