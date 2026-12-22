"""The voice callouts' rules (callouts.py): made-up telemetry frames in, what is said out."""

from callout_frames import foot, ship
from sevenhills_link.callouts import Engine

ALL = {
    "missile": {"repeat_s": 2}, "missile_tone": {}, "missile_clear": {},
    "pull_up": {"seconds_to_ground": 5, "min_sink": 5, "repeat_s": 1.5}, "pull_up_tone": {},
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
}


class Run:
    def __init__(self, cfg=None):
        self.e = Engine()
        self.e.configure(ALL if cfg is None else cfg)
        self.t = 1000.0

    def __call__(self, frame, events=None, dt=0.2):
        self.t += dt
        return [k for k, _ in self.e.feed(frame, events or [], self.t)]


def test_nothing_on_the_first_frame_or_while_nothing_changes():
    r = Run()
    assert r(ship(gear="DEPLOYED", shields=0.1, health=0.4)) == []
    for _ in range(20):
        assert r(ship(gear="DEPLOYED", shields=0.1, health=0.4)) == []


def test_missile_tone_repeat_and_clear():
    r = Run()
    r(ship())
    assert r(ship(misl="MAJOR_FLASHING")) == ["missile_tone", "missile"]
    said = []
    for _ in range(20):                      # 4 s more with the light on
        said += r(ship(misl="MAJOR_ON"))
    assert said == ["missile", "missile"]    # every 2 s, no tone again
    assert r(ship()) == ["missile_clear"]
    assert r(ship()) == []


def test_only_what_is_configured_is_said():
    r = Run({"missile": {"repeat_s": 2}})
    r(ship())
    assert r(ship(misl="MAJOR_ON")) == ["missile"]
    assert r(ship()) == []                   # missile_clear is not published or not switched on
    r = Run({})
    r(ship())
    assert r(ship(misl="MAJOR_ON", shields=0)) == []


def test_pull_up_when_sinking_fast_with_gear_up():
    r = Run()
    alt, said, first_at = 2000.0, [], None
    while alt > 100:                         # sinking 100 m/s, gear up
        got = r(ship(alt=alt))
        if "pull_up" in got and first_at is None:
            first_at = alt
        said += got
        alt -= 20
    # A medium ship: 2 s plus the height it needs to stop (100^2 / 2 x 25 = 200 m) = 400 m,
    # then held 0.2 s: one frame later. Not up at 2000 m.
    assert 360 <= first_at <= 400
    assert said.count("pull_up_tone") == 1
    assert said.index("pull_up_tone") < said.index("pull_up")
    assert said.count("pull_up") >= 2        # repeated while it lasts
    assert "too_low_gear" not in said


def test_no_pull_up_climbing_or_level_or_with_gear_down_landing():
    r = Run()
    alt = 100.0
    for _ in range(30):                      # climbing
        assert r(ship(alt=alt)) == []
        alt += 20
    r = Run()
    for _ in range(30):                      # level at 30 m, gear up: nothing (not sinking)
        assert r(ship(alt=30.0)) == []


def test_too_low_gear_and_landing_heights():
    r = Run()
    alt, said = 70.0, []
    for _ in range(80):                      # sinking 2 m/s with the gear up
        said += r(ship(alt=alt))
        alt -= 0.4
    assert "too_low_gear" in said and "pull_up" not in said
    r = Run()
    alt, said = 150.0, []
    for _ in range(200):                     # gear down, sinking 5 m/s
        said += r(ship(alt=alt, gear="DEPLOYED"))
        alt -= 1.0
        if alt < 2:
            break
    assert said == ["alt_100", "alt_50", "alt_30", "alt_10"]


def test_shields_only_in_scm():
    r = Run()
    r(ship(mode="NAVIGATION", shields=0.0))
    assert r(ship(mode="NAVIGATION", shields=0.0)) == []          # NAV: shields at 0 is normal
    assert r(ship(mode="SCM", shields=0.0)) == ["scm"]            # charging from 0: quiet
    assert r(ship(mode="SCM", shields=0.4)) == []
    assert r(ship(mode="SCM", shields=1.0)) == ["shields_up"]
    assert r(ship(shields=0.45)) == ["shields_half"]
    assert r(ship(shields=0.47)) == []                            # bouncing around the line: quiet
    assert r(ship(shields=0.2)) == ["shields_low"]
    assert r(ship(shields=0.0)) == ["shields_down"]
    assert r(ship(shields=0.0)) == []
    assert r(ship(shields=0.5)) == []
    assert r(ship(shields=0.95)) == ["shields_restored"]
    # Switching to NAV drops the shields to 0: nothing about shields is said.
    assert r(ship(mode="NAVIGATION", shields=0.0)) == ["nav"]


def test_one_line_for_one_big_drop():
    r = Run()
    r(ship())
    assert r(ship(shields=0.0)) == ["shields_down"]
    assert r(ship(shields=0.0)) == []
    r = Run()
    r(ship())
    assert r(ship(health=0.2)) == ["hull_25", "hull_hit"]
    assert r(ship(health=0.2)) == []


def test_shield_faces_by_the_number_set_on_7net():
    r = Run()
    r(ship(faces=[1, 1, 1, 1]))
    assert r(ship(faces=[1, 0, 1, 1], shields=0.75)) == ["rear_shield_down"]
    assert r(ship(faces=[0, 0, 1, 1], shields=0.5)) == ["front_shield_down"]
    r.e.configure({**ALL, "front_shield_down": {"face_index": 3}})
    r(ship(faces=[1, 1, 1, 1]))
    assert r(ship(faces=[1, 1, 1, 0], shields=0.75)) == ["front_shield_down"]


def test_hits_in_scm_and_in_nav():
    r = Run()
    r(ship())
    assert r(ship(hit="MINOR_ON")) == ["taking_hits"]
    r(ship())
    assert r(ship(hit="MINOR_ON")) == []                          # again within the quiet spell
    r = Run()
    r(ship(mode="NAVIGATION", shields=0))
    assert r(ship(mode="NAVIGATION", shields=0, hit="MAJOR_ON")) == ["under_fire_nav"]
    said = []
    for _ in range(60):                                           # 12 s under fire
        said += r(ship(mode="NAVIGATION", shields=0, hit="MAJOR_ON"))
    assert said == ["under_fire_nav"]


def test_hull_lines_and_critical():
    r = Run()
    r(ship())
    assert r(ship(health=0.9)) == ["hull_hit"]
    assert r(ship(health=0.7)) == ["hull_75"]
    assert r(ship(health=0.45)) == ["hull_50"]
    assert r(ship(health=0.05)) == ["hull_critical"]
    said = []
    for _ in range(60):
        said += r(ship(health=0.05))
    assert said == ["hull_critical"]                              # once more in 12 s
    # 4.x: health is always 0 (no such field): nothing.
    r = Run()
    for _ in range(5):
        assert r(ship(mode=None, health=0)) == []


def test_countermeasures():
    r = Run()
    r(ship(noise=10, decoy=6))
    assert r(ship(noise=9, decoy=6)) == ["chaff_flares"]
    assert r(ship(noise=8, decoy=6)) == []                        # quiet spell
    assert r(ship(noise=8, decoy=4)) == ["bingo_flares"]
    assert r(ship(noise=4, decoy=4)) == ["bingo_chaff"]
    assert r(ship(noise=0, decoy=0)) == ["countermeasures_out"]


def test_modes_gear_and_coupled():
    r = Run()
    r(ship(gear="DEPLOYED", landed=True))
    assert r(ship(gear="RETRACTING")) == []
    assert r(ship(gear="RETRACTED")) == ["gear_up"]
    assert r(ship(gear="DEPLOYED")) == ["gear_down"]
    said = []
    for _ in range(6):                       # the setting must hold 1 s
        said += r(ship(gear="DEPLOYED", coupled=False))
    assert said == ["decoupled"]
    assert r(ship(gear="DEPLOYED", mode="NAVIGATION", shields=0, coupled=False)) == ["nav"]
    assert r(ship(gear="DEPLOYED", mode="NAVIGATION", shields=0, coupled=False, spooled=True)) == ["quantum_ready"]


def test_weapon_out_of_action_and_damage_light():
    r = Run()
    good = {"name": "gun2", "is_powered": True, "ready_to_fire": True}
    r(ship(weapons=[{"name": "gun1", "is_powered": True, "ready_to_fire": True}, good]))
    bad = [{"name": "gun1", "is_powered": True, "ready_to_fire": False}, good]
    said = []
    for _ in range(30):                                           # 6 s not ready
        said += r(ship(weapons=bad))
    assert said == ["weapon_inop"]
    r = Run()
    r(ship(weapons=[{"name": "a", "is_powered": True, "ready_to_fire": True}, {"name": "b", "is_powered": True, "ready_to_fire": True}]))
    assert r(ship(weapons=[{"name": "a", "is_powered": True, "ready_to_fire": True}])) == ["weapon_inop"]
    r = Run()
    for _ in range(35):                                           # 7 s in the seat: nothing was just switched
        r(ship())
    assert r(ship(pwr="MINOR_ON")) == []
    said = []
    for _ in range(6):                                            # the light must stay on 1 s
        said += r(ship(pwr="MAJOR_ON"))
    assert said == ["power_damaged"]


def test_a_new_ship_or_seat_starts_fresh():
    r = Run()
    r(ship(gear="DEPLOYED"))
    assert r(ship(gear="RETRACTED", name="AEGS_Gladius_2")) == []  # another ship: its gear is not a change
    assert r(foot()) == []
    assert r(ship(gear="DEPLOYED")) == []


def test_on_foot():
    r = Run()
    r(foot())
    assert r(foot(health=45)) == ["health_50"]
    assert r(foot(health=20)) == ["health_25"]
    assert r(foot(health=20, oxygen=20)) == ["oxygen_low"]
    assert r(foot(health=20, oxygen=20, breathable=False)) == ["unbreathable"]
    assert r(foot(health=20, oxygen=20, breathable=False, hr=170)) == ["heart_rate_high"]
    assert r(foot(health=20, oxygen=20, breathable=False, hr=170, radiation=2.0)) == ["radiation"]
    assert r(foot(health=20, oxygen=20, breathable=False, hr=170, radiation=2.0), ["GAME_EVENT_TYPE_ACTOR_DOWNED"]) == ["downed"]
    # Health straight from full to 20: one line, the worse one.
    r = Run()
    r(foot())
    assert r(foot(health=20)) == ["health_25"]
    assert r(foot(health=20)) == []


def test_no_frame_and_no_config():
    r = Run()
    assert r(None) == []
    assert r({}) == []


# --------------------------------------------------------------- 0.32.0: SC Betty's lessons

NEW = {**ALL, "missile_loop": {}, "lock_loop": {}, "pull_up_loop": {},
       "pull_up": {"small_s": 1.5, "medium_s": 2, "heavy_s": 2.5, "min_sink": 50, "repeat_s": 1.5},
       "sink_rate": {"small_s": 3, "medium_s": 4, "heavy_s": 5, "min_sink": 60, "min_angle": 30, "repeat_s": 3},
       "terrain": {"altitude_m": 200, "min_speed": 80, "min_sink": 10, "repeat_s": 3},
       "too_low_gear": {"altitude_m": 50, "max_speed": 60, "repeat_s": 6}, "proximity": {"repeat_s": 8},
       "thrusters_damaged": {}, "quantum_engaged": {}, "quantum_jump": {}, "quantum_complete": {}, "quantum_disengaged": {},
       "systems_online": {}, "systems_offline": {}, "engines_online": {}, "engines_offline": {}, "shields_offline": {},
       "entering_atmosphere": {}, "leaving_atmosphere": {}, "vtol_on": {}, "vtol_off": {}, "touchdown": {}, "takeoff": {},
       "boost_ready": {}, "chaff_low": {"below_pct": 25}, "flares_low": {"below_pct": 25}}


class Loop(Run):
    """Also keeps the tone that loops after each frame."""

    def __init__(self, cfg=None, ships=None):
        super().__init__(NEW if cfg is None else cfg)
        self.e.set_ships(ships or {})
        self.loops = []

    def __call__(self, frame, events=None, dt=0.2):
        got = super().__call__(frame, events, dt)
        self.loops.append(self.e.loop)
        return got


def dive(r, start, vsi, speed, until=0.0, **kw):
    """Sink at `vsi` m/s (negative) from `start` metres; returns (what was said, height when each was first said)."""
    alt, said, at = start, [], {}
    while alt > until:
        for k in r(ship(alt=alt, vsi=vsi, speed=speed, **kw)):
            said.append(k)
            at.setdefault(k, alt)
        alt += vsi * 0.2
    return said, at


def test_missile_loops_its_tone_and_says_missile_once():
    r = Loop()
    r(ship())
    assert r(ship(misl="MAJOR_FLASHING")) == ["missile"]
    assert r.e.loop == "missile_loop"
    said = []
    for _ in range(20):                      # 4 s more: the tone carries it, no more "missile"
        said += r(ship(misl="MAJOR_ON"))
    assert said == [] and r.e.loop == "missile_loop"
    assert r(ship()) == ["missile_clear"]
    assert r.e.loop is None                  # the frame it is over, the tone stops


def test_a_lock_loops_its_own_tone_and_a_missile_takes_over():
    r = Loop()
    r(ship())
    assert r(ship(misl="MINOR_ON")) == [] and r.e.loop is None          # a flicker is not a lock
    r(ship(misl="MINOR_ON"))
    r(ship(misl="MINOR_ON"))
    assert r.e.loop == "lock_loop"
    assert r(ship(misl="MAJOR_ON")) == ["missile"] and r.e.loop == "missile_loop"
    r(ship(misl="MINOR_ON"))
    assert r.e.loop != "missile_loop"


def test_the_old_tone_once_when_the_loop_is_not_published():
    r = Loop(ALL)
    r(ship())
    assert r(ship(misl="MAJOR_ON")) == ["missile_tone", "missile"]
    assert r.e.loop is None


def test_pull_up_tone_loops_until_the_danger_is_over():
    r = Loop()
    r(ship(alt=3000.0, vsi=-150.0, speed=200.0))
    alt = 3000.0
    while alt > 620:                         # 150 m/s down: a medium ship is warned at 750 m
        r(ship(alt=alt, vsi=-150.0, speed=200.0))
        alt -= 30
    assert r.e.loop == "pull_up_loop"
    # The pilot pulls out: the descent drops by 60 m/s each second.
    vsi = -150.0
    while vsi < -20:
        alt += vsi * 0.2
        vsi += 12
        r(ship(alt=alt, vsi=vsi, speed=200.0))
    assert r.e.loop is None and alt > 100    # quiet while still well above the ground


def test_pull_up_with_the_gear_down_in_a_fast_dive():
    r = Loop()
    said, _ = dive(r, 2000.0, -150.0, 200.0, until=300, gear="DEPLOYED")
    assert "pull_up" in said                 # gear down is no landing at 150 m/s
    r = Loop()
    said, _ = dive(r, 100.0, -3.0, 20.0, until=5, gear="DEPLOYED")
    assert "pull_up" not in said and "terrain" not in said and "sink_rate" not in said


def test_heavy_ships_are_warned_higher_than_small_ones():
    small = Loop(ships={"anvl_lightning_f8c": "small"})
    heavy = Loop(ships={"rsi_constellation_andromeda": "heavy"})
    _, a = dive(small, 3000.0, -150.0, 200.0, cls="ANVL_Lightning_F8C")
    _, b = dive(heavy, 3000.0, -150.0, 200.0, cls="RSI_Constellation_Andromeda")
    assert b["pull_up"] > a["pull_up"] + 150


def test_braking_out_of_a_dive_stays_quiet():
    r = Loop()
    alt, vsi, said = 900.0, -120.0, []
    while vsi < 0:                           # already braking 40 m/s each second from 900 m
        said += r(ship(alt=alt, vsi=vsi, speed=180.0))
        alt += vsi * 0.2
        vsi += 8
    assert "pull_up" not in said


def test_a_radar_glitch_says_nothing():
    r = Loop()
    for _ in range(10):
        r(ship(alt=2179.0, vsi=-55.0, speed=150.0))
    said = []
    for _ in range(1):                       # 0.2 s at 338 m, then back
        said += r(ship(alt=338.0, vsi=-55.0, speed=150.0))
    for _ in range(5):
        said += r(ship(alt=2163.0, vsi=-55.0, speed=150.0))
    assert said == []


def test_ground_rules_are_off_for_gunners_and_ground_vehicles():
    for kw in ({"role": "GUNNER"}, {"vtype": "GROUND"}):
        r = Loop()
        said, _ = dive(r, 2000.0, -150.0, 200.0, until=100, **kw)
        assert "pull_up" not in said
    r = Loop(ships={"tmbl_storm": "ground"})
    said, _ = dive(r, 2000.0, -150.0, 200.0, until=100, cls="TMBL_Storm")
    assert "pull_up" not in said
    r = Loop()                               # the Idris-P's pilot seat says UNSPECIFIED: still the pilot
    said, _ = dive(r, 2000.0, -150.0, 200.0, until=100, role="UNSPECIFIED")
    assert "pull_up" in said


def test_sink_rate_in_a_steep_fast_dive_before_pull_up():
    r = Loop()
    said, at = dive(r, 3000.0, -150.0, 200.0, until=200)       # about 49 degrees down
    assert "sink_rate" in said and at["sink_rate"] > at["pull_up"]
    r = Loop()
    said, _ = dive(r, 3000.0, -70.0, 400.0, until=100)         # 10 degrees: a fast approach
    assert "sink_rate" not in said


def test_terrain_with_the_prox_light_low_and_fast():
    r = Loop()
    said = []
    alt = 180.0
    for _ in range(5):
        said += r(ship(alt=alt, vsi=-15.0, speed=120.0, prox="MINOR_ON"))
        alt -= 3
    assert "terrain" in said
    r = Loop()
    said = []
    for _ in range(5):                       # level: not terrain
        said += r(ship(alt=150.0, vsi=0.0, speed=120.0, prox="MINOR_ON"))
    assert "terrain" not in said


def test_coupled_is_the_setting_not_what_quantum_travel_does():
    r = Loop()
    for _ in range(20):
        r(ship(coupled=False))
    said = []
    for _ in range(20):                      # quantum travel flips `active` only
        said += r(ship(coupled=False, quantum_active=True))
    assert said == []
    said = []
    for _ in range(3):                       # a flick of the setting says nothing
        said += r(ship(coupled=True))
    said += r(ship(coupled=False))
    assert said == []


def test_thrusters_damaged_not_in_or_right_after_quantum():
    r = Loop()
    for _ in range(20):
        r(ship(qdrv="OFF"))
    said = []
    for _ in range(25):                      # a jump: THR MAJOR while QDRV is lit
        said += r(ship(qdrv="NOMINAL", thr="MAJOR_ON", gsafe=False, esp=False))
    for _ in range(10):                      # dropped out, THR still MAJOR for 2 s
        said += r(ship(qdrv="OFF", thr="MAJOR_ON", gsafe=True, esp=True))
    assert "thrusters_damaged" not in said
    for _ in range(40):
        r(ship(qdrv="OFF", gsafe=True, esp=True))
    said = []
    for _ in range(10):                      # hits: THR MINOR for 2 s
        said += r(ship(qdrv="OFF", thr="MINOR_ON", gsafe=True, esp=True))
    assert said == ["thrusters_damaged"]


def test_quantum_like_the_ship_voice():
    r = Loop()
    said = []
    for _ in range(20):
        said += r(ship(qdrv="OFF", gsafe=True, esp=True))
    said += r(ship(qdrv="NOMINAL", gsafe=True, esp=True))
    for _ in range(5):
        said += r(ship(qdrv="NOMINAL", gsafe=True, esp=True))
    for _ in range(20):                      # the jump: the game forces G-safe and ESP off
        said += r(ship(qdrv="NOMINAL", gsafe=False, esp=False))
    for _ in range(5):
        said += r(ship(qdrv="NOMINAL", gsafe=True, esp=True))
    said += r(ship(qdrv="OFF", gsafe=True, esp=True))
    assert said == ["quantum_engaged", "quantum_jump", "quantum_complete", "quantum_disengaged"]


def test_nothing_about_quantum_in_the_first_seconds_in_a_seat():
    r = Loop()
    said = r(ship(qdrv="OFF"))
    said += r(ship(qdrv="NOMINAL"))
    assert said == []


def test_power_switches_together_or_one_at_a_time():
    on = {"powerplants": True, "engines": True, "shield_generators": True, "weapons": True, "life_support": True,
          "sensors": True, "coolers": True}
    off = {k: False for k in on}
    r = Loop()
    said = []
    for _ in range(10):
        said += r(ship(power=off))
    for _ in range(6):
        said += r(ship(power=on))
    assert said == ["systems_online"]
    said = []
    for _ in range(6):
        said += r(ship(power={**on, "engines": False}))
    assert said == ["engines_offline"]


def test_shields_switched_by_nav_mode_are_not_said():
    on = {"powerplants": True, "engines": True, "shield_generators": True, "weapons": True, "life_support": True,
          "sensors": True, "coolers": True}
    r = Loop()
    for _ in range(10):
        r(ship(power=on))
    said = []
    for _ in range(6):
        said += r(ship(mode="NAVIGATION", shields=0, power={**on, "shield_generators": False}))
    assert said == ["nav"]


def test_atmosphere_near_a_planet_only():
    r = Loop()
    for _ in range(20):
        r(ship(alt=30000.0, density=0.0))
    said = []
    for _ in range(15):                      # air for 3 s near a planet
        said += r(ship(alt=19000.0, density=0.01))
    assert said == ["entering_atmosphere"]
    r = Loop()
    for _ in range(20):                      # a station hangar: air, no planet
        r(ship(density=1.0))
    said = []
    for _ in range(15):
        said += r(ship(density=0.0))
    assert said == []


def test_vtol_touchdown_takeoff_and_boost_ready():
    r = Loop()
    for _ in range(20):
        r(ship(vtol="RETRACTED", landed=False, alt=50.0, vsi=0.0))
    assert r(ship(vtol="DEPLOYING", landed=False, alt=50.0, vsi=0.0)) == ["vtol_on"]
    said = []
    for _ in range(8):
        said += r(ship(vtol="DEPLOYED", landed=True, gear="DEPLOYED", alt=3.0, vsi=0.0))
    assert said == ["gear_down", "touchdown"]
    r = Loop()
    for _ in range(20):
        r(ship(boost_crit=False))
    said = r(ship(boost_crit=True))
    for _ in range(8):
        said += r(ship(boost_crit=False))
    assert "boost_ready" in said


def test_countermeasures_low_by_share_of_what_the_ship_had():
    r = Loop()
    r(ship(noise=5, decoy=48))
    said = []
    decoy = 48
    while decoy > 10:
        decoy -= 2
        said += r(ship(noise=5, decoy=decoy))
    assert said.count("flares_low") == 1     # under 12 (25 % of 48)
    said = r(ship(noise=4, decoy=decoy))
    assert said == ["bingo_chaff"]           # 5 noise: bingo (4 left) comes first, no "low"


def test_weapon_inop_names_the_gun_and_needs_another_working_gun():
    r = Loop()
    guns = [{"name": "BEHR_LaserCannon_S4_12057", "is_powered": True, "ready_to_fire": True},
            {"name": "BEHR_LaserCannon_S4_12058", "is_powered": True, "ready_to_fire": True}]
    r(ship(weapons=guns))
    said = []
    for _ in range(30):
        said += r(ship(weapons=[{**guns[0], "ready_to_fire": False}, guns[1]]))
        if said and "weapon_inop" in r.e.detail:
            assert r.e.detail["weapon_inop"] == "BEHR_LaserCannon_S4"
    assert said == ["weapon_inop"]
    r = Loop()
    r(ship(weapons=guns))
    said = []
    for _ in range(30):                      # every gun not ready at once: a power cut, not a loss
        said += r(ship(weapons=[{**g, "ready_to_fire": False} for g in guns]))
    assert said == []


# --------------------------------------------------------------- 0.40.1: lights around a switch are not damage

DMG = {k: {} for k in ("power_damaged", "weapons_damaged", "cooler_damaged", "quantum_damaged", "radar_damaged",
                       "thrusters_damaged", "shield_generator_damaged", "shields_down", "shields_up")}
OFF = {"powerplants": False, "engines": False, "shield_generators": False, "weapons": False, "coolers": False, "sensors": False}
ON = {k: True for k in OFF}


def _fly(r, n, **kw):
    said = []
    for _ in range(n):
        said += r(ship(**kw))
    return said


def test_flight_ready_lights_are_not_damage():
    """Flight ready in the hangar: the lights go to MAJOR while the systems start (reported from PTU)."""
    r = Run(DMG)
    _fly(r, 50, power=OFF, shields=0.0, landed=True)
    said = _fly(r, 15, power=ON, shields=0.0, landed=True, thr="MAJOR_ON", lights={"shld": "MAJOR_ON", "cool": "MAJOR_ON"})
    said += _fly(r, 50, power=ON, shields=0.5, landed=True, thr="MAJOR_ON", lights={"shld": "MAJOR_ON"})   # still lit long after
    said += _fly(r, 10, power=ON, landed=True)
    assert not [k for k in said if k.endswith("_damaged")]
    assert _fly(r, 10, power=ON, landed=True, lights={"cool": "MAJOR_ON"}) == ["cooler_damaged"]            # later it is damage


def test_sitting_down_in_a_ship_with_lights_on_is_not_damage():
    r = Run(DMG)
    assert _fly(r, 60, pwr="MAJOR_ON", thr="MINOR_ON", lights={"radr": "MAJOR_ON"}) == []


def test_radar_light_at_scm_to_nav_is_not_damage():
    r = Run(DMG)
    _fly(r, 50)
    said = _fly(r, 10, mode="NAV", shields=0.0, lights={"radr": "MAJOR_ON"})
    said += _fly(r, 60, mode="NAV", shields=0.0, lights={"radr": "MAJOR_ON"})      # the light stays on in NAV
    assert said == []
    _fly(r, 5, mode="NAV", shields=0.0)
    assert _fly(r, 10, mode="NAV", shields=0.0, lights={"radr": "MAJOR_ON"}) == ["radar_damaged"]


def test_shield_light_with_the_shields_shot_down_is_not_the_generator():
    r = Run(DMG)
    _fly(r, 50)
    said = _fly(r, 3, shields=0.3) + _fly(r, 25, shields=0.0, lights={"shld": "MAJOR_ON"})
    said += _fly(r, 10, shields=0.6, lights={"shld": "MAJOR_ON"})                  # charging again, light not out yet
    said += _fly(r, 10)
    assert said == ["shields_down"]
    assert _fly(r, 10, lights={"shld": "MAJOR_ON"}) == ["shield_generator_damaged"]  # lit with full shields: a fault
    r = Run(DMG)
    _fly(r, 50, faces=[1.0, 1.0, 1.0, 1.0])
    assert _fly(r, 20, shields=0.75, faces=[0.0, 1.0, 1.0, 1.0], lights={"shld": "MAJOR_ON"}) == []   # one face down


def test_the_list_shows_the_words_without_the_pauses_in_them():
    """0.46.0: 7Net writes pauses into the text, "Missile [60] missile"; people read it without them."""
    from sevenhills_link.voice import words
    assert words("Missile [60] missile") == "Missile missile"
    assert words("Pull up. [60] Pull up") == "Pull up. Pull up"
    assert words(None) == "" and words("Sink rate") == "Sink rate"
