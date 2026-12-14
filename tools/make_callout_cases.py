"""Writes tests/data/callout_cases.json: made-up flights run through the callout rules
(src/sevenhills_link/callouts.py), with what each frame said and which tone looped.

7Net runs the same rules for the black box replay at /admin/callouts (lib/callout-rules.mjs in
the 7hillsnyweb repo). That copy is checked against this file: copy it to
lib/callout-rules.cases.json there and run `node --test lib/callout-rules.test.mjs`. So a rule
changed here is changed there too, or 7Net's tests fail.

    PYTHONPATH=src python tools/make_callout_cases.py

Each step is [seconds since the step before, "ship" | "foot" | null, arguments, game events]:
the frame is built from the arguments by tests/callout_frames.py (7Net has the same builder).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from callout_frames import foot, ship  # noqa: E402
from sevenhills_link.callouts import Engine  # noqa: E402

OLD = {
    "missile": {"repeat_s": 2}, "missile_tone": {}, "missile_clear": {},
    "pull_up": {"min_sink": 50, "repeat_s": 1.5}, "pull_up_tone": {},
    "too_low_gear": {"altitude_m": 50, "repeat_s": 6},
    "alt_100": {"altitude_m": 100}, "alt_50": {"altitude_m": 50}, "alt_30": {"altitude_m": 30}, "alt_10": {"altitude_m": 10},
    "shields_up": {}, "shields_half": {"below_pct": 50}, "shields_low": {"below_pct": 25}, "shields_down": {},
    "shields_restored": {"above_pct": 90},
    "front_shield_down": {"face_index": 0}, "rear_shield_down": {"face_index": 1},
    "taking_hits": {"quiet_s": 15}, "under_fire_nav": {"repeat_s": 10},
    "hull_hit": {"quiet_s": 30}, "hull_75": {"below_pct": 75}, "hull_50": {"below_pct": 50}, "hull_25": {"below_pct": 25},
    "hull_critical": {"below_pct": 10, "repeat_s": 10},
    "chaff_flares": {"quiet_s": 4}, "bingo_chaff": {"left": 4}, "bingo_flares": {"left": 4}, "countermeasures_out": {},
    "weapon_inop": {"quiet_s": 10}, "power_damaged": {}, "gear_down": {}, "gear_up": {}, "scm": {}, "nav": {},
    "quantum_ready": {}, "coupled": {}, "decoupled": {}, "boost_critical": {"quiet_s": 20},
    "health_50": {"below_pct": 50}, "health_25": {"below_pct": 25}, "downed": {}, "oxygen_low": {"below_pct": 25},
    "unbreathable": {"quiet_s": 60}, "heart_rate_high": {"bpm": 150, "quiet_s": 60}, "radiation": {"above": 0, "quiet_s": 60},
    "hydration_low": {"below_pct": 25}, "nutrition_low": {"below_pct": 25},
}
NEW = {**OLD, "missile_loop": {}, "lock_loop": {}, "pull_up_loop": {},
       "pull_up": {"small_s": 1.5, "medium_s": 2, "heavy_s": 2.5, "min_sink": 50, "repeat_s": 1.5},
       "sink_rate": {"small_s": 3, "medium_s": 4, "heavy_s": 5, "min_sink": 60, "min_angle": 30, "repeat_s": 3},
       "terrain": {"altitude_m": 200, "min_speed": 80, "min_sink": 10, "repeat_s": 3},
       "too_low_gear": {"altitude_m": 50, "max_speed": 60, "repeat_s": 6}, "proximity": {"repeat_s": 8},
       "thrusters_damaged": {}, "weapons_damaged": {}, "quantum_engaged": {}, "quantum_jump": {}, "quantum_complete": {},
       "quantum_disengaged": {}, "systems_online": {}, "systems_offline": {}, "engines_online": {}, "engines_offline": {},
       "shields_online": {}, "shields_offline": {}, "weapons_online": {}, "weapons_offline": {},
       "entering_atmosphere": {}, "leaving_atmosphere": {}, "vtol_on": {}, "vtol_off": {}, "touchdown": {}, "takeoff": {},
       "boost_ready": {}, "chaff_low": {"below_pct": 25}, "flares_low": {"below_pct": 25}, "over_g": {"above_pct": 90, "quiet_s": 10},
       "bingo_fuel": {"below_pct": 20}}
SHIPS = {"anvl_lightning_f8c": "small", "rsi_constellation_andromeda": "heavy", "tmbl_storm": "ground"}

ON = {"powerplants": True, "engines": True, "shield_generators": True, "weapons": True, "life_support": True,
      "sensors": True, "coolers": True}
OFF = {k: False for k in ON}
GUNS = [{"name": "BEHR_LaserCannon_S4_12057", "is_powered": True, "ready_to_fire": True},
        {"name": "BEHR_LaserCannon_S4_12058", "is_powered": True, "ready_to_fire": True}]


def S(n=1, dt=0.2, **kw):
    return [[dt, "ship", kw, []] for _ in range(n)]


def F(n=1, dt=0.2, events=None, **kw):
    return [[dt, "foot", kw, list(events or [])] for _ in range(n)]


def dive(start, vsi, speed, until=0.0, **kw):
    out, alt = [], start
    while alt > until:
        out += S(alt=alt, vsi=vsi, speed=speed, **kw)
        alt += vsi * 0.2
    return out


def pull_out():
    steps, alt, vsi = [], 3000.0, -150.0
    while alt > 620:
        steps += S(alt=alt, vsi=-150.0, speed=200.0)
        alt -= 30
    while vsi < -20:
        alt += vsi * 0.2
        vsi += 12
        steps += S(alt=alt, vsi=vsi, speed=200.0)
    return steps


def derived_dive():
    steps, alt = [], 2000.0
    while alt > 100:
        steps += S(alt=alt)
        alt -= 20
    return steps


def landing():
    steps, alt = [], 150.0
    while alt >= 2:
        steps += S(alt=alt, gear="DEPLOYED")
        alt -= 1.0
    alt = 70.0
    for _ in range(80):
        steps += S(alt=alt)
        alt -= 0.4
    return steps


def quantum():
    return (S(20, qdrv="OFF", gsafe=True, esp=True) + S(6, qdrv="NOMINAL", gsafe=True, esp=True)
            + S(20, qdrv="NOMINAL", gsafe=False, esp=False, thr="MAJOR_ON") + S(10, qdrv="NOMINAL", gsafe=True, esp=True, thr="MAJOR_ON")
            + S(1, qdrv="OFF", gsafe=True, esp=True) + S(40, qdrv="OFF", gsafe=True, esp=True)
            + S(10, qdrv="OFF", gsafe=True, esp=True, thr="MINOR_ON"))


def shields():
    return (S(1, mode="NAVIGATION", shields=0.0) + S(1, mode="NAVIGATION", shields=0.0) + S(1, mode="SCM", shields=0.0)
            + S(1, shields=0.4) + S(1, shields=1.0) + S(1, shields=0.45) + S(1, shields=0.47) + S(1, shields=0.2)
            + S(2, shields=0.0) + S(1, shields=0.5) + S(1, shields=0.95) + S(1, mode="NAVIGATION", shields=0.0)
            + S(1, mode="SCM", faces=[1, 1, 1, 1], shields=1.0) + S(5, faces=[1, 1, 1, 1], shields=1.0)
            + S(1, faces=[1, 0, 1, 1], shields=0.75) + S(1, faces=[0, 0, 1, 1], shields=0.5))


def hull_and_hits():
    return (S(1) + S(1, health=0.9) + S(1, health=0.7) + S(1, health=0.45) + S(60, health=0.05)
            + S(1, mode="NAVIGATION", shields=0) + S(60, mode="NAVIGATION", shields=0, hit="MAJOR_ON")
            + S(1, hit="MINOR_ON") + S(1) + S(1, hit="MINOR_ON"))


def countermeasures():
    steps = S(1, noise=5, decoy=48)
    decoy = 48
    while decoy > 10:
        decoy -= 2
        steps += S(noise=5, decoy=decoy)
    steps += S(1, noise=4, decoy=decoy) + S(1, noise=3, decoy=decoy - 1) + S(30, noise=3, decoy=decoy - 1)
    steps += S(1, noise=0, decoy=0)
    return steps


def weapons():
    bad = [{**GUNS[0], "ready_to_fire": False}, GUNS[1]]
    return (S(1, weapons=GUNS) + S(30, weapons=bad) + S(1, weapons=GUNS) + S(5, weapons=[GUNS[1]])
            + S(1, weapons=GUNS, name="AEGS_Gladius_2") + S(30, weapons=[{**g, "ready_to_fire": False} for g in GUNS])
            + S(5, weapons=GUNS, pwr="MAJOR_ON") + S(8, weapons=GUNS, pwr="MAJOR_ON"))


def systems():
    return (S(10, power=OFF) + S(6, power=ON) + S(6, power={**ON, "engines": False}) + S(6, power=ON)
            + S(6, mode="NAVIGATION", shields=0, power={**ON, "shield_generators": False}))


def status():
    return (S(20, vtol="RETRACTED", alt=50.0, vsi=0.0) + S(1, vtol="DEPLOYING", alt=50.0, vsi=0.0)
            + S(8, vtol="DEPLOYED", landed=True, gear="DEPLOYED", alt=3.0, vsi=0.0)
            + S(8, vtol="DEPLOYED", landed=False, gear="DEPLOYED", alt=8.0, vsi=2.0)
            + S(5, boost_crit=False) + S(1, boost_crit=True) + S(8, boost_crit=False)
            + S(20, alt=30000.0, density=0.0) + S(15, alt=19000.0, density=0.01)
            + S(1, name="Station_1", density=1.0) + S(20, name="Station_1", density=1.0) + S(15, name="Station_1", density=0.0))


def coupled():
    return (S(20, coupled=False) + S(20, coupled=False, quantum_active=True) + S(3, coupled=True) + S(1, coupled=False)
            + S(8, coupled=True) + S(8, coupled=True, landed=True, gear="DEPLOYED") + S(8, coupled=False, landed=True, gear="DEPLOYED"))


def terrain_and_prox():
    steps, alt = [], 180.0
    for _ in range(8):
        steps += S(alt=alt, vsi=-15.0, speed=120.0, prox="MINOR_ON")
        alt -= 3
    steps += S(10, alt=150.0, vsi=0.0, speed=120.0, prox="MINOR_ON")
    steps += S(1, name="Prox_1") + S(10, name="Prox_1", prox="MAJOR_ON") + S(50, name="Prox_1", prox="MAJOR_ON")
    steps += S(1, name="Gee_1") + S(4, name="Gee_1") + S(10, name="Gee_1")
    return steps


def fps():
    return (F(1) + F(1, health=45) + F(1, health=20) + F(1, health=20, oxygen=20) + F(1, health=20, oxygen=20, breathable=False)
            + F(1, health=20, oxygen=20, breathable=False, hr=170) + F(1, health=20, oxygen=20, breathable=False, hr=170, radiation=2.0)
            + F(1, health=20, oxygen=20, breathable=False, hr=170, radiation=2.0, events=["GAME_EVENT_TYPE_ACTOR_DOWNED"])
            + [[0.2, None, {}, []]] + F(1) + F(1, health=20) + F(1, health=20))


CASES = [
    ("missile, old tone", OLD, {}, S(1) + S(1, misl="MAJOR_FLASHING") + S(20, misl="MAJOR_ON") + S(2)),
    ("missile and lock loops", NEW, {}, S(1) + S(3, misl="MINOR_ON") + S(1, misl="MAJOR_ON") + S(20, misl="MAJOR_ON")
     + S(3, misl="MINOR_ON") + S(1)),
    ("pull up, medium, old tone", OLD, {}, derived_dive()),
    ("pull up loop and pull out", NEW, SHIPS, pull_out()),
    ("pull up gear down fast", NEW, SHIPS, dive(2000.0, -150.0, 200.0, until=300, gear="DEPLOYED")),
    ("landing slow gear down", NEW, SHIPS, dive(100.0, -3.0, 20.0, until=5, gear="DEPLOYED")),
    ("pull up small", NEW, SHIPS, dive(3000.0, -150.0, 200.0, cls="ANVL_Lightning_F8C")),
    ("pull up heavy", NEW, SHIPS, dive(3000.0, -150.0, 200.0, cls="RSI_Constellation_Andromeda")),
    ("braking out", NEW, SHIPS, [[0.2, "ship", {"alt": 900.0 + sum(-120.0 + 8 * j for j in range(i)) * 0.2, "vsi": -120.0 + 8 * i, "speed": 180.0}, []]
                                 for i in range(15)]),
    ("radar glitch", NEW, SHIPS, S(10, alt=2179.0, vsi=-55.0, speed=150.0) + S(1, alt=338.0, vsi=-55.0, speed=150.0)
     + S(5, alt=2163.0, vsi=-55.0, speed=150.0)),
    ("gunner", NEW, SHIPS, dive(2000.0, -150.0, 200.0, until=100, role="GUNNER")),
    ("ground vehicle", NEW, SHIPS, dive(2000.0, -150.0, 200.0, until=100, cls="TMBL_Storm")),
    ("idris pilot seat", NEW, SHIPS, dive(2000.0, -150.0, 200.0, until=100, role="UNSPECIFIED")),
    ("sink rate steep", NEW, SHIPS, dive(3000.0, -150.0, 200.0, until=200)),
    ("fast shallow approach", NEW, SHIPS, dive(3000.0, -70.0, 400.0, until=100)),
    ("terrain and proximity", NEW, SHIPS, terrain_and_prox()),
    ("landing heights and too low gear", NEW, SHIPS, landing()),
    ("coupled", NEW, SHIPS, coupled()),
    ("quantum", NEW, SHIPS, quantum()),
    ("systems", NEW, SHIPS, systems()),
    ("status", NEW, SHIPS, status()),
    ("shields", NEW, SHIPS, shields()),
    ("hull and hits", NEW, SHIPS, hull_and_hits()),
    ("countermeasures", NEW, SHIPS, countermeasures()),
    ("weapons", NEW, SHIPS, weapons()),
    ("on foot", NEW, SHIPS, fps()),
]


def frame(kind, kw):
    if kind == "ship":
        return ship(**kw)
    if kind == "foot":
        return foot(**kw)
    return None


def run(cfg, ships, steps):
    e = Engine()
    e.configure(cfg)
    e.set_ships(ships)
    t = 1000.0
    out = []
    for dt, kind, kw, events in steps:
        t = round(t + dt, 6)
        said = [k for k, _ in e.feed(frame(kind, kw), events, t)]
        out.append([said, e.loop, dict(e.detail)])
    return out


def main() -> None:
    cases = []
    for name, cfg, ships, steps in CASES:
        cases.append({"name": name, "cfg": cfg, "ships": ships, "steps": steps, "expect": run(cfg, ships, steps)})
    path = ROOT / "tests" / "data" / "callout_cases.json"
    path.write_text(json.dumps({"v": 1, "cases": cases}, separators=(",", ":")), encoding="utf-8")
    said = sum(len(s[0]) for c in cases for s in c["expect"])
    print(f"{path.relative_to(ROOT)}: {len(cases)} cases, {sum(len(c['steps']) for c in cases)} frames, {said} callouts")


if __name__ == "__main__":
    main()
