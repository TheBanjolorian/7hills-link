"""The ship a member is aboard, from 7Net's party view, as a telemetry frame.

"Hear the whole ship" (voice.py): a member who walks around a ship, or sits in a seat that
gives no ship data, hears the ship's callouts from what a seated crewmate's client sends
to 7Net. 7Net decides everything (its docs/wiki/link-access.md): the member's rank must be
allowed, the lead of the party or the event must have left "Crew hear their ship" on, and
only the ship the member is aboard comes back, in the `hear` part of the view that the
Stream Deck feed already fetches (deckfeed.py). In a party, or with no party in a live event
the member is a squad member of. The member's own switch is the third yes.

`ship_frame` turns that ship back into the shape of the game's own frame, so the one rule
engine (callouts.py) reads both. It mirrors `shipToVehicleState` in the plugin.
"""

from __future__ import annotations

import calendar
import time

STALE_S = 10.0     # a ship not heard from for this long says nothing more

# Callouts that are the pilot's own business: flying the ship, not the state it is in.
# Crew who hear the whole ship do not get these.
PILOT_ONLY = frozenset({
    "pull_up", "pull_up_tone", "pull_up_loop", "sink_rate", "terrain", "too_low_gear", "alt_100", "alt_50", "alt_30", "alt_10",
    "gear_down", "gear_up", "scm", "nav", "quantum_ready", "quantum_altitude", "coupled", "decoupled", "proximity",
    "boost_critical", "boost_ready", "over_g", "vtol_on", "vtol_off", "wings_out", "wings_in", "touchdown", "takeoff",
})


def _up(v):
    return v.upper() if isinstance(v, str) else v


def _age(updated_at, now: float) -> float | None:
    """Seconds since an ISO time from 7Net ('2026-12-01T13:00:00.123+00:00' or '...Z')."""
    if not isinstance(updated_at, str) or len(updated_at) < 19:
        return None
    try:
        t = calendar.timegm(time.strptime(updated_at[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None
    return now - t


def hear_of(view: dict | None) -> dict:
    """7Net's answer about hearing a ship (the `hear` part of the party view): which ship, from a
    party or an event, or why not. 7Net has already checked the member's rank and the lead's
    switch; the client never works the ship out for itself."""
    h = (view or {}).get("hear") if isinstance(view, dict) else None
    return h if isinstance(h, dict) else {}


def describe(view: dict | None, now: float | None = None) -> dict:
    """What the window says under "Hear the whole ship".
    state: rank (not for this rank) | lead_off (the lead switched it off) | no_group (no party,
    no live event) | no_ship | waiting (nobody seated shares) | ok."""
    now = time.time() if now is None else now
    h = hear_of(view)
    state = h.get("state") if h.get("state") in ("rank", "lead_off", "no_group", "no_ship", "ok") else "no_group"
    out = {"state": state, "from": h.get("from"), "group": h.get("group")}
    ship = h.get("ship") if isinstance(h.get("ship"), dict) else None
    if state != "ok" or not ship:
        return {**out, "state": "no_ship" if state == "ok" else state}
    out.update({"ship": ship.get("label"),
                "aboard": len(set(ship.get("crew_seated") or []) | set(ship.get("crew_aboard") or []))})
    age = _age(ship.get("updated_at"), now)
    if not isinstance(ship.get("ship"), dict) or ship.get("parked") or age is None or age > STALE_S:
        return {**out, "state": "waiting"}
    names = {p.get("user_id"): p.get("name") for p in h.get("players") or [] if isinstance(p, dict)}
    mine = ship.get("reported_by") == (view or {}).get("me")
    return {**out, "seat_of": None if mine else names.get(ship.get("reported_by")), "mine": mine}


def ship_frame(view: dict | None, now: float | None = None) -> dict | None:
    """The member's ship as a frame for the callout engine, or None (7Net gave no ship, the
    ship's data is the member's own, nobody seated shares, or it is too old)."""
    now = time.time() if now is None else now
    h = hear_of(view)
    ship = h.get("ship") if h.get("state") == "ok" and isinstance(h.get("ship"), dict) else None
    if not ship or ship.get("parked") or ship.get("reported_by") == (view or {}).get("me"):
        return None
    s = ship.get("ship")
    age = _age(ship.get("updated_at"), now)
    if not isinstance(s, dict) or age is None or age > STALE_S:
        return None
    vs = {
        "name": ship.get("vehicle_id"),
        "class_name": s.get("class_name") or str(ship.get("vehicle_id") or ""),
        "annunciators": {k: _up(v) for k, v in (s.get("annunciators") or {}).items()},
        "flight": {
            "state": {"gear": _up(s.get("gear")) or "", "is_landed": bool(s.get("landed"))},
            "instruments": {"hydrogen_fuel": s.get("hydrogen") or 0, "quantum_fuel": s.get("quantum") or 0},
        },
    }
    if isinstance(s.get("health"), (int, float)) and not isinstance(s.get("health"), bool):
        vs["health"] = s["health"]
    if isinstance(s.get("shields"), dict) and isinstance(s["shields"].get("level"), (int, float)):
        vs["shields"] = s["shields"]
    if s.get("master_mode"):
        vs["master_mode"] = {"mode": _up(s.get("master_mode")), "spooled": bool(s.get("spooled"))}
    w = s.get("weapons") if isinstance(s.get("weapons"), dict) else {}
    weapons = {
        "weapons": [{"name": i.get("name") or "", "is_powered": bool(i.get("powered")), "ready_to_fire": bool(i.get("ready"))}
                    for i in w.get("items") or [] if isinstance(i, dict)],
        "countermeasures": [{"type": _up(c.get("type")), "amount": c.get("amount") or 0}
                            for c in w.get("countermeasures") or [] if isinstance(c, dict)],
    }
    return {"vehicle": {"state": vs}, "weapons": weapons,
            "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "crew"}}}


def own_seat_has_ship(frame: dict | None) -> bool:
    """True when the member's own game already gives the ship's data (they sit in a seat that
    does): then their own telemetry is used and the party view is left alone."""
    if not frame:
        return False
    st = (frame.get("actor") or {}).get("state") or {}
    vs = (frame.get("vehicle") or {}).get("state") or {}
    return "SEATED" in str(st.get("locomotion") or "").upper() and bool(vs.get("class_name"))


CREW_VIEW_STALE_S = 15.0   # an answer about the pilot's switch older than this is no answer


def crew_control_off(view: dict | None, view_at: float, now: float | None = None) -> str | None:
    """The pilot of the ship the member is aboard has switched "Let crew control my ship" off
    (their 7Hills Link, Home → Ship control; decided 2026-12-21): the pilot's name, or "The pilot"
    when 7Net gives none. Else None: the switch is on, nobody else sits in the pilot seat, or there
    is no answer (no view, an old one, an older 7Net). No answer holds nothing back, the same as a
    pilot who does not run Link: the engineer role is a trusted role. 7Net puts it in the view's
    `crew_control` (its docs/wiki/link-access.md)."""
    now = time.time() if now is None else now
    if not isinstance(view, dict) or not view_at or now - view_at > CREW_VIEW_STALE_S:
        return None
    cc = view.get("crew_control")
    if not isinstance(cc, dict) or cc.get("allowed") is not False:
        return None
    name = cc.get("pilot")
    return name if isinstance(name, str) and name.strip() else "The pilot"


def seat_needs_engineer(frame: dict | None) -> bool:
    """True when the member sits in a seat the game calls gunner or crew: someone else's ship to
    work, so the Stream Deck's ship actions take an engineer (7Net: docs/wiki/link-access.md).
    The pilot's seat, on foot, and a seat the game gives no role for count as their own."""
    st = ((frame or {}).get("actor") or {}).get("state") or {}
    if "SEATED" not in str(st.get("locomotion") or "").upper():
        return False
    role = str(st.get("crew_role") or "").upper()
    return "GUNNER" in role or role.endswith("CREW")
