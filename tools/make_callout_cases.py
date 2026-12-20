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
# 0.38.0: air in a seat too, the drive's own quantum state, place, crime stat, the tracked
# contract, operator modes and the connection.
V38 = {**NEW, "pressure_lost": {"below_pct": 50}, "suffocating": {"repeat_s": 5}, "oxygen_restored": {}, "helmet_on": {},
       "quantum_aligning": {}, "quantum_calibrated": {}, "quantum_cooldown": {}, "quantum_eta_30": {"seconds_left": 30},
       "quantum_eta_10": {"seconds_left": 10}, "destination_set": {},
       "armistice_enter": {}, "armistice_leave": {}, "space_ungoverned": {}, "space_uee": {}, "space_monitored": {},
       "system_stanton": {}, "system_nyx": {}, "system_pyro": {},
       "crimestat_gained": {}, "crimestat_up": {}, "crimestat_cleared": {}, "incarcerated": {},
       "objective_updated": {}, "objective_complete": {}, "contract_time_5": {"seconds_left": 300}, "contract_time_1": {"seconds_left": 60},
       "mode_missile": {}, "mode_scanning": {}, "mode_mining": {}, "mode_salvage": {}, "mode_refuel": {}, "mode_turret": {},
       "ping_high": {"above": 250, "hold_s": 5, "quiet_s": 120}, "packet_loss": {"above": 5, "hold_s": 5, "quiet_s": 120},
       "server_degraded": {"below": 10, "hold_s": 10, "quiet_s": 120}}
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


V39 = {**V38, "impact_15": {"seconds_left": 15, "min_sink": 50, "min_angle": 30}, "impact_10": {"seconds_left": 10}, "impact_5": {"seconds_left": 5},
       "life_support_off": {"quiet_s": 120}, "weapons_unpowered": {"quiet_s": 20},
       "ship_unlocked": {}, "ship_open": {}, "ship_powered": {}}
V39_SHORT = {**NEW, "dive_low": {"seconds_left": 10, "min_sink": 50, "min_angle": 30}, "dive_pull_up": {"seconds_left": 5}}
VAC = 2.45e-06     # the pressure the game reports in vacuum


def steep(start_alt=3000.0, sink=100.0, speed=120.0, frames=150, mode="NAV"):
    """Straight down at `sink` m/s from `start_alt`, 0.2 s a frame."""
    return [[0.2, "ship", {"mode": mode, "alt": max(1.0, start_alt - sink * 0.2 * i), "vsi": -sink, "speed": speed}, []] for i in range(frames)]


def dive_countdown():
    """30 s to the ground at the start: fifteen, ten, pull up. Then level low and fast (nothing),
    a small dip (nothing), and a dive that starts with 8 s left (ten is skipped: only pull up... the nearest due)."""
    return (S(20, alt=5000.0, vsi=0.0, speed=200.0) + steep(3000.0, 100.0, 120.0, 140)
            + S(15, alt=150.0, vsi=0.0, speed=250.0)                       # level at 150 m: quiet
            + S(3, alt=120.0, vsi=-60.0, speed=250.0) + S(10, alt=100.0, vsi=0.0, speed=250.0)   # a dip: too shallow and too short
            + steep(800.0, 100.0, 110.0, 30, mode="SCM"))                   # in SCM too, 8 s left when it counts


def dive_with_a_blip():
    """The radar height drops to a tenth for 0.4 s in a dive with 25 s left (seen in the game:
    2179 -> 338 -> 2163 m in 0.3 s): no early "Pull up", the countdown comes at its own times."""
    frames = steep(3000.0, 100.0, 120.0, 140)
    for i in (25, 26):
        frames[i][2]["alt"] = frames[i][2]["alt"] / 10
    return S(20, alt=5000.0, vsi=0.0, speed=200.0) + frames


def dive_shallow_and_gunner():
    """A fast shallow descent (20 degrees) says nothing, nor does a gunner's seat."""
    return ([[0.2, "ship", {"alt": 2000.0 - 14 * i, "vsi": -70.0, "speed": 205.0}, []] for i in range(60)]
            + [[0.2, "ship", {"alt": 2000.0 - 20 * i, "vsi": -100.0, "speed": 110.0, "role": "GUNNER"}, []] for i in range(60)])


def power_checks():
    on = {"powerplants": True, "engines": True, "weapons": True, "life_support": True}
    return (S(20, power=on) + S(20, power={**on, "life_support": False}) + S(5, power=on)
            + S(5, mode="NAV", power={**on, "weapons": False}) + S(25, mode="SCM", power={**on, "weapons": False})
            + S(5, mode="SCM", power=on)
            # The game switching the guns itself around the change: off for 2 s after SCM comes on says nothing.
            + S(10, mode="NAV", power=on) + S(10, mode="SCM", power={**on, "weapons": False}) + S(10, mode="SCM", power=on))


def leaving_the_seat():
    on = {"powerplants": True, "engines": True}
    return (S(10, landed=True, power=on, doors=[False, False]) + F(5)              # unlocked and running
            + S(10, landed=True, power={"powerplants": True}, doors=[True, True]) + F(5)   # open
            + S(10, landed=True, power={}, doors=[False, True]) + F(5)             # locked and off: nothing
            + S(10, landed=False, power=on, doors=[False, False]) + F(5)           # not landed (EVA out of a flying ship): nothing
            + S(10, landed=True, power=on, doors=[False, False], role="GUNNER") + F(5)
            + S(10, landed=True, power=on, doors=[False, False]) + F(3, loco="UNSPECIFIED") + F(5))   # died in the seat: nothing


def air_helmet_test():
    """The helmet test of 2026-12-18: the cabin opens while seated, out in EVA with the helmet on,
    helmet off, back in the seat, pressure back, oxygen back 1.3 s later."""
    return (S(25, air=[100, 1.0, True]) + S(12, air=[100, VAC, False]) + F(33, loco="EVA", pressure=VAC, breathable=False)
            + F(9, loco="EVA", oxygen=0, pressure=VAC, breathable=False) + S(11, air=[0, VAC, False])
            + S(7, air=[0, 1.0, True]) + S(10, air=[100, 1.0, True]))


def air_respawn():
    """Empty frames, then values still loading: nothing is said (the move out of Klescher)."""
    return (F(10, pressure=1.0) + F(17, loco="UNSPECIFIED", oxygen=0, pressure=0.0, breathable=False)
            + F(6, pressure=0.0, breathable=False) + F(20, pressure=1.0)
            + F(5, pressure=VAC, breathable=False) + F(5, oxygen=0, pressure=VAC, breathable=False))


def air_without_the_new_ones():
    """A member who has only the old air callouts on hears them as before, now in a seat too."""
    return S(5, air=[100, 1.0, True]) + S(5, air=[100, VAC, False]) + S(5, air=[0, VAC, False]) + S(5, air=[100, 1.0, True])


def quantum_state():
    idle, go = ["IDLE", 0.0, 0.0, ""], "Pyro Gateway"
    return (S(20, mode="NAV", qt=idle) + S(5, mode="NAV", qt=["IDLE", 0.5, 0.0, ""]) + S(5, mode="NAV", qt=["IDLE", 1.0, 0.0, ""])
            + S(3, mode="NAV", qt=["ALIGNING", 1.0, 0.0, go])
            + [[0.2, "ship", {"mode": "NAV", "qt": ["TRAVELING", 1.0, 45.0 - i, go]}, []] for i in range(45)]
            + S(2, mode="NAV", qt=["IDLE", 1.0, 0.0, ""]) + S(10, mode="NAV", qt=["COOLDOWN", 0.0, 0.0, ""]) + S(5, mode="NAV", qt=idle)
            + S(3, mode="NAV", qt=["IDLE", 0.0, 0.0, "Crusader"])
            + [[0.2, "ship", {"mode": "NAV", "qt": ["TRAVELING", 1.0, 9.0 - i, "Crusader"]}, []] for i in range(8)])   # a short jump: no ETA line


def modes():
    return (S(20, opmode="COMBAT") + S(3, opmode="MISSILE") + S(3, opmode="SCANNING") + S(3, opmode="COMBAT")
            + S(3, opmode="QUANTUM_NAVIGATION") + S(3, opmode="MINING") + S(3, opmode="SALVAGE") + S(3, opmode="REFUEL") + S(3, opmode="TURRET"))


def place_and_crime():
    return (F(5, system="Nyx", jur="UEE", armistice=True, crime=0) + F(8, system="Nyx", jur="UEE", armistice=False, crime=0)
            + F(12, system="Nyx", jur="Ungoverned", armistice=False, crime=0) + F(3, system="Nyx", jur="Ungoverned", crime=1)
            + F(3, system="Nyx", jur="Ungoverned", crime=2)
            + F(17, loco="UNSPECIFIED", oxygen=0)                                        # died: empty frames
            + F(20, system="Stanton", jur="Klescher Rehabilitation", armistice=True, crime=2)   # learned again, nothing said
            + F(3, system="Stanton", jur="Klescher Rehabilitation", armistice=True, crime=0)
            + F(15, system="Stanton", jur="Hurston Dynamics", armistice=True, crime=0)
            + F(8, system="Stanton", jur="Hurston Dynamics", armistice=False, crime=0)
            + F(15, system="Pyro", jur="Ungoverned", armistice=False, crime=0))


def contract():
    t0 = 1797600000000
    return ([[0.2, "foot", {"clock": t0 + i * 200}, []] for i in range(3)]
            + [[0.2, "foot", {"clock": t0 + 1000 + i * 200, "contract": ["c1", "Go to the cluster", 0, t0 + 330000]}, []] for i in range(3)]
            + [[0.2, "foot", {"clock": t0 + 2000, "contract": ["c1", "Eliminate the target", 0, t0 + 330000]}, []]]
            + [[0.2, "foot", {"clock": t0 + 3000, "contract": ["c1", "Return", 1, t0 + 330000]}, []]]
            + [[10.0, "foot", {"clock": t0 + 20000 + i * 10000, "contract": ["c1", "Return", 1, t0 + 330000]}, []] for i in range(32)]
            + [[0.2, "foot", {"clock": t0 + 340000, "contract": ["c2", "Another one", 0, None]}, []] for _ in range(2)])


def connection():
    good, bad = [99.0, 0.0, 30.0], [400.0, 8.0, 4.0]
    return F(10, net=good) + F(20, net=[400.0, 0.0, 30.0]) + F(30, net=bad) + F(60, net=bad) + F(10, net=good) + F(3, net=[300.0, 0.0, 30.0])


DMG = {k: {} for k in ("power_damaged", "weapons_damaged", "cooler_damaged", "quantum_damaged", "radar_damaged",
                       "thrusters_damaged", "shield_generator_damaged", "shields_down", "shields_up", "scm", "nav")}
P_OFF = {"powerplants": False, "engines": False, "shield_generators": False, "weapons": False, "coolers": False, "sensors": False}
P_ON = {k: True for k in P_OFF}

CASES = [
    # 0.40.1: a warning light that comes on around a switch, or SHLD with empty shields, is not damage.
    ("flight ready lights are not damage", DMG, {}, S(50, power=P_OFF, shields=0.0, landed=True)
     + S(15, power=P_ON, shields=0.0, landed=True, thr="MAJOR_ON", lights={"shld": "MAJOR_ON", "cool": "MAJOR_ON"})
     + S(50, power=P_ON, shields=0.5, landed=True, thr="MAJOR_ON", lights={"shld": "MAJOR_ON"})
     + S(10, power=P_ON, landed=True) + S(10, power=P_ON, landed=True, lights={"cool": "MAJOR_ON"})),
    ("sitting down with lights on", DMG, {}, S(60, pwr="MAJOR_ON", thr="MINOR_ON", lights={"radr": "MAJOR_ON"})),
    ("radar light at SCM to NAV", DMG, {}, S(50) + S(70, mode="NAV", shields=0.0, lights={"radr": "MAJOR_ON"})
     + S(5, mode="NAV", shields=0.0) + S(10, mode="NAV", shields=0.0, lights={"radr": "MAJOR_ON"})),
    ("shield light with shields shot down", DMG, {}, S(50) + S(3, shields=0.3) + S(25, shields=0.0, lights={"shld": "MAJOR_ON"})
     + S(10, shields=0.6, lights={"shld": "MAJOR_ON"}) + S(10) + S(10, lights={"shld": "MAJOR_ON"})),
    ("damage light in steady flight", DMG, {}, S(35) + S(6, pwr="MAJOR_ON") + S(5) + S(6, lights={"wpn": "MAJOR_ON"})),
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
    ("0.38 air: the helmet test", V38, SHIPS, air_helmet_test()),
    ("0.38 air: respawn says nothing", V38, SHIPS, air_respawn()),
    ("0.38 air: old callouts only", NEW, SHIPS, air_without_the_new_ones()),
    ("0.38 quantum state", V38, SHIPS, quantum_state()),
    ("0.38 operator modes", V38, SHIPS, modes()),
    ("0.38 place and crime", V38, SHIPS, place_and_crime()),
    ("0.38 contract", V38, SHIPS, contract()),
    ("0.38 connection", V38, SHIPS, connection()),
    ("0.39 dive: the countdown", V39, SHIPS, dive_countdown()),
    ("0.39 dive: the short way", V39_SHORT, SHIPS, dive_countdown()),
    ("0.39 dive: shallow, and a gunner", V39, SHIPS, dive_shallow_and_gunner()),
    ("0.39 power checks", V39, SHIPS, power_checks()),
    ("0.39.3 dive: a blip in the radar height", V39, SHIPS, dive_with_a_blip()),
    ("0.39 leaving the seat", V39, SHIPS, leaving_the_seat()),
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
