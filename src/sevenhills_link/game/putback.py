"""Put back bindings from any backup, Known good and patch day (0.35.0).

- Put back: compare a backup's bindings with the channel's now, line by line, and write back the
  lines the player ticks (through the safety check, with a backup first, waiting while the game
  runs). A line that takes back an input another action holds now brings that action back too
  ("goes with"), so no input ends up on two actions by accident.
- Known good: one backup per channel the player pins. The watch then compares with it, and the
  Game tab says how many bindings differ from it.
- Patch day: when a channel's game build changes, the bindings of the last session on the old
  build are compared with the new ones, and what the patch took away is offered back, only for
  actions the new build still has.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import actionmaps, editor, guard
from .paths import sub


class Pins:
    """Known good per channel and the patch days already seen, in game/known_good.json."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (sub("game") / "known_good.json")
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        self.good: dict[str, str] = {str(k).upper(): str(v) for k, v in (d.get("good") or {}).items()}
        self.patch_seen: dict[str, str] = {str(k).upper(): str(v) for k, v in (d.get("patch_seen") or {}).items()}

    def _write(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"good": self.good, "patch_seen": self.patch_seen}), encoding="utf-8")
        tmp.replace(self.path)

    def set_good(self, channel: str, backup_id: str | None) -> None:
        if backup_id:
            self.good[channel.upper()] = str(backup_id)
        else:
            self.good.pop(channel.upper(), None)
        self._write()

    def seen_patch(self, channel: str, build: str) -> None:
        self.patch_seen[channel.upper()] = str(build)
        self._write()


def _key(k: tuple) -> str:
    return f"{k[0]}|{k[1]}|{k[2]}"


def diff(now: dict, back: dict, label_of, lookup=None) -> list[dict]:
    """The lines that differ between a backup (`back`) and now, as rows for the Put back page.
    `now` and `back` are guard.rebinds() of the two files. Compared as the game uses them: a rebind,
    else the game's default (`lookup`), so an explicit "unbound" and a missing default are equal."""
    rows: list[dict] = []
    for k in sorted(set(now) | set(back)):
        a_eff = guard.effective(now, lookup, k)
        b_eff = guard.effective(back, lookup, k)
        a, b = now.get(k), back.get(k)
        same_input = a_eff.lower() == b_eff.lower()
        same_mode = ((a[1] if a else None) or None) == ((b[1] if b else None) or None) and \
            ((a[2] if a else None) or None) == ((b[2] if b else None) or None)
        if same_input and (same_mode or not a_eff):
            continue
        rows.append({"key": _key(k), "actionmap": k[0], "action": k[1], "prefix": k[2],
                     "label": (label_of(k[0], k[1]) if label_of else None) or actionmaps.action_label(k[1]),
                     "flight": guard.is_flight(k[0], k[1]), "now": a_eff or None, "backup": b_eff or None,
                     "now_label": guard.label_input(a_eff), "backup_label": guard.label_input(b_eff),
                     # back: the backup had something there; added: only now has it
                     "status": "back" if b_eff else "added", "goes_with": None,
                     "exists": (lookup(k[1]) is not None) if lookup else None})
    # A line that takes an input back from another action brings that action with it.
    by_key = {r["key"]: r for r in rows}
    for r in rows:
        if r["status"] != "back" or not r["backup"]:
            continue
        for o in rows:
            if o is r or o["goes_with"] or o["prefix"] != r["prefix"]:
                continue
            if (o["now"] or "").lower() == r["backup"].lower():
                o["goes_with"] = r["key"]
                o["frees"] = guard.label_input(r["backup"])
    for o in rows:
        if o["goes_with"]:
            o["goes_with_label"] = by_key[o["goes_with"]]["label"]
    return rows


def changes(rows: list[dict], keys: list[str], back: dict) -> list:
    """editor.Changes that put the ticked lines (and what goes with them) back as in the backup."""
    want = set(keys)
    for r in rows:
        if r.get("goes_with") in want:
            want.add(r["key"])
    out = []
    for r in rows:
        if r["key"] not in want:
            continue
        k = (r["actionmap"], r["action"], r["prefix"])
        val = back.get(k)
        if val and val[0]:
            # As the backup had it: the rebind, or the backup's own "unbound" for that device.
            out.append(editor.Change(k[0], k[1], val[0], val[1], val[2], label=r["label"], note="putback",
                                     acks=[guard.ALL]))
        else:
            # The backup had no line here: take ours away, so the game's default counts again.
            out.append(editor.Change(k[0], k[1], r["now"] or f"{k[2]}1_ ", remove=True, label=r["label"],
                                     note="putback", acks=[guard.ALL]))
    return out
