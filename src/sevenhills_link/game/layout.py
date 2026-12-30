"""What every joystick does in the game, button by button, for Assist › Bindings (bindwin.py, 0.48.0).

layout() answers one question for every stick at once: what is on this button now? Four sources:

- the player's own bindings in actionmaps.xml, with the changes that are saved but not written yet and
  the ones not saved yet already in place (edited in memory by editor.apply, never on disk);
- the game's own defaults for joystick 1, for every action the player has not touched;
- 7Hills Link's own buttons (talk keys, the 7Net AI, the game actions under Assist);
- a button held together with another one ("button3+button1"), listed under the last of them and left
  alone: Link does not make or change those yet.

A line that a patch has left behind (moved.py) is there too, marked: the player knows it as what the button
does, and it does nothing.

change() is the way back, for the drawing and for the lists (bindlist.py): put an action on a button or a
key, take one off, let the game's own count again, give it another press type, or move it to where the game
has it now. editor.py writes, guard.py checks, manager.py keeps and saves. Nothing is written before Save,
and a flight control that would lose its stick still needs its word typed.
"""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET

from . import actionmaps, editor, gamefiles, guard, joysticks, moved, press

OWN = "7Hills Link"
AREA = {
    "seat_general": "Flight", "spaceship_movement": "Flight", "spaceship_docking": "Flight",
    "spaceship_general": "Ship", "vehicle_mfd": "Ship", "lights_controller": "Ship", "spaceship_hud": "Ship",
    "spaceship_weapons": "Weapons", "spaceship_auto_weapons": "Weapons", "spaceship_missiles": "Missiles",
    "spaceship_defensive": "Defense", "spaceship_targeting": "Targeting", "spaceship_targeting_advanced": "Targeting",
    "spaceship_target_hailing": "Targeting", "spaceship_power": "Power", "spaceship_quantum": "Quantum",
    "spaceship_radar": "Scanning", "spaceship_scanning": "Scanning", "spaceship_mining": "Mining",
    "spaceship_salvage": "Salvage", "turret_movement": "Turret", "turret_advanced": "Turret", "spaceship_view": "View",
    "player_input_optical_tracking": "Head and voice", "vehicle_general": "Ground vehicle", "vehicle_driver": "Ground vehicle",
    "player": "On foot", "prone": "On foot", "tractor_beam": "On foot", "mining": "On foot", "incapacitated": "On foot",
    "player_emotes": "On foot", "zero_gravity_eva": "EVA", "zero_gravity_traversal": "EVA",
}
AREAS = ["Flight", "Ship", "Weapons", "Missiles", "Defense", "Targeting", "Power", "Quantum", "Scanning", "Mining", "Salvage",
         "Turret", "View", "Head and voice", "Ground vehicle", "On foot", "EVA", "Other", OWN]
NUMBER = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}
# Short names for the drawing where the game has renamed an action since actionmaps.ACTION_LABELS.
SHORT = {
    "v_strafe_longitudinal": "Throttle", "v_strafe_forward": "Throttle +", "v_strafe_back": "Throttle −",
    "v_strafe_longitudinal_invert": "Throttle, invert", "v_ifcs_throttle_swap_mode": "Cruise mode",
    "v_strafe_trim_reset_long": "Throttle trim, release", "v_strafe_trim_reset_short": "Throttle trim, release",
    "v_afterburner": "Boost", "v_transform_cycle": "Transform", "v_master_mode_cycle": "Master mode",
    "v_operator_mode_cycle_forward": "Next operator mode", "v_operator_mode_cycle_back": "Previous operator mode",
    "v_target_under_reticle": "Lock target under reticle", "v_mfd_interact_cycle_forwards_long": "MFD, next page",
    "v_weapon_launch_missile": "Launch missiles", "v_weapon_bombing_toggle_desired_impact_point": "Bombs, impact point",
    "v_weapon_bombing_toggle_desired_impact_point_hold": "Bombs, impact point", "v_weapon_bombing_hud_range_increase": "Bombs, HUD range +",
    "v_weapon_bombing_hud_range_decrease": "Bombs, HUD range −", "v_weapon_bombing_hud_range_reset": "Bombs, reset HUD range",
    "foip_pushtotalk": "Push to talk", "foip_pushtotalk_proximity": "Push to talk, proximity",
}
_HINT = re.compile(r"\s*\((?:toggle|tap|hold|press|enable|initiate|short press|long press|abs\.?|rel\.?|toggle ?/ ?hold|hold ?/ ?toggle|"
                   r"hold & release)\)\s*$", re.IGNORECASE)


def area(actionmap: str) -> str:
    return AREA.get(actionmap, "Other")


def clean(label: str) -> str:
    """Some of the game's names hold a line break, written as a line break or as \\n."""
    return re.sub(r"\s+", " ", (label or "").replace("\\n", " ")).strip()


def short(action: str, label: str) -> str:
    """The name on the drawing, where there is little room: Link's own short one, else the game's
    without its trailing "(Toggle)" or "(Hold)". How a button is pressed is said beside it."""
    return SHORT.get(action) or actionmaps.ACTION_LABELS.get(action) or _HINT.sub("", clean(label)) or label


def split(key: str) -> tuple[str, list[str]]:
    """"button3+button1" -> ("button1", ["button3"]): the button that does it, and what is held."""
    parts = [k.strip().lower() for k in (key or "").split("+") if k.strip()]
    return (parts[-1], parts[:-1]) if parts else ("", [])


# ------------------------------------------------------------------ the bindings as they will be

def _with(data: bytes, changes: list) -> actionmaps.Profile:
    return actionmaps.parse(editor.apply(data, changes) if changes else data)


def profiles(m, ch: str) -> tuple:
    """(as the file is, with what waits for the game to close, with what is not saved yet, why not)."""
    try:
        data = m._current(ch)
        now = actionmaps.parse(data)
    except FileNotFoundError:       # the game has not saved here yet: saved_at says so
        return None, None, None, None
    except Exception as e:  # noqa: BLE001 - not installed, no file yet, a file half written
        return None, None, None, str(e)[:160]
    waiting, draft = m.pending.waiting(ch), list(m.pending.draft.get(ch) or [])
    try:
        after = _with(data, waiting)
        return now, after, _with(data, waiting + draft), None
    except (editor.EditError, ET.ParseError) as e:
        return now, now, now, "Your changes do not fit the file any more: " + str(e)[:160]


def _diff(m, ch: str, old, new) -> list[dict]:
    """What differs between two of those, one line per action and device type. A line a patch had left behind and that is
    now where the game has the action is one of them, with "moved" set and what was in its old place as before."""
    if old is None or new is None or old is new:
        return []
    ra, rb = guard.rebinds(old), guard.rebinds(new)
    lk, lab, kinds, at = m.lookup(ch), m.label_of(ch), m.kinds(ch) or press.kinds_from(lambda am, act: None), m.places(ch)
    differ = sorted(k for k in set(ra) | set(rb) if ra.get(k) != rb.get(k))
    out, said = [], set()
    for k in differ:
        idle = at.old(k[0], k[1])
        if idle:
            same = at.line(k), ((ra.get(k) or rb.get(k))[0] or "").lower()
            if same in said or idle == moved.MOVED and at.line(k) in differ and at.line(k) in rb:
                continue                # said by the other one like it, or by the line that takes its place
            said.add(same)
        # The old lines that go with this one. The one it was made from has the same button.
        left = [x for x in at.left(ra, k) if x not in rb and guard.effective(ra, None, x)] if k not in ra else []
        was = next((x for x in left if ra[x][0].lower() == (rb[k][0] or "").lower()), left[0] if left else k)
        full = guard.FLIGHT.get((k[0], k[1]), (clean(lab(k[0], k[1])),))[0]
        row = {"map": k[0], "action": k[1], "prefix": k[2], "label": short(k[1], full), "full": full, "area": area(at.home(k[0], k[1])),
               "flight": guard.is_flight(k[0], k[1]) and not idle, "moved": bool(left)}
        for side, rb_, key in (("before", ra, was), ("after", rb, k)):
            # Without a line of the player's own the game's counts, but not where the game has no such action.
            inp = guard.effective(rb_, None if at.old(key[0], key[1]) else lk, key)
            row[side] = inp
            row[side + "_text"] = guard.label_input(inp)
            _i, mode, taps = rb_.get(key) or (None, None, None)
            row[side + "_press"] = press.WORDS.get(kinds(key[0], key[1], mode, taps), "") if inp and not guard.is_axis(inp) else ""
        out.append(row)
    return sorted(out, key=lambda r: r["label"].lower())


# ------------------------------------------------------------------ what is on a button

def _hints(items: list[dict]) -> None:
    """"hold" or "double tap" always stands beside a name; "tap" and "press" only where another action
    on the same button is held, so the pair can be told apart."""
    for x in items:
        k = x["kind"]
        x["hint"] = "moved" if x["old"] == moved.MOVED else "does nothing" if x["old"] else ""
        if x["axis_input"] or x["src"] == "link" or x["with"]:
            continue
        slow = any(y is not x and not y["with"] and y["kind"] in (press.HOLD, press.DOUBLE) and press.together(x["map"], y["map"])
                   for y in items)
        if k in (press.HOLD, press.DOUBLE) or k in (press.TAP, press.PRESS) and slow:
            x["hint"] = press.WORDS[k].lower()


def note(items: list[dict], modes: set[str], known: bool = True) -> dict:
    """What a press on this button really does, in a sentence, and the way out when it does too much.
    known: the game's own list is here; without it Link does not know how an action is pressed."""
    out: dict = {"clash": "", "note": "", "note2": "", "fix": None}
    mine = [x for x in items if x["src"] != "default" and not x["with"] and not x["old"]]
    if any(x["src"] == "default" for x in items):
        out["note2"] = ("Default: what Star Citizen itself puts on joystick 1. It answers too, until you change or remove it.")
    if len(mine) < 2:
        return out
    if not known:
        out["note"] = (f"{str(NUMBER.get(len(mine), len(mine))).capitalize()} actions here. Link does not have the game's own list yet, "
                       "so it cannot tell whether one press does them all.")
        return out
    pairs = [(a, b) for i, a in enumerate(mine) for b in mine[i + 1:]]
    if mine[0]["axis_input"]:
        both = next((p for p in pairs if press.together(p[0]["map"], p[1]["map"])), None)
        if both:
            out.update(clash="press", note=f"Moving it does both: {both[0]['short']} and {both[1]['short']}. "
                                           "If you did not mean that, remove one of them.")
        else:
            out["note"] = _apart(mine, "axis")
        return out
    hit = next(((a, b, got) for a, b in pairs if (got := press.meet((a["map"], a["kind"]), (b["map"], b["kind"])))), None)
    if hit is None:
        close = [p for p in pairs if press.together(p[0]["map"], p[1]["map"])]
        if any(press.DOUBLE in (a["kind"], b["kind"]) for a, b in close):
            out["note"] = "One press does one, two quick presses do the other."
        elif close:
            out["note"] = "A tap does one, holding it does the other. The game keeps them apart."
        else:
            out["note"] = _apart(mine, "button")
        return out
    a, b, got = hit
    out["clash"] = got
    if got == "press":
        out["note"] = f"One press does both: {a['short']} and {b['short']}. If you did not mean that, remove one of them."
        return out
    late, soon = (a, b) if a["kind"] == press.HOLD else (b, a)
    if soon["kind"] == press.HOLD:
        out["note"] = f"Holding it does both: {a['short']} and {b['short']}. If you did not mean that, remove one of them."
        return out
    out["note"] = f"Holding it does both: {soon['short']} as you press, {late['short']} a moment later."
    if soon["src"] == "mine" and soon["kind"] == press.PRESS and "tap" in modes:
        out["fix"] = {"text": f"Set {soon['short']} to Tap", "map": soon["map"], "action": soon["action"], "kind": press.TAP}
    return out


def _apart(items: list[dict], what: str) -> str:
    n = len(items)
    words = press.words_for([x["map"] for x in items])
    head = f"One {what}, {NUMBER.get(n, n)} actions. "
    if len(words) < 2 or "somewhere else" in words:
        return head + "The game uses them in different places."
    return head + "What you are doing decides: " + ", ".join(words[:-1]) + " or " + words[-1] + "."


def _item(m, ch: str, kinds, actionmap: str, action: str, inp: str, mode, taps, src: str, prof, at) -> dict:
    entry = m.catalogue.entry(ch, actionmap, action) or {}
    full = clean(entry.get("label") or actionmaps.action_label(action))
    main, held = split(inp.split("_", 1)[1] if "_" in inp else "")
    js = int(re.match(r"js(\d+)_", inp).group(1))
    on_axis = main in guard.JS_AXES
    dev = prof.device("joystick", js) if prof and on_axis else None
    a = actionmaps._norm(action)
    old = at.old(actionmap, action)
    return {"map": actionmap, "action": action, "short": short(action, full), "full": full, "area": area(at.home(actionmap, action)),
            "kind": kinds(actionmap, action, mode, taps), "own_kind": kinds(actionmap, action, None, None), "src": src,
            "old": old, "says": at.words(actionmap, action),
            "with": held, "axis_input": on_axis, "input": main, "js": js, "key": None,
            "wrong": on_axis and not old and guard.takes_axis(entry) is False,      # an axis on something that takes none: it does nothing
            "inverted": bool(dev and any(actionmaps._norm(t) == a for t in dev.inverted)),
            # What the game makes of the axis (0.53.0): the player's own curve for this action, and the dead zone of the axis.
            "curve": next((c for t, c in dev.shapes.items() if actionmaps._norm(t) == a), None) if dev else None,
            "dead": dev.dead.get(main) if dev else None}


def _defaults(m, ch: str, prof, kinds, at) -> list[dict]:
    """The game's joystick defaults count on joystick 1, for actions without a joystick line of the
    player's own (a removed one is a line too)."""
    changed = {(b.actionmap, b.action) for b in prof.bindings if (b.input or "")[:2].lower() == "js"}
    out = []
    for a in m.catalogue.rows(ch):
        key = ((a.get("defaults") or {}).get("js") or "").strip().lower()
        if not key or not a.get("ui", True) or not for_sticks(a["name"]) or (a["map"], a["name"]) in changed:
            continue
        out.append(_item(m, ch, kinds, a["map"], a["name"], "js1_" + key, None, None, "default", prof, at))
    return out


def axis_of(entry: dict) -> int:
    """2 it is an axis (Pitch), 1 it takes one too (Strafe up), 0 it takes none."""
    return 2 if guard.axis_only(entry) and not entry.get("mode") else 1 if guard.takes_axis(entry) else 0


def for_sticks(action: str) -> bool:
    """The game has a separate action for the mouse and the gamepad here and there (v_pitch_mouse, gp_jump)."""
    return not action.endswith("_mouse") and not action.startswith("gp_")


def _saved_at(m, ch: str) -> float | None:
    inst = m.install(ch)
    try:
        return (inst.folder / gamefiles.ACTIONMAPS).stat().st_mtime if inst else None
    except OSError:
        return None


def live_sticks(m, game: list[dict]) -> tuple[bool, dict, dict]:
    """(are the sticks being read, DirectInput id -> stick, DirectInput id -> the game's number)."""
    if not m.live.want or m.live.error:
        return False, {}, {}
    now = list(m.live.sticks)
    return True, {s["dev"]: s for s in now}, joysticks.match(now, game)


def _gremlin(m, dev) -> dict | None:
    """A virtual joystick has no buttons of its own: whether Joystick Gremlin runs, and the vJoy devices its log
    says it cannot find. None when Gremlin is not on this PC."""
    g = m.gremlin_status()
    return g and {"running": g.get("running"), "vjoy_missing": g.get("vjoy_missing") or [],
                  "this_vjoy": dev if isinstance(dev, str) and dev.startswith("{") else None}


def links(m, ch: str, live: dict, match: dict) -> list[tuple[str, dict]]:
    """Link's own stick buttons as (stick id, item). By the very stick when it is plugged in, else by its
    USB ids."""
    out = []
    for it in m._link_inputs(ch):
        guid = str(it.get("guid") or "")
        dev = guid[3:] if guid.startswith("di:") else None
        if dev in match:
            sid = f"js{match[dev]}"
        elif it.get("js"):
            sid = f"js{it['js']}"
        else:
            dev = dev if dev in live else next((d for d, s in live.items() if d not in match and it.get("vid")
                                                and (s.get("vendor"), s.get("product")) == (it["vid"], it["pid"])), None)
            if dev is None:
                continue
            sid = f"dev:{dev}"
        name = it.get("name") or it["key"]
        out.append((sid, {"map": "", "action": "", "short": name, "full": name, "area": OWN, "kind": press.WHILE,
                          "own_kind": press.WHILE, "src": "link", "with": ["another"] if it.get("combo") else [],
                          "axis_input": False, "input": f"button{int(it['button'])}", "js": it.get("js"), "key": it["key"],
                          "wrong": False, "inverted": False, "curve": None, "dead": None, "old": "", "says": ""}))
    return out


def layout(m, channel: str, names: dict[str, str] | None = None) -> dict:
    """Every stick of a channel with what is on it. names: better names for Link's own buttons, by key."""
    ch = str(channel).upper()
    now, after, prof, why = profiles(m, ch)
    kinds, at = m.kinds(ch) or press.kinds_from(lambda am, act: None), m.places(ch)
    game = joysticks.game_sticks(prof)
    reading, live, match = live_sticks(m, game)
    dev_of = {js: dev for dev, js in match.items()}
    sticks: dict[str, dict] = {}

    def stick(sid: str, js, s: dict, dev, ghost: bool = False) -> None:
        here = live.get(dev) or {}
        vendor, product = s.get("vendor"), s.get("product")
        key = joysticks.stick_key(s)
        sticks[sid] = {"id": sid, "js": js, "key": key, "name": s.get("name") or "Joystick", "nick": m.choices.nicks.get(key, ""),
                       "usb": f"{vendor:04X}:{product:04X}" if vendor is not None and product is not None else "",
                       "virtual": bool(s.get("virtual")) or "vjoy" in (s.get("name") or "").lower(), "ghost": ghost,
                       "plugged": (dev in live) if reading else None, "dev": dev if dev in live else None,
                       "buttons": here.get("buttons"), "axes": here.get("axes"), "hats": here.get("hats"),
                       "numbers": m.choices.numbers.get(key), "lock": m.choices.locks.get(key), "n": 0, "inputs": {}}

    for s in game:
        stick(f"js{s['js']}", s["js"], s, dev_of.get(s["js"]))
    items: list[tuple[str, dict]] = []
    for b, _old in at.shown(prof.bindings if prof else []):
        if b.kind != "joystick" or b.removed or b.instance is None or not split(b.key)[0]:
            continue
        sid = f"js{b.instance}"
        if sid not in sticks:           # a number with no stick behind it: these go nowhere
            stick(sid, b.instance, {"name": "No joystick", "guid": None}, None, ghost=True)
        items.append((sid, _item(m, ch, kinds, b.actionmap, b.action, f"js{b.instance}_{b.key.lower()}", b.activation, b.multitap,
                                 "mine", prof, at)))
    # Plugged in, but not in the game's file: the game has not run with it yet.
    for dev, s in live.items():
        if dev not in match:
            stick(f"dev:{dev}", None, s, dev)
    items += links(m, ch, live, match)
    if "js1" in sticks and not sticks["js1"]["ghost"] and prof:
        items += [("js1", x) for x in _defaults(m, ch, prof, kinds, at)]
    unsaved = {(c.actionmap, c.action) for c in m.pending.draft.get(ch) or [] if c.prefix == "js"}
    modes = m.catalogue.mode_names(ch)
    for sid, x in items:
        if sid not in sticks:
            continue
        if x["key"] and names and x["key"] in names:
            x["short"] = x["full"] = names[x["key"]]
        x["draft"] = x["src"] == "mine" and (x["map"], x["action"]) in unsaved
        sticks[sid]["inputs"].setdefault(x["input"], []).append(x)
        sticks[sid]["n"] += x["src"] != "default"
    rank = {"mine": 0, "link": 1, "default": 2}
    for st in sticks.values():
        if st["virtual"] and not st["ghost"]:
            st["gremlin"] = _gremlin(m, st["dev"])
        for inp, xs in st["inputs"].items():
            xs.sort(key=lambda x: (rank[x["src"]], bool(x["with"]), AREAS.index(x["area"]), x["short"].lower()))
            _hints(xs)
            st["inputs"][inp] = {"items": xs, **note(xs, modes, m.catalogue.has(ch))}
    w = m.last_write(ch)
    return {
        "channel": ch, "channels": [{"channel": c["channel"], "version": (c.get("game") or {}).get("version")} for c in m.channel_cards()],
        "saved_at": _saved_at(m, ch), "game_running": m.game_running(ch), "live_unlocked": m.live_unlocked(), "may_change": m.may_change(), "error": why,
        "write_error": m.pending.edit_error, "reading": reading, "read_error": m.live.error, "via": m.live.via,
        "has_list": m.catalogue.has(ch), "list_id": str((m.catalogue.data.get(ch) or {}).get("build") or ""), "list_error": m.catalogue.error,
        # The list is from another version of the game than the one in the folder: what has moved between them cannot be told.
        "list_other": {"list": at.listed, "game": at.game} if at.other else None,
        "kinds": [k for k in press.WORDS if press.MODES[k] in modes], "words": press.WORDS, "areas": AREAS,
        "sticks": sorted(sticks.values(), key=lambda s: (s["js"] is None, s["ghost"], s["js"] or 0, s["name"])),
        "order": m.choices.order,       # how the member wants them shown: the page puts them so (JOY.arrange)
        "changes": _diff(m, ch, after, prof), "waiting": _diff(m, ch, now, after),
        "last_write": {"id": w["id"], "at": w["at"], "n": w["n"]} if w else None,
    }


def revision(m, channel: str, names: dict[str, str] | None = None) -> str:
    """Changes when layout() would: asked several times a second, so it reads no more than it must."""
    ch = str(channel).upper()
    own = [(it["key"], str(it.get("guid")), it.get("button"), it.get("name")) for it in m._link_inputs(ch)] + [sorted(it.items()) for it in m.link_keys()]
    live = [(str(s.get("dev")), s.get("buttons"), len(s.get("axes") or [])) for s in m.live.sticks] if m.live.want else None
    virtual = _gremlin(m, None) if any("vjoy" in (s.get("name") or "").lower() for s in m.live.sticks) else None
    what = [ch, _saved_at(m, ch), [c.id for c in m.pending.draft.get(ch) or []], [c.id for c in m.pending.waiting(ch)],
            m.game_running(ch), m.live_unlocked(), m.may_change(), m.pending.edit_error, m.live.error, live, virtual, own, sorted((names or {}).items()),
            m.catalogue.info(ch), m.catalogue.error, m.places(ch).game, m.choices.numbers, m.choices.nicks, m.choices.locks, m.choices.order,
            (m.store.latest(ch) or {}).get("id")]
    return hashlib.md5(json.dumps(what, sort_keys=True, default=str).encode()).hexdigest()[:12]


def last_press(m, channel: str, since: float) -> dict | None:
    """The newest button or hat pressed after that moment: {"stick", "input", "at"}. An axis is not
    followed, so the window stays put while you fly."""
    ev = next((e for e in reversed(list(m.live.events)) if e["at"] > since and e["kind"] in ("button", "hat")), None) \
        if m.live.want else None
    if not ev:
        return None
    js = joysticks.match(m.live.sticks, joysticks.game_sticks(m.profile(channel))).get(ev["dev"])
    return {"stick": f"js{js}" if js else f"dev:{ev['dev']}", "input": ev["input"], "at": ev["at"]}


# ------------------------------------------------------------------ changing it

def own_press(m, ch: str, actionmap: str, action: str, prefix: str = "js") -> tuple[str | None, int | None]:
    """The press type the player has given this action on that kind of device, so that a move to another
    button or key does not lose it."""
    prof = profiles(m, ch)[2]
    b = next((b for b in (prof.bindings if prof else []) if (b.input or "")[:2].lower() == prefix and not b.removed
              and (b.actionmap, b.action) == (actionmap, action)), None)
    known = m._modes(ch)            # one the game no longer has goes back to the action's own
    return (b.activation, b.multitap) if b and not (b.activation and known and b.activation not in known) else (None, None)


def _changes_of(m, ch: str, step: dict, at, now: dict) -> list[editor.Change]:
    """A step as the lines that change. now: the player's lines (guard.rebinds) without what is not saved yet. An action a
    patch has moved is written where the game has it now, and its old lines go away with the first change to it."""
    def label(actionmap: str) -> str:
        return short(act, clean(m.label_of(ch)(actionmap, act)))

    def away(k: tuple) -> editor.Change:
        return editor.Change(k[0], k[1], f"{k[2]}1_ ", label=label(k[0]), remove=True)

    am, act, do = str(step.get("map") or ""), str(step.get("action") or ""), step.get("do")
    old, home = at.old(am, act), at.home(am, act)
    if do == "on" and str(step.get("input") or "")[:2].lower() in ("kb", "mo"):
        from . import keycaps               # it needs this module itself
        set_ = profiles(m, ch)[2] or actionmaps.Profile([], [])         # with what is not saved yet
        step = {**step, "input": keycaps.written(step["input"], guard.rebinds(set_), m.catalogue.entry(ch, home, act), home, act)}
    k = (am, act, str(step.get("input") or "js")[:2].lower())
    if old and do in ("off", "game"):       # it does nothing: the line goes, and the other one like it
        return [away(x) for x in now if k in now and at.old(x[0], x[1]) and at.line(x) == at.line(k) and now[x][0].lower() == now[k][0].lower()]
    if old == moved.GONE:
        raise editor.EditError(f"Star Citizen {at.game} does not have that action any more")
    if do != "move":
        c = _change_of(m, ch, {**step, "map": home})
    elif not old or k not in now:
        raise editor.EditError("There is nothing to move there any more")
    else:                                   # with the press type the player had given it, when the game still has that one
        inp, mode, taps = now[k]
        known = m._modes(ch)
        if mode and known and mode not in known:
            mode, taps = None, None
        c = editor.Change(home, act, inp, mode, taps, label=label(home))
    return [c, *(away(x) for x in at.left(now, (home, act, c.prefix)))]


def _change_of(m, ch: str, step: dict) -> editor.Change:
    am, act = str(step.get("map") or ""), str(step.get("action") or "")
    label = short(act, clean(m.label_of(ch)(am, act)))
    if step.get("do") in ("off", "game"):
        # Off a joystick by its number, off a key or a mouse button by what it is on. "game": what the player did
        # goes away instead, and the game's own button counts again.
        where = str(step.get("input") or f"js{int(step.get('js') or 1)}_").lower()
        return editor.Change(am, act, where.split("_", 1)[0] + "_ ", label=label, note="removed" if step["do"] == "off" else "",
                             remove=step["do"] == "game")
    mode, taps, want = None, None, step.get("kind")
    if want:
        kinds = m.kinds(ch)
        if want not in press.MODES or kinds is None:
            raise editor.EditError("The game's list of press types is not here yet")
        # The action's own press type needs no attribute: the game's default counts, also after a patch.
        mode = None if kinds(am, act, None, None) == want else press.MODES[want]
    elif not guard.is_axis(str(step.get("input") or "")):
        mode, taps = own_press(m, ch, am, act, str(step.get("input") or "")[:2].lower())
    return editor.Change(am, act, str(step.get("input") or ""), mode, taps, label=label)


def change(m, channel: str, steps: list[dict], typed: dict | None = None) -> dict:
    """Do these together, as unsaved changes: {"do": "on", "map", "action", "input": "js4_button14" or "kb1_n",
    "kind"?}, {"do": "off", "map", "action", "js": 4 or "input": "kb1_n"}, {"do": "game", ...} with the same as
    off, which lets the game's own count again, or {"do": "move", "map", "action", "input"}, which puts a line that a
    patch has left behind where the game has the action now. Answers {"done": True}, or {"ask": {...}} when a line
    needs the player's yes first; the same call with typed = {ask key: the word, or True} then goes through."""
    ch = str(channel).upper()
    m._must_change()
    at, after = m.places(ch), profiles(m, ch)[1]
    now = guard.rebinds(after) if after else {}
    new = [c for s in steps or [] for c in _changes_of(m, ch, s, at, now)]
    if not new:
        raise editor.EditError("Nothing to change")
    for c in new:
        editor.validate(c, m._modes(ch))
    keys = {(c.actionmap, c.action, c.prefix) for c in new}
    draft = [c for c in m.pending.draft.get(ch) or [] if (c.actionmap, c.action, c.prefix) not in keys]
    every = m.pending.waiting(ch) + draft + new
    try:
        old = m._current(ch)
    except FileNotFoundError:
        raise editor.EditError(f"Star Citizen has not saved any bindings in {ch} yet. Start it once and close it") from None
    rep = m._assess(ch, old, editor.apply(old, every), every)
    if rep.stops:
        raise editor.EditError(rep.stops[0].text)
    given, typed = {a for c in m.pending.waiting(ch) + draft for a in (c.acks or [])}, typed or {}
    acks = []
    for i in rep.confirms:
        if (i.actionmap, i.action, i.prefix) not in keys or i.key in given:
            continue
        said = typed.get(i.key)
        if not (str(said or "").strip().upper() == i.word if i.word else said is True):
            return {"ask": {"key": i.key, "word": i.word, "text": i.text}}
        acks.append(i.key)
    for c in new:
        c.acks = list(acks)
        m.pending.add(ch, c)
    return {"done": True}


def own_binding(m, channel: str, stick: str, button: int) -> dict | None:
    """A stick button written down the way a learned one is (pttinput.Learner), so the voice engine reads
    it: by the stick itself, not by its order. Only for a stick that is plugged in and read through
    DirectInput, as the engine does."""
    if m.live.via != "dinput" or not 1 <= int(button) <= 128:
        return None
    now = list(m.live.sticks) if m.live.want else []
    if stick.startswith("dev:"):
        dev = stick[4:]
    else:
        match = joysticks.match(now, joysticks.game_sticks(m.profile(channel)))
        dev = next((d for d, js in match.items() if f"js{js}" == stick), None)
    for i, s in enumerate(now):
        if s["dev"] == dev:
            out = {"kind": "joy", "id": f"di:{dev}", "button": int(button), "label": f"Joy{i + 1} B{int(button)}", "name": s.get("name") or ""}
            if s.get("vendor"):
                out["vid"], out["pid"] = int(s["vendor"]), int(s["product"])
            return out
    return None
