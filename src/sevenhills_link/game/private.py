"""The passphrase to the game's telemetry, in the files Link backs up and copies (0.47.1).

Two of those files hold it: user.cfg, on the line Link writes (passphrase.py), and attributes.xml,
in the row the game writes (gameprofile.py). It is for programs on this PC only. So:

- for_upload(): a backup goes to 7Net without it. The rest of the files is sent as it is.
- keep_own(): Restore and Copy leave a channel the passphrase it has now. One from a backup can be
  an old one, or another PC's.

The backups on this PC and the raw copies in safety\\ keep it: they do not leave the PC.
"""

from __future__ import annotations

import re

from .. import gamecfg, gameprofile
from . import gamefiles

CVAR = gamecfg.PASS_KEY.encode()
ATTR = gameprofile.PASSPHRASE.encode()
PROFILES = (gamefiles.ATTRIBUTES, gamefiles.ATTRIBUTES_VR)

# One <Attr …/> row with its line, whatever the order, the quotes and the characters in the value.
_PART = rb"""(?:[^>"']|"[^"]*"|'[^']*')"""
_ROW = re.compile(rb"[ \t]*<Attr\b(?=" + _PART + rb"*?\bname\s*=\s*[\"']" + ATTR + rb"[\"'])" + _PART + rb"*>"
                  rb"(?:\s*</Attr\s*>)?[ \t]*(?:\r\n|\n|\r)?", re.IGNORECASE)


def _without_lines(data: bytes, name: bytes) -> bytes:
    """Every line that has the name taken out: commented out too, and in a file saved as UTF-16."""
    return b"".join(line for line in data.splitlines(keepends=True) if name.lower() not in line.replace(b"\0", b"").lower())


def without(rel: str, data: bytes) -> bytes:
    """One file without the passphrase. The row is cut out first; a line that still names it goes whole."""
    if rel == gamefiles.USER_CFG:
        return _without_lines(data, CVAR)
    if rel in PROFILES:
        return _without_lines(_ROW.sub(b"", data), ATTR)
    return data


def for_upload(files: dict[str, bytes]) -> dict[str, bytes]:
    """A backup's files as they go to 7Net."""
    return {rel: without(rel, data) for rel, data in files.items()}


def keep_own(source: bytes, current: bytes) -> bytes:
    """The attributes.xml to put in a channel: the source's, with the passphrase row the channel has now."""
    own, theirs = _ROW.search(current), _ROW.search(source)
    row = own.group(0) if own else b""
    if theirs:
        return source[:theirs.start()] + row + _ROW.sub(b"", source[theirs.end():])
    end = source.lower().rfind(b"</attributes>")
    return source[:end] + row + source[end:] if row and end >= 0 else source
