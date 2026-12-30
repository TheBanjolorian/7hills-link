"""The only code in 7Hills Link that writes settings files into a Star Citizen folder.

(gamecfg.py writes Link's own lines in user.cfg; that is separate and unchanged.)

Rules (Costas, 2026-11-22, widened 2026-12-10):
- LIVE is the template. Two things may write to LIVE, nothing else:
  1. Restore, and Copy from another channel (2026-12-30), after the player typed RESTORE for that one
     time (Confirmation).
  2. The binding editor's Save, after the player unlocked LIVE behind a warning (EditPermit).
     It writes actionmaps.xml only, and only the lines the player changed (editor.py).
  Filling a new channel, automatic backups, anything else: refused.
- Every path must stay inside the channel folder and be a file gamefiles.py knows.
- Writes are atomic: a .7hl.tmp file next to the target, then a rename, then a read-back.
- actionmaps.xml is written only with a GuardPass from guard.approve() for exactly those bytes
  (0.34.2): every write of bindings has been through the safety check.
"""

from __future__ import annotations

import os
from pathlib import Path

from .gamefiles import ACTIONMAPS, is_safe_rel

CONFIRM_WORD = "RESTORE"


class Refused(Exception):
    pass


_KEY = object()


class Confirmation:
    """Proof the player typed RESTORE for one restore. Single use."""

    __slots__ = ("_used", "_target")

    def __init__(self, _key: object, target: str) -> None:
        if _key is not _KEY:
            raise Refused("A confirmation can only come from confirm()")
        self._used = False
        self._target = target.upper()

    def spend(self, channel: str) -> None:
        if self._used:
            raise Refused("This confirmation was already used")
        if channel.upper() != self._target:
            raise Refused("The confirmation was given for another channel")
        self._used = True


class EditPermit:
    """Proof the player unlocked LIVE for the binding editor. Lasts until Link closes or the
    player locks LIVE again; covers actionmaps.xml only."""

    __slots__ = ("_valid",)

    def __init__(self, _key: object) -> None:
        if _key is not _KEY:
            raise Refused("A permit can only come from unlock_live()")
        self._valid = True

    def revoke(self) -> None:
        self._valid = False

    @property
    def valid(self) -> bool:
        return self._valid


def confirm(typed: str, target_channel: str) -> Confirmation:
    if (typed or "") != CONFIRM_WORD:
        raise Refused(f"Type {CONFIRM_WORD} to confirm")
    return Confirmation(_KEY, target_channel)


def unlock_live(acknowledged: bool) -> EditPermit:
    """Called only from the warning dialog's Unlock LIVE button."""
    if acknowledged is not True:
        raise Refused("Unlock LIVE from the warning first")
    return EditPermit(_KEY)


def is_live(folder: Path) -> bool:
    return folder.name.upper() == "LIVE"


def write_files(folder: Path, files: dict[str, bytes], *, confirmation: Confirmation | None = None,
                permit: EditPermit | None = None, guard=None) -> list[str]:
    """Write files (relative paths) into a channel folder. Returns the paths written."""
    folder = Path(folder)
    channel = folder.name.upper()
    if ACTIONMAPS in files:
        from .guard import GuardPass
        if not isinstance(guard, GuardPass):
            raise Refused("Link checks every change to your bindings before it writes them: nothing written")
    if permit is not None:
        if not isinstance(permit, EditPermit) or not permit.valid:
            raise Refused("LIVE is locked again. Unlock it to save.")
        if set(files) != {ACTIONMAPS}:
            raise Refused("The binding editor writes actionmaps.xml only")
    elif is_live(folder):
        if not isinstance(confirmation, Confirmation):
            raise Refused("LIVE is the template. Only Restore or Copy with RESTORE typed, or the binding editor "
                          "after Unlock LIVE, can change it.")
        confirmation.spend(channel)
    elif confirmation is not None:
        confirmation.spend(channel)
    base = folder.resolve()
    targets: list[tuple[Path, bytes, str]] = []
    for rel, data in files.items():
        if not is_safe_rel(rel):
            raise Refused(f"Not a file 7Hills Link manages: {rel}")
        p = (folder / rel).resolve()
        if base not in p.parents:
            raise Refused(f"Outside the game folder: {rel}")
        targets.append((p, data, rel))
    if ACTIONMAPS in files:
        guard.spend(files[ACTIONMAPS])
    written = []
    for p, data, rel in targets:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".7hl.tmp")
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
        if p.read_bytes() != data:
            raise OSError(f"Verify failed for {rel}")
        written.append(rel)
    return written
