"""The voice callouts' rules (callouts.py): made-up telemetry frames in, what is said out."""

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


def ship(mode="SCM", misl=None, hit=None, shields=1.0, faces=None, health=1.0, gear="RETRACTED", alt=None, landed=False,
         noise=10, decoy=10, weapons=None, coupled=True, spooled=False, pwr=None, name="AEGS_Gladius_1"):
    ann = {"misl": "ANNUNCIATOR_STATE_" + (misl or "NOMINAL"), "hit": "ANNUNCIATOR_STATE_" + (hit or "NOMINAL"),
           "pwr": "ANNUNCIATOR_STATE_" + (pwr or "NOMINAL")}
    inst = {"radar_altitude": alt if alt is not None else 3.4e38, "altitude": alt if alt is not None else 3.4e38}
    vs = {"name": name, "class_name": "AEGS_Gladius", "annunciators": ann,
          "flight": {"state": {"is_landed": landed, "gear": "VEHICLE_COMPONENT_DEPLOYMENT_STATE_" + gear},
                     "settings": {"ifcs_coupled": {"enabled": True, "active": coupled}}, "instruments": inst},
          "shields": {"level": shields, "faces": faces if faces is not None else [shields]}, "health": health}
    if mode:
        vs["master_mode"] = {"mode": "VEHICLE_MASTER_MODE_" + mode, "spooled": spooled}
    return {
        "vehicle": {"state": vs},
        "weapons": {"weapons": weapons if weapons is not None else [{"name": "gun1", "is_powered": True, "ready_to_fire": True}],
                    "countermeasures": [{"type": "COUNTERMEASURE_TYPE_NOISE", "amount": noise}, {"type": "COUNTERMEASURE_TYPE_DECOY", "amount": decoy}]},
        "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "pilot"},
                  "vitals": {"health": {"current": 100, "max": 100}}},
    }


def foot(health=100, oxygen=100, breathable=True, hr=60, radiation=0.0, loco="ON_FOOT"):
    return {"actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_" + loco},
                      "vitals": {"health": {"current": health, "max": 100}, "oxygen": {"current": oxygen, "max": 100},
                                 "thirst": {"current": 80, "max": 100}, "hunger": {"current": 80, "max": 100}, "heart_rate": hr},
                      "environment": {"breathable_atmosphere": breathable, "ambient_radiation_rate": radiation}}}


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
    # About 5 s from the ground: near 500 m at this speed, not up at 2000 m.
    assert 400 <= first_at <= 520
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
    assert r(ship(gear="DEPLOYED", coupled=False)) == ["decoupled"]
    assert r(ship(gear="DEPLOYED", mode="NAVIGATION", shields=0, coupled=False)) == ["nav"]
    assert r(ship(gear="DEPLOYED", mode="NAVIGATION", shields=0, coupled=False, spooled=True)) == ["quantum_ready"]


def test_weapon_out_of_action_and_damage_light():
    r = Run()
    r(ship())
    bad = [{"name": "gun1", "is_powered": True, "ready_to_fire": False}]
    said = []
    for _ in range(20):                                           # 4 s not ready
        said += r(ship(weapons=bad))
    assert said == ["weapon_inop"]
    r = Run()
    r(ship(weapons=[{"name": "a", "is_powered": True, "ready_to_fire": True}, {"name": "b", "is_powered": True, "ready_to_fire": True}]))
    assert r(ship(weapons=[{"name": "a", "is_powered": True, "ready_to_fire": True}])) == ["weapon_inop"]
    r = Run()
    r(ship())
    assert r(ship(pwr="MINOR_ON")) == []
    assert r(ship(pwr="MAJOR_ON")) == ["power_damaged"]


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
