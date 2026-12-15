"""The flight check and the limiter check (0.35.0).

The flight check is a page on the Game tab: what each flight control gets from the sticks right
now, through the channel's bindings. Link only reads the sticks; nothing is sent to the game, and
it works with the game closed. The limiter check uses the same numbers while the game runs: a
Speed Limiter or Acceleration Limiter lever below a fifth of its travel while the player sits in
a ship is a caution on the Edge page (after 2026-12-15, when a ship would not speed up and the
panel's Acceleration Limiter lever was the likely reason).

A value is what the game gets from the stick before its curves: -1 .. 1 for a control, 0 .. 100 %
for a limiter, turned round when the game's options invert that axis on that stick.
"""

from __future__ import annotations

from . import actionmaps, guard, joysticks

MOVE = guard.MOVE
# (id, label, actions); a limiter is shown in per cent.
ROWS = [
    ("pitch", "Pitch", ["v_pitch"]),
    ("yaw", "Yaw", ["v_yaw"]),
    ("roll", "Roll", ["v_roll"]),
    ("throttle", "Throttle – Forward / Back", ["v_strafe_longitudinal"]),
    ("throttle_rel", "Throttle – Increase / Decrease", ["v_strafe_forward", "v_strafe_back"]),
    ("strafe_lr", "Strafe left / right", ["v_strafe_lateral"]),
    ("strafe_ud", "Strafe up / down", ["v_strafe_vertical"]),
    ("speed_limiter", "Speed Limiter", ["v_ifcs_speed_limiter_abs"]),
    ("accel_limiter", "Acceleration Limiter", ["v_accel_range_abs"]),
]
LIMITERS = {"speed_limiter": "top speed is held down", "accel_limiter": "the ship accelerates slowly"}
LOW = 20          # per cent: a limiter lever below this is a caution


def inverted(profile: actionmaps.Profile | None, js: int, action: str) -> bool:
    """The game's options turn this action's axis round on this stick."""
    if not profile:
        return False
    dev = profile.device("joystick", js)
    if not dev:
        return False
    a = actionmaps._norm(action)
    return any(actionmaps._norm(t) == a for t in dev.inverted)


def _key_input(rb: dict, lookup, am: str, act: str) -> str | None:
    for prefix in ("kb", "mo"):
        v = guard.effective(rb, lookup, (am, act, prefix))
        if v:
            return v
    return None


def rows(m, channel: str) -> list[dict]:
    """The flight check: one row per flight control. `m` is the GameSettings."""
    channel = channel.upper()
    prof = m.profile(channel)
    lk = m.lookup(channel)
    lab = m.label_of(channel)
    rb = guard.rebinds(prof) if prof else {}
    live = m.live.sticks if m.live.active() else []
    game = joysticks.game_sticks(prof)
    js_dev = {js: dev for dev, js in joysticks.match(live, game).items()}
    virtual = {s["js"]: bool(s.get("virtual")) for s in game}
    reading = m.live.active() and not m.live.error
    watch = {w["action"]: w for w in m.flight_watch(channel)}
    grem = m.gremlin_status() if any(virtual.values()) else None
    out = []
    for rid, label, actions in ROWS:
        if len(actions) == 1:
            label = lab(MOVE, actions[0]) or label
        inputs, values, notes, status = [], [], [], "ok"
        missing_stick = False
        for act in actions:
            inp = guard.effective(rb, lk, (MOVE, act, "js"))
            if not inp:
                continue
            kind, js, key = actionmaps.parse_input(inp)
            inv = js is not None and inverted(prof, js, act)
            inputs.append(guard.label_input(inp) + (" · inverted" if inv else ""))
            dev = js_dev.get(js)
            if reading and dev is None:
                missing_stick = True
                continue
            if not reading or dev is None:
                continue
            if key in guard.JS_AXES:
                v = (m.live.axes.get(dev) or {}).get(key)
                if v is not None:
                    values.append(-v if inv else v)
            else:
                held = key in (m.live.held.get(dev) or [])
                values.append(1.0 if held else 0.0)
            if virtual.get(js) and grem:
                if grem.get("vjoy_missing"):
                    notes.append("Gremlin's log has errors")
                elif grem.get("running") is False:
                    notes.append("Gremlin is not running")
        keys = [k for k in (_key_input(rb, lk, MOVE, a) for a in actions) if k]
        row = {"id": rid, "label": label, "actions": actions, "inputs": inputs,
               "keys": [guard.label_input(k) for k in keys], "limiter": rid in LIMITERS, "value": None,
               "pct": None, "watch": None}
        if values:
            v = values[0] if len(values) == 1 else max(values, key=abs)
            row["value"] = round(v, 2)
            if rid in LIMITERS:
                row["pct"] = int(round((v + 1) / 2 * 100))
        w = next((watch[a] for a in actions if a in watch), None) if not inputs else None
        if w:
            row["watch"] = {"key": w["key"], "was_label": w["was_label"], "backup": w["backup"], "prefix": w["prefix"],
                            "actionmap": w["actionmap"], "action": w["action"], "label": w["label"]}
        if not inputs and (w or not keys):
            status = "none"                    # no stick (it had one: the watch), or nothing at all
        elif not inputs:
            status = "keys"                    # keyboard or mouse only, as some fly
        elif missing_stick:
            status = "unplugged"
        elif notes:
            status = "virtual"
        elif row["pct"] is not None and row["pct"] < LOW:
            status = "low"
        row["status"] = status
        row["notes"] = sorted(set(notes))
        row["why"] = LIMITERS.get(rid) if status == "low" else None
        out.append(row)
    return out


def limiters(m, channel: str) -> list[dict]:
    """The limiter levers that sit low now: [{label, pct, input, why}]."""
    return [{"label": r["label"], "pct": r["pct"], "input": (r["inputs"] or [""])[0], "why": r["why"]}
            for r in rows(m, channel) if r["status"] == "low"]


def has_limiter_lever(m, channel: str) -> bool:
    """A limiter is bound to an axis on a stick: worth reading the sticks while the game runs."""
    prof = m.profile(channel)
    if not prof:
        return False
    rb = guard.rebinds(prof)
    lk = m.lookup(channel)
    for rid, _label, actions in ROWS:
        if rid in LIMITERS:
            inp = guard.effective(rb, lk, (MOVE, actions[0], "js"))
            if inp and actionmaps.parse_input(inp)[2] in guard.JS_AXES:
                return True
    return False

