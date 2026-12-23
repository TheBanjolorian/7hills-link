"""The game's telemetry passphrase (Star Citizen 5.x: Options → Game Telemetry Passphrase).

When the game requires it, every app that connects to the local telemetry API must send the
passphrase the player copies from the game's menu. "New Game Telemetry Passphrase" makes a new
one and cuts off connected apps until they get it.

Rules:
- 7Hills Link makes one per PC and writes it to each install's user.cfg (the cvar below; the
  game reads it at start), so the member never has to copy it. Pasting stays for a passphrase
  made in the game's menu. Link never reads the one the game saves in the profile.
- It is kept like the device key: Windows Credential Manager through keyring, with a file
  readable only by the owner as a fallback.
- It never goes to 7Net, into a log, or into the window's status: only whether one is set.

How it reaches the game (5.0 PTU build 13350365, StarCitizen.exe): the cvar's help text reads
"Passphrase that telemetry clients send as 'authorization: Bearer <passphrase>'". So it goes as
gRPC metadata on every call, nothing else. The game's own check (GameTelemetryPassphrase) refuses
a passphrase that starts or ends with '-'. The game keeps it in the cvar
server.game.telemetry.passphrase.
"""

from __future__ import annotations

import os
import re

from .paths import data_dir

KEYRING_SERVICE = "7HillsLink"
KEYRING_USER = "game-telemetry-passphrase"

CVAR = "server.game.telemetry.passphrase"
MAX_LEN = 128          # the game's limit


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


def generate() -> str:
    """A new passphrase: letters and digits only, so it is fine in user.cfg and never starts or ends with '-'."""
    import secrets
    return "7hl" + secrets.token_hex(16)


def problem(value: str) -> str | None:
    """Why the game would refuse this passphrase, or None. Mirrors the game's own check."""
    if value.startswith("-") or value.endswith("-"):
        return "That does not look like the game's passphrase: it cannot start or end with '-'."
    if any(ord(c) < 0x21 or ord(c) > 0x7E for c in value):
        return "That does not look like the game's passphrase: it has spaces or other characters the game never uses."
    return None


def metadata(value: str | None) -> list[tuple[str, str]] | None:
    """The gRPC metadata to send with every call, or None without a passphrase."""
    if not value:
        return None
    return [("authorization", f"Bearer {value}")]


def write_clipboard(text: str) -> bool:
    """Put text on the clipboard on Windows (the console commands under Assist). False elsewhere,
    where the window copies with its own clipboard."""
    if os.name != "nt":
        return False
    try:
        import win32clipboard  # type: ignore
        import win32con  # type: ignore
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
            return True
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        return False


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
