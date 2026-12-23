"""What goes to 7Net from the game's telemetry: the fields named here, and nothing else (0.49.0).

The game decides what its telemetry holds, and a patch can add to it: Link reads the definitions from
the game itself (protoset.py). Until 0.48.0 Link took out what should stay and sent the rest. Now it
picks out what should go, so whatever a patch adds stays on this PC until somebody has written it here
and on the page members read about their data (docs/your-data.md; tests/test_data_page.py holds the
two together).

SENT is what 7Net reads (normalizeFrame in lib/telemetry-normalize.ts there). Never in it: the aUEC
balance and the player's name. What goes with your place, the game's log, a replay and the rest goes
by other calls, each with a row of its own on that page.
"""

from __future__ import annotations

YES = True                               # one value: a number, a word, yes or no
OF = {"current": YES, "max": YES}        # how much of how much
NAMED = {"id": YES, "display_name": YES}

# "ifcs_*" is every name that starts so, "*" every name, and [ ] each one in a list.
SENT = {
    "actor": {
        "state": {"locomotion": YES, "seat_name": YES, "crew_role": YES, "operator_mode": YES},
        "vitals": {"health": OF, "oxygen": OF, "hunger": OF, "thirst": OF, "body_temperature": OF,
                   "heart_rate": YES, "pressure": YES, "gravity": YES, "intoxication_level": YES},
        "environment": {"external_temperature": YES, "breathable_atmosphere": YES, "ambient_radiation_rate": YES},
    },
    "vehicle": {"state": {
        "name": YES, "class_name": YES, "manufacturer": YES, "type": YES, "health": YES, "lights_enabled": YES,
        "doors": {"open_state": YES, "lock_state": YES},
        "shields": {"level": YES, "faces": [YES]},
        "power": {"powerplants": YES, "engines": YES, "weapons": YES, "coolers": YES, "life_support": YES, "sensors": YES,
                  "gravity_generators": YES, "shield_generators": YES, "shield_emitters": YES},
        "annunciators": {"*": YES},      # the warning lights in the cockpit
        "master_mode": {"mode": YES, "spooled": YES},
        "quantum_travel": {"state": YES, "spool_ratio": YES, "calibration_ratio": YES, "eta_seconds": YES,
                           "remaining_distance_m": YES, "destination": NAMED},
        "flight": {
            "state": {"gear": YES, "vtol": YES, "is_landed": YES},
            "settings": {"ifcs_*": {"enabled": YES, "active": YES}},
            "instruments": {"speed": YES, "altitude": YES, "radar_altitude": YES, "heading": YES,
                            "vertical_speed_indicator": YES, "g_meter": OF, "hydrogen_fuel": YES, "quantum_fuel": YES,
                            "boost": {"reserves": YES, "engaged": YES, "output": YES, "critical": YES}},
        },
    }},
    "weapons": {
        "preset_index": YES, "preset_name": YES, "settings": {"gimbals_locked": YES},
        "weapons": [{"name": YES, "is_powered": YES, "ready_to_fire": YES, "contained_in_preset": YES}],
        "countermeasures": [{"type": YES, "amount": YES}],
    },
    "game": {"debug": {"fps": YES, "frame_rate": YES, "ping": YES, "ping_ms": YES, "network_ping_ms": YES, "shard_id": YES,
                       "shard_name": YES, "network": {"ping_ms": YES, "packet_loss_percent": YES}, "server": {"fps": YES}}},
}

# Only while the member shares Full (decided 2026-12-18), beside actor.state above.
ON_FULL = {
    "crime_stat": YES,
    "tracked_contract": {"revision": YES, "details": {
        "contract_id": YES, "title": YES, "current_objective": {"text": YES}, "objectives_completed": YES,
        "objectives_total": YES, "ends_at_unix_ms": YES}},
}
# And only while Share exact position is on as well.
WITH_POSITION = {"location": {"hierarchy": [NAMED], "jurisdiction": NAMED, "armistice_zone": YES}}

_NO = object()


def _picked(value, fields):
    """The parts of `value` that `fields` names. A value the game has made into something with parts
    of its own is not the one that was named, so it stays here."""
    if isinstance(value, dict):
        if not isinstance(fields, dict):
            return _NO
        out = {}
        for name, part in value.items():
            named = fields.get(name) or next((f for n, f in fields.items() if n.endswith("*") and name.startswith(n[:-1])), None)
            kept = _NO if named is None else _picked(part, named)
            if kept is not _NO:
                out[name] = kept
        return out
    if isinstance(value, list):
        return [p for p in (_picked(v, fields[0]) for v in value) if p is not _NO] if isinstance(fields, list) else _NO
    return value


def for_upload(frame: dict | None, mode: str = "online", place: bool = False) -> dict | None:
    """The game's frame as it is sent. `mode`: how much the member shares. `place`: Share exact position."""
    if not isinstance(frame, dict):
        return frame
    state = dict(SENT["actor"]["state"])
    if mode == "full":
        state |= ON_FULL | (WITH_POSITION if place else {})
    return _picked(frame, SENT | {"actor": SENT["actor"] | {"state": state}})
