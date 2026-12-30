"""The safety check every write of actionmaps.xml goes through (0.34.2).

Written after 2026-12-15, when the binding editor took Pitch off a player's right stick: while he
looked for a button, the stick moved, the editor swapped his button for that axis without asking,
put the axis on an action that takes no axis, and "Replace it" then removed Pitch. Nothing
stopped it, because the only check was that no other line changed.

assess(old, new, ...) compares the file before and after and returns a Report:

- stop, always: an axis on an action that takes no axis (editor writes; a Restore only warns,
  it puts back what was there); a binding that changes without a line of its own (editor writes)
- confirm, until the player confirmed that one line: a flight control loses its last joystick
  input or its key; an action that takes axes loses its axis; more than three bindings removed

approve(report, acks) gives the GuardPass that writer.write_files() needs for actionmaps.xml. The
pass is bound to the exact bytes that were checked and can be used once, so no code path can
write bindings that were not checked.
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from typing import Callable

from . import actionmaps
from .writer import Refused

MOVE = "spaceship_movement"
# The ship's flight controls (Flight - Movement), with the word the player types to change one.
FLIGHT: dict[tuple[str, str], tuple[str, str]] = {
    (MOVE, "v_pitch"): ("Pitch", "PITCH"),
    (MOVE, "v_yaw"): ("Yaw", "YAW"),
    (MOVE, "v_roll"): ("Roll", "ROLL"),
    (MOVE, "v_strafe_longitudinal"): ("Throttle – Forward / Back", "THROTTLE"),
    (MOVE, "v_strafe_forward"): ("Throttle – Increase", "THROTTLE"),
    (MOVE, "v_strafe_back"): ("Throttle – Decrease", "THROTTLE"),
    (MOVE, "v_strafe_lateral"): ("Strafe left / right", "STRAFE"),
    (MOVE, "v_strafe_vertical"): ("Strafe up / down", "STRAFE"),
    (MOVE, "v_ifcs_speed_limiter_abs"): ("Speed Limiter", "LIMITER"),
    (MOVE, "v_accel_range_abs"): ("Acceleration Limiter", "LIMITER"),
}
JS_AXES = {"x", "y", "z", "rotx", "roty", "rotz", "slider1", "slider2"}
MO_AXES = {"maxis_x", "maxis_y"}
GP_AXES = {"thumblx", "thumbly", "thumbrx", "thumbry"}
MANY = 3          # more removals than this in one write need a confirmation of their own
ALL = "*"         # an ack that covers every confirmation (Undo, Put back, a typed RESTORE)

Lookup = Callable[[str], "dict | None"]          # action name -> catalogue entry (axis, defaults, label)


def is_flight(actionmap: str, action: str) -> bool:
    return (actionmap, action) in FLIGHT


def is_axis(inp: str | None) -> bool:
    kind, _inst, key = actionmaps.parse_input(inp or "")
    k = (key or "").lower()
    return (kind == "joystick" and k in JS_AXES) or (kind == "mouse" and k in MO_AXES) or \
        (kind == "gamepad" and k in GP_AXES)


def label_input(inp: str | None) -> str:
    """'JS4 Y axis', 'JS4 Button 21', 'JS1 Slider 2', 'Key L-Alt + N'; 'none' when there is none."""
    kind, inst, key = actionmaps.parse_input(inp or "")
    if not inp or not kind or not key:
        return "none"
    b = actionmaps.Binding("", "", inp, kind, inst, key, removed=False)
    text = actionmaps.input_label(b)
    if kind == "joystick":
        return f"JS{inst} {text}"
    if kind in ("keyboard", "mouse"):       # the game writes "kb1_mouse4" and "mo1_n" too
        mouse = any(t.startswith(("mouse", "mwheel", "maxis")) for t in key.lower().split("+"))
        return text if mouse and text.startswith("Mouse") else f"{'Mouse' if mouse else 'Key'} {text}"
    return f"Gamepad {text}"


def takes_axis(entry: dict | None) -> bool | None:
    """True or False from the game's own list of actions; None when the action is not in it."""
    if not entry:
        return None
    return bool(entry.get("axis"))


def axis_only(entry: dict | None) -> bool:
    """An axis action that takes no button or key (Pitch, Throttle – Forward / Back): it has axis
    defaults and none on the keyboard. 0.34.2 binds no axes from Link, so these are bound in the game."""
    if not entry or not entry.get("axis"):
        return False
    d = entry.get("defaults") or {}
    return not (d.get("kb") or "").strip()


# ------------------------------------------------------------------ the file

def rebinds(p: actionmaps.Profile) -> dict[tuple[str, str, str], tuple]:
    """(actionmap, action, device prefix) -> (input, activationMode, multiTap), as in the file."""
    out = {}
    for b in p.bindings:
        out[(b.actionmap, b.action, (b.input or "")[:2].lower())] = (b.input, b.activation, b.multitap)
    return out


def effective(rb: dict, lookup: Lookup | None, key: tuple[str, str, str]) -> str:
    """What the action really has for that device type: the player's rebind ('' when he removed
    it), else the game's default (joystick defaults are for js1)."""
    if key in rb:
        inp = rb[key][0] or ""
        _kind, _inst, k = actionmaps.parse_input(inp)
        return inp if k else ""
    entry = lookup(key[1]) if lookup else None
    d = ((entry or {}).get("defaults") or {}).get(key[2]) or ""
    d = d.strip()
    return f"{key[2]}1_{d}" if d else ""


# ------------------------------------------------------------------ the report

@dataclass
class Issue:
    key: str                  # stable id the confirmation refers to
    level: str                # stop | confirm | warn
    text: str
    actionmap: str = ""
    action: str = ""
    prefix: str = ""
    word: str | None = None   # what to type to change a flight control


@dataclass
class Row:
    actionmap: str
    action: str
    prefix: str
    label: str
    before: str
    after: str
    before_label: str
    after_label: str
    flight: bool = False
    verdict: str = "ok"       # ok | confirm | stop
    reasons: list = field(default_factory=list)


@dataclass
class Report:
    rows: list
    issues: list
    infos: list
    digest: str

    @property
    def stops(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "stop"]

    @property
    def confirms(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "confirm"]

    def missing(self, acks) -> list[Issue]:
        acks = set(acks or [])
        if ALL in acks:
            return []
        return [i for i in self.confirms if i.key not in acks]

    def ok(self, acks) -> bool:
        return not self.stops and not self.missing(acks)

    def as_dict(self) -> dict:
        return {"rows": [asdict(r) for r in self.rows], "issues": [asdict(i) for i in self.issues],
                "infos": list(self.infos), "stops": len(self.stops), "confirms": len(self.confirms)}


def assess(old: bytes, new: bytes, *, lookup: Lookup | None, label_of: Callable[[str, str], str] | None = None,
           changes: list | None = None, mode: str = "edit", idle: Callable[[str, str], str] | None = None) -> Report:
    """mode 'edit': the editor, Undo and Put back (changes given); 'file': Restore and Copy, which
    put a whole file in place. idle: is this a line that does nothing any more (moved.Places.old)?
    Nothing is lost when one of those goes."""
    def counts(k: tuple) -> bool:
        return not (idle and idle(k[0], k[1]))
    try:
        a = actionmaps.parse(old) if old else actionmaps.Profile([], [])
    except ET.ParseError:
        a = actionmaps.Profile([], [])
    b = actionmaps.parse(new)
    ra, rb = rebinds(a), rebinds(b)

    def lab(am: str, act: str) -> str:
        if (am, act) in FLIGHT:
            return FLIGHT[(am, act)][0]
        if label_of:
            try:
                got = label_of(am, act)
                if got:
                    return got
            except Exception:  # noqa: BLE001
                pass
        return actionmaps.action_label(act)

    touched = {(c.actionmap, c.action, c.prefix) for c in changes or []}
    keys = sorted(k for k in set(ra) | set(rb) if ra.get(k) != rb.get(k))
    rows: dict[tuple, Row] = {}
    issues: list[Issue] = []
    infos: list[str] = []

    def row(k: tuple) -> Row:
        if k not in rows:
            before, after = effective(ra, lookup, k), effective(rb, lookup, k)
            rows[k] = Row(k[0], k[1], k[2], lab(k[0], k[1]), before, after, label_input(before), label_input(after),
                          flight=is_flight(k[0], k[1]))
        return rows[k]

    def add(k: tuple, level: str, ident: str, text: str, word: str | None = None) -> None:
        issues.append(Issue(ident, level, text, k[0], k[1], k[2], word))
        r = row(k)
        r.reasons.append(text)
        rank = {"ok": 0, "warn": 0, "confirm": 1, "stop": 2}
        if rank[level] > rank[r.verdict]:
            r.verdict = level

    for k in keys:
        r = row(k)
        entry = lookup(k[1]) if lookup else None
        if r.after and is_axis(r.after) and takes_axis(entry) is False:
            add(k, "stop" if mode == "edit" else "warn", f"type:{k[0]}:{k[1]}:{k[2]}", f"{r.label} takes no axis")
        if mode == "edit" and changes is not None and k not in touched:
            add(k, "stop", f"side:{k[0]}:{k[1]}:{k[2]}", f"{r.label} would change without a line of its own")

    # Flight controls: the last joystick input or key must not go without a yes for that line.
    for (am, act), (label, word) in FLIGHT.items():
        for prefix in ("js", "kb"):
            k = (am, act, prefix)
            if not counts(k):
                continue
            before, after = effective(ra, lookup, k), effective(rb, lookup, k)
            if before and not after:
                text = (f"{label} loses {label_input(before)} and has no stick left" if prefix == "js"
                        else f"{label} loses its key {label_input(before)}")
                add(k, "confirm", f"fc:{am}:{act}:{prefix}", text, word)
            elif prefix == "js" and before and after and before != after:
                infos.append(f"{label} moves from {label_input(before)} to {label_input(after)}")
                if is_axis(before) and not is_axis(after):
                    add(k, "confirm", f"fc:{am}:{act}:{prefix}", f"{label} loses its axis {label_input(before)}", word)

    # Other actions that take axes keep them unless the player said yes.
    for k in keys:
        if is_flight(k[0], k[1]) or not counts(k):
            continue
        r = row(k)
        if r.before and is_axis(r.before) and not is_axis(r.after) and takes_axis(lookup(k[1]) if lookup else None):
            add(k, "confirm", f"axis:{k[0]}:{k[1]}:{k[2]}", f"{r.label} loses its axis {label_input(r.before)}")

    removed = [k for k in keys if counts(k) and row(k).before and not row(k).after]
    if len(removed) > MANY:
        issues.append(Issue("many", "confirm", f"{len(removed)} bindings are removed in one go"))

    order = sorted(rows.values(), key=lambda r: ({"stop": 0, "confirm": 1, "ok": 2, "warn": 2}[r.verdict], r.label))
    return Report(order, issues, infos, hashlib.sha256(new).hexdigest())


# ------------------------------------------------------------------ the pass

_KEY = object()


class GuardPass:
    """Proof that these exact bytes were checked and every stop was clear and every confirmation
    given. Single use."""

    __slots__ = ("_digest", "_used")

    def __init__(self, _key: object, digest: str) -> None:
        if _key is not _KEY:
            raise Refused("A guard pass can only come from guard.approve()")
        self._digest = digest
        self._used = False

    def spend(self, data: bytes) -> None:
        if self._used:
            raise Refused("This check was already used")
        if hashlib.sha256(data).hexdigest() != self._digest:
            raise Refused("The bindings changed after they were checked: nothing written")
        self._used = True


def approve(report: Report, acks) -> GuardPass:
    if report.stops:
        raise Refused("Stopped: " + "; ".join(i.text for i in report.stops[:3]))
    miss = report.missing(acks)
    if miss:
        raise Refused("Needs your yes first: " + "; ".join(i.text for i in miss[:3]))
    return GuardPass(_KEY, report.digest)
