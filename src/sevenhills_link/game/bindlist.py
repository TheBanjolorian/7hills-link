"""The bindings as lists, for My bindings and New binding under Assist (0.50.0).

layout.py answers "what is on this button?". This is the other way round, for every device:

- bound(): everything that is set in the game, read from the game's own file: what the player has bound, on
  joysticks, keys and mouse buttons, what the player has taken off, and what the game itself has there until
  the player changes it. In the game's own groups and order, under the game's own names. What is not saved yet
  stands in it already, each line marked, so one line can be taken back. A line that a patch has left behind
  (moved.py) stands where the game has the action now, and is said to do nothing.
- choices(): the game's list to pick from. The game has Landing System as three actions (Toggle, Deploy,
  Retract); here it is one line with three kinds, as one looks for it.
- look(): before something is put on a button or a key: what is there now, and what one press would then do.

Nothing is changed here. The way back is layout.change().
"""

from __future__ import annotations

import re

from . import actionmaps, guard, joysticks, keycaps, layout, moved, press

NO_GROUP = "Other"
# What the game writes last in a name to tell the kinds of one thing apart: "Landing System (Deploy)".
_KIND = re.compile(r"(?:toggle|enable|disable|on|off|deploy|retract|initiate|tap|hold|press|short press|long press|set|release|abs\.?|rel\.?)"
                   r"(?:\s*[/,]\s*(?:toggle|enable|disable|on|off|hold|tap|press))?|toggle on / off", re.IGNORECASE)
_IN_BRACKETS = re.compile(r"^(.*?)\s*[-:]?\s*\(([^()]+)\)$")
_LAST = re.compile(r"^(.*\S)\s+-\s+([^-]+)$")
_FIRST = re.compile(r"^(Enable / Disable|Enable|Disable|Toggle)\s+(.+)$")
_LONG = {"abs": "Absolute", "rel": "Relative"}


# ------------------------------------------------------------------ names

def words_of(action: str) -> str:
    """"pc_qs_weapons_pit_primary" -> "qs weapons pit primary", "toggleHelmetState" -> "toggle helmet state"."""
    s = re.sub(r"^(v|pc|pl|ui)_", "", action)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s).replace("_", " ").lower().strip()


def split_kind(label: str) -> tuple[str, str]:
    """(what it is, which kind of it): "Landing System (Deploy)" -> ("Landing System", "Deploy")."""
    m = _IN_BRACKETS.match(label)
    if m and _KIND.fullmatch(m.group(2).strip()):
        base, kind = m.group(1), m.group(2).strip()
        more = _LAST.match(base)
        if more and _KIND.fullmatch(more.group(2).strip()):
            return more.group(1), more.group(2).strip() + ", " + kind.lower()
        return (base, kind) if base else (label, "")
    m = _LAST.match(label)
    if m and _KIND.fullmatch(m.group(2).strip()):
        return m.group(1), m.group(2).strip()
    m = _FIRST.match(label)
    if m:
        return m.group(2)[:1].upper() + m.group(2)[1:], m.group(1)
    return label, ""


def group_label(entry: dict | None, actionmap: str) -> str:
    """The game's own group. It writes one of them two ways ("E.V.A - All", "E.V.A. - Zero-G Traversal")."""
    if not entry or entry.get("map") != actionmap:
        return layout.area(actionmap)
    return layout.clean(entry.get("map_label") or "").replace("E.V.A - ", "E.V.A. - ") or NO_GROUP


class Names:
    """The game's name for every action of a channel, told apart where the game uses one name twice."""

    def __init__(self, m, ch: str) -> None:
        self.places = m.places(ch)
        self.rows = [a for a in m.catalogue.rows(ch) if a.get("ui", True)]
        self.at = {(a["map"], a["name"]): i for i, a in enumerate(self.rows)}
        self.group_of = {a["map"]: group_label(a, a["map"]) for a in self.rows}
        self.groups = list(dict.fromkeys(self.group_of.values()))
        have = {a["name"] for a in self.rows}
        self.label, seen = {}, {}
        for a in self.rows:
            text = layout.clean(a.get("label") or actionmaps.action_label(a["name"]))
            # "Headlights (Enable)" is what the game calls both the one that puts them on and the one that puts them out.
            if a["name"].endswith("_off") and a["name"][:-3] + "on" in have:
                text = text.replace("(Enable)", "(Disable)")
            self.label[(a["map"], a["name"])] = text
            if layout.for_sticks(a["name"]):
                seen.setdefault((group_label(a, a["map"]), text.lower()), []).append((a["map"], a["name"]))
        self.hint = {k: words_of(k[1]) for same in seen.values() if len(same) > 1 for k in same}

    def of(self, m, ch: str, actionmap: str, action: str) -> tuple[str, str, str, int]:
        """(group, name, what tells it from another of that name, place in the game's order)."""
        k = (actionmap, action)
        if k in self.at:
            a = self.rows[self.at[k]]
            return group_label(a, actionmap), self.label[k], self.hint.get(k, ""), self.at[k]
        entry = m.catalogue.entry(ch, actionmap, action)
        name = layout.clean((entry or {}).get("label") or actionmaps.action_label(action))
        return self.group_of.get(actionmap) or group_label(entry, actionmap), name, "", len(self.rows)


# ------------------------------------------------------------------ what is set

def _row(m, ch: str, names: Names, kinds, actionmap: str, action: str, raw: str, mode, taps, src: str) -> dict:
    group, label, hint, order = names.of(m, ch, names.places.home(actionmap, action), action)
    prefix, _, key = raw.partition("_")
    dev = prefix[:2].lower()
    if dev in ("kb", "mo"):         # the game writes "f5+lalt" and "lalt+n" alike: here what is held always stands first
        key = keycaps.joined(key)
        raw = f"{prefix}_{key}"
    main, held = layout.split(key) if dev == "js" else (key.lower(), [])
    axis = guard.is_axis(raw)
    row = {"map": actionmap, "action": action, "prefix": dev, "group": group, "label": label, "hint": hint,
            "device": f"js{prefix[2:]}" if dev == "js" else "mouse" if dev in ("kb", "mo") and keycaps.on_mouse(key)
            else "gamepad" if dev == "gp" else "keyboard",
            "input": main, "with": held, "raw": raw.lower(), "kind": "" if axis else kinds(actionmap, action, mode, taps), "axis": axis,
            "src": src, "state": "", "clash": "", "key": "", "order": order,
            "old": names.places.old(actionmap, action), "home": names.places.home(actionmap, action), "says": names.places.words(actionmap, action)}
    if dev in ("kb", "mo"):         # what it looks like on the keyboard: where it answers, with what held, and a word that fits
        row["face"] = keycaps.face(row | {"map": row["home"]})
    return row


def _set(m, ch: str, prof, names: Names, kinds) -> dict[tuple, dict]:
    """(action map, action, device type) -> its line, for what the player has set or taken off and for the
    game's own keys and mouse buttons that are left as they were."""
    out: dict[tuple, dict] = {}
    for b, _old in names.places.shown(prof.bindings):
        dev = (b.input or "")[:2].lower()
        if b.kind is None:
            continue
        if b.removed:
            entry = m.catalogue.entry(ch, b.actionmap, b.action)
            own = ((entry or {}).get("defaults") or {}).get(dev) or ""
            if own.strip():         # nothing of the game's to put back, then it is only a button without anything
                out[(b.actionmap, b.action, dev)] = _row(m, ch, names, kinds, b.actionmap, b.action, f"{dev}1_{own.strip()}", None, None, "off")
            continue
        out[(b.actionmap, b.action, dev)] = _row(m, ch, names, kinds, b.actionmap, b.action, b.input, b.activation, b.multitap, "mine")
    changed = {(b.actionmap, b.action, (b.input or "")[:2].lower()) for b in prof.bindings}
    sticks = {s["js"] for s in joysticks.game_sticks(prof)}
    for a in names.rows:
        for dev in ("kb", "mo", "js"):
            key = ((a.get("defaults") or {}).get(dev) or "").strip()
            if not key or (a["map"], a["name"], dev) in changed or dev == "js" and (1 not in sticks or not layout.for_sticks(a["name"])):
                continue
            out[(a["map"], a["name"], dev)] = _row(m, ch, names, kinds, a["map"], a["name"], f"{dev}1_{key}", None, None, "default")
    return out


def _mark_clashes(rows: list[dict]) -> None:
    """Which lines one press sets off together. On a joystick the game's defaults are left out, as on the drawing, and Link's own
    keys are not held against them either: the game has something on nearly every key, somewhere."""
    by: dict[str, list[dict]] = {}
    for r in rows:
        if r["src"] in ("mine", "link") or r["src"] == "default" and r["prefix"] != "js":
            if r["state"] != "gone" and not r["with"] and not r["old"]:
                by.setdefault(keycaps.spot(r["raw"]), []).append(r)
    for same in by.values():
        for i, a in enumerate(same):
            for b in same[i + 1:]:
                if "default" in (a["src"], b["src"]) and (a["src"] == b["src"] or "link" in (a["src"], b["src"])):
                    continue                # the game's own way of using one key twice
                got = "press" if a["axis"] and press.together(a["map"], b["map"]) else "" if a["axis"] else \
                    press.meet((a["map"], a["kind"]), (b["map"], b["kind"]))
                for r in (a, b):
                    r["clash"] = got if got == "press" or not r["clash"] else r["clash"]


def bound(m, channel: str, own: dict[str, str] | None = None) -> dict:
    """{"groups": the game's, in its order, "rows": one line for each action and device type}. own: better names
    for Link's own buttons, by key (as layout.layout takes them)."""
    ch = str(channel).upper()
    _now, after, prof, _why = layout.profiles(m, ch)
    names = Names(m, ch)
    kinds = m.kinds(ch) or press.kinds_from(lambda am, act: None)
    rows: list[dict] = []
    if prof is not None:
        was, now = _set(m, ch, after, names, kinds), _set(m, ch, prof, names, kinds)
        # What a patch had left behind and has a line where the game has it now: that is one line that is new.
        came: dict[tuple, list[dict]] = {}
        for k, a in was.items():
            new = names.places.line(k)
            if a["old"] == moved.MOVED and k not in now and now.get(new, {}).get("src") in ("mine", "off"):
                came.setdefault(new, []).append(a)
        there = {id(a) for old in came.values() for a in old}
        for k in {**was, **now}:
            a, b = was.get(k), now.get(k)
            if id(a) in there:
                continue
            on = b is not None and b["src"] != "off"
            if on and k in came:
                a = next((x for x in came[k] if x["raw"] == b["raw"]), came[k][0])
                rows.append(b | {"state": "new", "was": "" if a["raw"] == b["raw"] or a["src"] == "off" else a["raw"], "moved": a["raw"] == b["raw"],
                                 "was_off": a["src"] == "off"})
                continue
            if a == b:
                rows.append(b)
            elif a is not None and a["src"] != "off" and not on:
                rows.append(a | {"state": "gone"})
            elif on:
                rows.append(b | {"state": "back" if a is not None and a["src"] == "off" and b["src"] == "default" else "new",
                                 "was": a["raw"] if a is not None and a["src"] != "off" else "", "was_off": a is not None and a["src"] == "off"})
            elif b is not None:
                rows.append(b)
    reading, live, match = layout.live_sticks(m, joysticks.game_sticks(prof))
    for sid, x in layout.links(m, ch, live, match):
        name = (own or {}).get(x["key"]) or x["short"]
        rows.append({"map": "", "action": "", "prefix": "js", "group": layout.OWN, "label": name, "hint": "", "device": sid, "input": x["input"],
                     "with": x["with"], "raw": f"{sid}_{x['input']}".lower(), "kind": x["kind"], "axis": False, "src": "link", "state": "", "clash": "",
                     "key": x["key"], "order": len(names.rows) + 1, "old": "", "home": "", "says": ""})
    for x in m.link_keys():             # and Link's own on the keyboard and the mouse, which are read by Windows' key
        inp = keycaps.joined(x["input"])
        dev = "mouse" if keycaps.on_mouse(inp) else "keyboard"
        row = {"map": "", "action": "", "prefix": "mo" if dev == "mouse" else "kb", "group": layout.OWN, "label": (own or {}).get(x["key"]) or x["name"],
               "hint": "", "device": dev, "input": inp, "with": [], "raw": f"{'mo' if dev == 'mouse' else 'kb'}1_{inp}", "kind": press.WHILE, "axis": False,
               "src": "link", "state": "", "clash": "", "key": x["key"], "order": len(names.rows) + 1, "old": "", "home": "", "says": ""}
        rows.append(row | {"face": keycaps.face(row)})
    _mark_clashes(rows)
    # Without the game's list the groups are Link's own, in the order of the drawing's filters.
    more = sorted({r["group"] for r in rows} - {*names.groups, layout.OWN}, key=lambda g: (layout.AREAS.index(g) if g in layout.AREAS else 99, g))
    groups = [*names.groups, *more, layout.OWN]
    place = {g: i for i, g in enumerate(groups)}
    rows.sort(key=lambda r: (place[r["group"]], r["order"], r["label"].lower(), r["raw"]))
    return {"groups": groups, "rows": rows}


# ------------------------------------------------------------------ what can be

def choices(m, channel: str) -> dict:
    """{"groups": the game's, "rows": [{"g": which group, "name", "hint", "ax", "kinds": [{"t": "Deploy", "label": the whole
    name, "map", "action", "keys": the game's own key, "kind": how it is pressed, "ax", "flight"}]}]}. ax: layout.axis_of."""
    ch = str(channel).upper()
    names, kinds = Names(m, ch), m.kinds(ch) or press.kinds_from(lambda am, act: None)
    rows: dict[tuple, dict] = {}
    for a in names.rows:
        if not layout.for_sticks(a["name"]):
            continue
        k = (a["map"], a["name"])
        group, label, hint, _order = names.of(m, ch, *k)
        base, kind = (label, "") if hint else split_kind(label)
        ax = layout.axis_of(a)
        d = a.get("defaults") or {}
        row = rows.setdefault((group, base.lower(), hint, ax == 2), {"g": names.groups.index(group), "name": base, "hint": hint, "ax": 0, "kinds": []})
        row["ax"] = max(row["ax"], ax)
        row["kinds"].append({"t": kind, "label": label, "map": k[0], "action": k[1], "keys": (d.get("kb") or "").strip() or (d.get("mo") or "").strip(),
                             "kind": "" if ax == 2 else kinds(k[0], k[1], None, None), "ax": ax, "flight": guard.is_flight(*k)})
    out = []
    for row in rows.values():
        if len(row["kinds"]) == 1:          # one of a kind keeps its whole name: "Autoland (Hold)"
            row["name"], row["kinds"][0]["t"] = row["kinds"][0]["label"], ""
        else:
            for x in row["kinds"]:          # "Pin Selected Target" beside "Pin Selected Target (Hold)"
                x["t"] = _LONG.get(x["t"].lower().rstrip("."), x["t"]) or press.WORDS.get(x["kind"], "Axis")
        out.append(row)
    return {"groups": names.groups, "rows": out}


# ------------------------------------------------------------------ before it is added

def look(m, channel: str, actionmap: str, action: str, raw: str, kind: str | None = None, own: dict[str, str] | None = None) -> dict:
    """What is on this button or key now, and what one press does with this action beside it.
    {"raw": the key or button as it will be written, "now": where the action is today on that kind of device, "on": [{"label", "map", "action", "raw", "src", "key", "meets"}],
     "more": how many of the game's own answer to that key somewhere else (on foot while this is for the seat),
     "clash": "press", "hold" or "", "note": the sentence, "stop": why it cannot be there, "kind": how it would be
     pressed, "was": how it is pressed today}."""
    ch, raw = str(channel).upper(), str(raw or "").lower()
    prefix = raw[:2]
    if prefix in ("kb", "mo") and "_" in raw:
        raw = raw.partition("_")[0] + "_" + keycaps.joined(raw.partition("_")[2])
    entry = m.catalogue.entry(ch, actionmap, action) or {}
    if action and prefix in ("kb", "mo"):
        prof = layout.profiles(m, ch)[2]
        raw = keycaps.written(raw, guard.rebinds(prof) if prof else {}, entry, actionmap, action)
        prefix = raw[:2]
    kinds = m.kinds(ch) or press.kinds_from(lambda am, act: None)
    axis = guard.is_axis(raw)
    name = layout.short(action, layout.clean(entry.get("label") or actionmaps.action_label(action)))
    stop = ""
    if axis and guard.takes_axis(entry) is False:
        stop = f"{name} takes no axis. Press a button or a key for it"
    elif not axis and entry and layout.axis_of(entry) == 2:
        stop = f"{name} is an axis. Move the axis you want it on"
    mode, taps = layout.own_press(m, ch, actionmap, action, prefix)
    mine = {"map": actionmap, "action": action, "short": name, "src": "mine", "with": [], "axis_input": axis, "old": "",
            "kind": "" if axis else kind or kinds(actionmap, action, mode, taps)}
    rows = [r for r in bound(m, ch, own)["rows"] if r["src"] != "off" and r["state"] != "gone" and not r["old"]]
    now = next((r["raw"] for r in rows if action and (r["map"], r["action"], r["prefix"]) == (actionmap, action, prefix)), "")
    here = [r for r in rows if keycaps.spot(r["raw"]) == keycaps.spot(raw) and not r["with"] and not (r["map"] == actionmap and r["action"] == action and r["src"] != "link")]
    on, more = [], 0
    for r in here:
        meets = "press" if axis and press.together(actionmap, r["map"]) else "" if axis else press.meet((actionmap, mine["kind"]), (r["map"], r["kind"]))
        if r["src"] == "default" and not meets and not press.together(actionmap, r["map"]):
            more += 1                   # the game's own F on foot, while this one is for the seat
            continue
        on.append({"label": layout.short(r["action"], r["label"]) if r["src"] != "link" else r["label"], "map": r["map"], "action": r["action"],
                   "raw": r["raw"], "prefix": r["prefix"], "src": r["src"], "key": r["key"], "kind": r["kind"], "meets": meets})
    beside = [mine, *({"map": x["map"], "action": x["action"], "short": x["label"], "src": "link" if x["src"] == "link" else "mine",
                       "with": [], "axis_input": axis, "old": "", "kind": x["kind"]} for x in on)]
    said = layout.note(beside, m.catalogue.mode_names(ch), m.catalogue.has(ch))
    return {"raw": raw, "now": now, "on": on, "more": more, "clash": said["clash"], "note": said["note"], "stop": stop, "kind": mine["kind"],
            "was": "" if axis else kinds(actionmap, action, mode, taps)}
