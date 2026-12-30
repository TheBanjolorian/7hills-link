"""The binding editor: change single bindings in the game's actionmaps.xml from outside the game.

What it promises the player (Costas, 2026-12-10: "binda en ny knapp utan att det nollställs"):
- Only the rebind lines the player changed are touched. Everything else in the file stays byte
  for byte: the header and its version numbers, the devices, curves, modifiers, every other
  binding. edit_text() works on the text and check() proves it by parsing both versions.
- Nothing is written while that channel's game runs: the game keeps the bindings in memory and
  writes the whole file when it exits, so the changes wait and are written right after it
  closed (and after the backup of that session was taken). They work from the next start.
- Before every write a backup of the file as it is ("before_restore") is taken (manager.py).
- LIVE needs the EditPermit from writer.unlock_live(), given by the warning dialog.

A change sets the input one device type has for one action. The game keeps one rebind per
device type and action: a new joystick input for an action replaces that action's joystick
input, whichever stick it was on. An input of "<prefix><n>_ " (with the space) is how the game
writes "unbound" when the default had an input there. A change with remove=True (0.34.2, for
Undo and Put back) takes the player's rebind for that device type away, so the game's default
counts again.

Every write also goes through the safety check in guard.py (0.34.2); a change carries the
confirmations the player gave for it in `acks`.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from xml.sax.saxutils import quoteattr

from . import actionmaps
from .paths import sub

KIND_OF_PREFIX = {"kb": "keyboard", "mo": "mouse", "js": "joystick", "gp": "gamepad"}
_INPUT_OK = re.compile(r"^(kb|mo|js|gp)([1-9][0-9]?)_([A-Za-z0-9_+]*| )$")
_MODE_OK = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


class EditError(Exception):
    pass


@dataclass
class Change:
    actionmap: str
    action: str
    input: str                       # "js4_button14", "kb1_lalt+n", "js4_ " (unbound)
    mode: str | None = None          # activationMode, from the catalogue's list
    multitap: int | None = None
    label: str = ""                  # for the list in the window
    note: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    remove: bool = False             # take the rebind away: the game's default counts again (0.34.2)
    acks: list = field(default_factory=list)   # guard.py confirmations the player gave (0.34.2)

    @property
    def prefix(self) -> str:
        return self.input[:2].lower()

    def as_dict(self) -> dict:
        return asdict(self)


def validate(c: Change, allowed_modes: set[str] | None) -> None:
    if not c.actionmap or not re.match(r"^[A-Za-z0-9_]+$", c.actionmap):
        raise EditError("Unknown action map")
    if not c.action or not re.match(r"^[A-Za-z0-9_]+$", c.action):
        raise EditError("Unknown action")
    if not _INPUT_OK.match(c.input or ""):
        raise EditError(f"Not an input the game knows: {c.input!r}")
    if c.mode is not None:
        if not _MODE_OK.match(c.mode):
            raise EditError("Not a press type")
        if allowed_modes is not None and c.mode not in allowed_modes:
            raise EditError(f"The game has no press type {c.mode!r}")
    if c.multitap is not None and not (1 <= int(c.multitap) <= 4):
        raise EditError("Taps must be 1 to 4")


def rebind_tag(c: Change) -> str:
    attrs = [f"input={quoteattr(c.input)}"]
    if c.mode:
        attrs.append(f"activationMode={quoteattr(c.mode)}")
    if c.multitap:
        attrs.append(f'multiTap="{int(c.multitap)}"')
    return "<rebind " + " ".join(attrs) + "/>"


# ------------------------------------------------------------------ text editing

def _block(text: str, tag: str, name: str, start: int = 0, end: int | None = None) -> tuple[int, int, bool] | None:
    """(start, end, self_closing) of <tag name="name" ...>...</tag> within text[start:end]."""
    end = len(text) if end is None else end
    m = re.compile(r'<' + tag + r'\s+name="' + re.escape(name) + r'"[^>]*?(/?)>').search(text, start, end)
    if not m:
        return None
    if m.group(1) == "/":
        return m.start(), m.end(), True
    close = text.find("</" + tag + ">", m.end(), end)
    if close < 0:
        raise EditError(f"actionmaps.xml is broken near {tag} {name}")
    return m.start(), close + len("</" + tag + ">"), False


def _indent_at(text: str, pos: int) -> str:
    line_start = text.rfind("\n", 0, pos) + 1
    m = re.match(r"[ \t]*", text[line_start:pos])
    return m.group(0) if m else ""


def _unit(text: str) -> str:
    """The file's indent step (the game writes one space)."""
    m = re.search(r"\n([ \t]+)<ActionProfiles", text)
    return m.group(1) if m else " "


def _cut_lines(text: str, start: int, end: int) -> str:
    """Remove text[start:end] and, when nothing else stands on those lines, the lines themselves."""
    ls = text.rfind("\n", 0, start) + 1
    le = text.find("\n", end)
    le = len(text) if le < 0 else le + 1
    if text[ls:start].strip() == "" and text[end:le].strip() == "":
        return text[:ls] + text[le:]
    return text[:start] + text[end:]


def _remove_rebind(text: str, c: Change) -> str:
    """Take the rebind of c's device type off c's action. Empty action and action map blocks go too,
    as the game writes no empty ones. Nothing to take away: the text stays as it is."""
    prof = re.search(r"<ActionProfiles\b[^>]*>", text)
    prof_end = text.rfind("</ActionProfiles>")
    if not prof or prof_end < 0:
        return text
    am = _block(text, "actionmap", c.actionmap, prof.end(), prof_end)
    if am is None or am[2]:
        return text
    act = _block(text, "action", c.action, am[0], am[1])
    if act is None or act[2]:
        return text
    s, e, _ = act
    rb = re.compile(r'<rebind\b[^>]*\binput="' + re.escape(c.prefix) + r'[0-9]+_[^"]*"[^>]*/>', re.IGNORECASE)
    m = rb.search(text, s, e)
    if not m:
        return text
    text = _cut_lines(text, m.start(), m.end())
    am = _block(text, "actionmap", c.actionmap, prof.end(), text.rfind("</ActionProfiles>"))
    act = _block(text, "action", c.action, am[0], am[1])
    if act and not act[2] and "<rebind" not in text[act[0]:act[1]]:
        text = _cut_lines(text, act[0], act[1])
        am = _block(text, "actionmap", c.actionmap, prof.end(), text.rfind("</ActionProfiles>"))
        if am and not am[2] and "<action" not in text[am[0]:am[1]][1:]:
            text = _cut_lines(text, am[0], am[1])
    return text


def edit_text(text: str, c: Change) -> str:
    if c.remove:
        return _remove_rebind(text, c)
    unit = _unit(text)
    tag = rebind_tag(c)
    prof = re.search(r"<ActionProfiles\b[^>]*>", text)
    prof_end = text.rfind("</ActionProfiles>")
    if not prof or prof_end < 0:
        raise EditError("actionmaps.xml has no ActionProfiles: let the game write it once first")
    am = _block(text, "actionmap", c.actionmap, prof.end(), prof_end)
    if am is None:
        ind = _indent_at(text, prof_end) + unit
        new = (f"{ind}<actionmap name={quoteattr(c.actionmap)}>\n{ind}{unit}<action name={quoteattr(c.action)}>\n"
               f"{ind}{unit}{unit}{tag}\n{ind}{unit}</action>\n{ind}</actionmap>\n")
        line_start = text.rfind("\n", 0, prof_end) + 1
        return text[:line_start] + new + text[line_start:]
    a_start, a_end, a_self = am
    if a_self:
        raise EditError(f"Empty action map {c.actionmap}: let the game write the file once more")
    act = _block(text, "action", c.action, a_start, a_end)
    close_am = text.rfind("</actionmap>", a_start, a_end)
    if act is None:
        ind = _indent_at(text, a_start) + unit
        new = f"{ind}<action name={quoteattr(c.action)}>\n{ind}{unit}{tag}\n{ind}</action>\n"
        line_start = text.rfind("\n", 0, close_am) + 1
        return text[:line_start] + new + text[line_start:]
    s, e, self_closing = act
    if self_closing:
        ind = _indent_at(text, s)
        new = f'<action name={quoteattr(c.action)}>\n{ind}{unit}{tag}\n{ind}</action>'
        return text[:s] + new + text[e:]
    # One rebind per device type: replace the one with the same prefix, else add one.
    rb = re.compile(r'<rebind\b[^>]*\binput="' + re.escape(c.prefix) + r'[0-9]+_[^"]*"[^>]*/>', re.IGNORECASE)
    m = rb.search(text, s, e)
    if m:
        return text[:m.start()] + tag + text[m.end():]
    close = text.rfind("</action>", s, e)
    ind = _indent_at(text, s) + unit
    line_start = text.rfind("\n", 0, close) + 1
    return text[:line_start] + f"{ind}{tag}\n" + text[line_start:]


def _bindings(p: actionmaps.Profile) -> dict[tuple[str, str, str], tuple]:
    out = {}
    for b in p.bindings:
        prefix = (b.input or "")[:2].lower()
        out[(b.actionmap, b.action, prefix)] = (b.input, b.activation, b.multitap)
    return out


def _head(text: str) -> str:
    """Everything before the first actionmap: header, devices, curves, modifiers."""
    i = text.find("<actionmap ")
    if i < 0:
        i = text.find("</ActionProfiles>")
    return text if i < 0 else text[:i]


def check(old: str, new: str, changes: list[Change]) -> None:
    """Prove that new == old with exactly these changes. Raises EditError otherwise."""
    if _head(old).rstrip() != _head(new).rstrip():
        raise EditError("The edit would have touched the devices or settings: nothing written")
    try:
        a = actionmaps.parse(old)
        b = actionmaps.parse(new)
    except ET.ParseError as e:
        raise EditError(f"The edit made a file the game could not read ({e}): nothing written") from e
    ba, bb = _bindings(a), _bindings(b)
    touched = {(c.actionmap, c.action, c.prefix) for c in changes}
    for k in set(ba) | set(bb):
        if k in touched:
            continue
        if ba.get(k) != bb.get(k):
            raise EditError(f"The edit would have changed {k[1]} too: nothing written")
    last: dict[tuple, Change] = {}
    for c in changes:
        last[(c.actionmap, c.action, c.prefix)] = c
    for k, c in last.items():
        want = None if c.remove else (c.input, c.mode, c.multitap)
        if bb.get(k) != want:
            raise EditError(f"{c.action} did not come out as asked: nothing written")
    if [(d.kind, d.instance, d.product) for d in a.devices] != [(d.kind, d.instance, d.product) for d in b.devices]:
        raise EditError("The edit would have changed the devices: nothing written")


def apply(data: bytes, changes: list[Change]) -> bytes:
    text = data.decode("utf-8")
    new = text
    for c in changes:
        new = edit_text(new, c)
    check(text, new, changes)
    return new.encode("utf-8")


# ------------------------------------------------------------------ pending changes

class Pending:
    """Changes per channel: the list the player is building, and the saved ones that wait for
    the game to close. Kept on disk so a save survives a restart of Link."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (sub("game") / "edits.json")
        self.lock = threading.RLock()
        self.draft: dict[str, list[Change]] = {}
        self.saved: dict[str, dict] = {}      # channel -> {"changes": [...], "saved_at": t}
        self.after: dict[str, dict] = {}      # channel -> what was written, for the reset check
        self.edit_error: str | None = None    # why the last write of saved changes failed
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            for ch, v in (d.get("draft") or {}).items():
                self.draft[ch] = [Change(**x) for x in v]
            for ch, v in (d.get("saved") or {}).items():
                self.saved[ch] = {"changes": [Change(**x) for x in v.get("changes") or []], "saved_at": v.get("saved_at")}
            self.after = d.get("after") or {}
        except (OSError, ValueError, TypeError):
            pass

    def _write(self) -> None:
        body = {
            "draft": {ch: [c.as_dict() for c in v] for ch, v in self.draft.items() if v},
            "saved": {ch: {"changes": [c.as_dict() for c in v["changes"]], "saved_at": v["saved_at"]}
                      for ch, v in self.saved.items() if v.get("changes")},
            "after": self.after,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(body), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, channel: str, c: Change) -> None:
        with self.lock:
            lst = self.draft.setdefault(channel, [])
            # A newer change for the same action and device type replaces the older one.
            lst[:] = [x for x in lst if (x.actionmap, x.action, x.prefix) != (c.actionmap, c.action, c.prefix)]
            lst.append(c)
            self._write()

    def put_draft(self, channel: str, changes: list[Change]) -> None:
        """The unsaved changes as they were a step ago, for Undo (0.48.0), or without one line of them."""
        with self.lock:
            self.draft[channel] = list(changes)
            self._write()

    def save(self, channel: str) -> list[Change]:
        """Move the draft to 'saved' (waiting to be written)."""
        with self.lock:
            changes = self.draft.get(channel) or []
            if not changes:
                return []
            prev = (self.saved.get(channel) or {}).get("changes") or []
            keys = {(c.actionmap, c.action, c.prefix) for c in changes}
            merged = [c for c in prev if (c.actionmap, c.action, c.prefix) not in keys] + changes
            self.saved[channel] = {"changes": merged, "saved_at": time.time()}
            self.draft[channel] = []
            self._write()
            return merged

    def waiting(self, channel: str) -> list[Change]:
        return list((self.saved.get(channel) or {}).get("changes") or [])

    def written(self, channel: str, changes: list[Change], bindings: int, before_id: str | None,
                write_id: str | None = None) -> None:
        with self.lock:
            self.saved.pop(channel, None)
            self.after[channel] = {"at": time.time(), "bindings": bindings, "before": before_id,
                                   "expect": [[c.actionmap, c.action, c.input] for c in changes if not c.remove],
                                   "checked": False, "write": write_id}
            self._write()

    def add_waiting(self, channel: str, changes: list[Change]) -> None:
        """Undo and Put back while the game runs (0.34.2): written with the rest when it closes."""
        with self.lock:
            prev = (self.saved.get(channel) or {}).get("changes") or []
            keys = {(c.actionmap, c.action, c.prefix) for c in changes}
            self.saved[channel] = {"changes": [c for c in prev if (c.actionmap, c.action, c.prefix) not in keys] + list(changes),
                                   "saved_at": time.time()}
            self._write()

    def keep(self, channel: str) -> None:
        """The player answered Keep (or Undo) to "Keep or undo?" (0.34.2)."""
        with self.lock:
            a = self.after.get(channel)
            if a:
                a["kept"] = True
                self._write()

    def hold(self) -> int:
        """What waits for a game to close goes back to not saved (0.61.0): nothing is lost and nothing is
        written until the player saves again. How many changes that was."""
        with self.lock:
            n = 0
            for ch, v in self.saved.items():
                draft = self.draft.get(ch) or []
                keys = {(c.actionmap, c.action, c.prefix) for c in draft}
                back = [c for c in v.get("changes") or [] if (c.actionmap, c.action, c.prefix) not in keys]
                self.draft[ch] = back + draft
                n += len(v.get("changes") or [])
            if n:
                self.saved = {}
                self._write()
            return n

    def drop_waiting(self, channel: str) -> None:
        with self.lock:
            self.saved.pop(channel, None)
            self._write()

    def mark_checked(self, channel: str, reset: dict | None) -> None:
        with self.lock:
            a = self.after.get(channel)
            if a:
                a["checked"] = True
                a["reset"] = reset
                self._write()

    def clear_reset(self, channel: str) -> None:
        with self.lock:
            a = self.after.get(channel)
            if a and a.get("reset"):
                a["reset"] = None
                self._write()


def reset_check(after: dict, files_now: dict[str, bytes]) -> dict | None:
    """After the first session that followed an editor write: did the game throw the bindings away?
    Returns a description of the reset, or None when the bindings are as written."""
    from .gamefiles import ACTIONMAPS
    data = files_now.get(ACTIONMAPS)
    if not data:
        return {"why": "The bindings file is gone", "before": after.get("before")}
    try:
        p = actionmaps.parse(data)
    except ET.ParseError:
        return {"why": "The game wrote a bindings file Link cannot read", "before": after.get("before")}
    have = {(b.actionmap, b.action, b.input) for b in p.bindings}
    missing = [e for e in after.get("expect") or [] if tuple(e) not in have]
    n = len(p.active)
    was = int(after.get("bindings") or 0)
    if was >= 10 and n < was / 2:
        return {"why": f"Only {n} of your {was} bindings are left", "before": after.get("before"), "missing": len(missing)}
    if after.get("expect") and len(missing) == len(after["expect"]):
        return {"why": "The game did not keep the bindings you saved", "before": after.get("before"), "missing": len(missing)}
    return None
