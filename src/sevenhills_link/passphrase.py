"""The game's telemetry passphrase (Star Citizen 5.x: Options → Game Telemetry Passphrase).

When the game requires it, every app that connects to the local telemetry API must send the
passphrase the player copies from the game's menu. "New Game Telemetry Passphrase" makes a new
one and cuts off connected apps until they get it.

Rules:
- It is pasted by the member, once per PC. 7Hills Link never reads it out of the game's files.
- It is kept like the device key: Windows Credential Manager through keyring, with a file
  readable only by the owner as a fallback.
- It never goes to 7Net, into a log, or into the window's status: only whether one is set.

How it reaches the game is not settled until the game switches the check on. Until then this
sends it every way it can, all harmless while the game ignores them:
- in the request message, if the build's TelemetryStreamRequest has a field for it
  (the definitions are read from the installed exe, so this follows the build by itself);
- as gRPC metadata under each name in METADATA_KEYS.
Once the real name is known, METADATA_KEYS shrinks to it.
"""

from __future__ import annotations

import os
import re

from .paths import data_dir

KEYRING_SERVICE = "7HillsLink"
KEYRING_USER = "game-telemetry-passphrase"

# Placeholder names until the game build shows the real one. gRPC metadata keys are lower case.
METADATA_KEYS: tuple[str, ...] = (
    "passphrase",
    "x-passphrase",
    "telemetry-passphrase",
    "x-telemetry-passphrase",
    "game-telemetry-passphrase",
)
# Also sent as "authorization: Bearer <passphrase>", the usual gRPC way.
SEND_AUTHORIZATION = True

# A field in the request message whose name says it carries the passphrase.
FIELD_HINT = re.compile(r"pass(phrase|word)?|secret|auth|token", re.I)

MAX_LEN = 256


def _file():
    return data_dir() / "telemetry-passphrase"


def clean(text: str | None) -> str:
    """What the member pasted, without the spaces, quotes and line breaks a clipboard can add."""
    s = (text or "").strip().strip("\"'`").strip()
    s = re.sub(r"[\r\n\t]+", "", s)
    return s[:MAX_LEN]


def load() -> str | None:
    try:
        import keyring  # type: ignore
        v = keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
        if v:
            return v
    except Exception:
        pass
    f = _file()
    try:
        return f.read_text(encoding="utf-8").strip() or None if f.exists() else None
    except OSError:
        return None


def save(value: str) -> None:
    try:
        import keyring  # type: ignore
        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, value)
        f = _file()
        if f.exists():
            f.unlink()
        return
    except Exception:
        pass
    f = _file()
    f.write_text(value, encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass


def clear() -> None:
    try:
        import keyring  # type: ignore
        keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception:
        pass
    f = _file()
    try:
        if f.exists():
            f.unlink()
    except OSError:
        pass


def metadata(value: str | None) -> list[tuple[str, str]] | None:
    """The gRPC metadata to send with every call, or None without a passphrase."""
    if not value:
        return None
    md = [(k, value) for k in METADATA_KEYS]
    if SEND_AUTHORIZATION:
        md.append(("authorization", f"Bearer {value}"))
    return md


def request_field(descriptor) -> str | None:
    """The name of a string field in a request message meant for the passphrase, if the build has one."""
    try:
        for f in descriptor.fields:
            if f.type == f.TYPE_STRING and FIELD_HINT.search(f.name):
                return f.name
    except Exception:
        pass
    return None


def read_clipboard() -> str | None:
    """The clipboard's text on Windows (the game copies the passphrase there). None elsewhere,
    where the window's own paste is used."""
    if os.name != "nt":
        return None
    try:
        import win32clipboard  # type: ignore
        import win32con  # type: ignore
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            return None
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        return None
