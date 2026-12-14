"""Made-up telemetry frames for the callout rules, in the shape the game sends (field names as in
the proto, enums as their full names). Shared by tests/test_callouts.py and
tools/make_callout_cases.py, which writes the cases 7Net's copy of the rules is checked against
(lib/callout-rules.mjs there builds the same frames from the same arguments)."""


def ship(mode="SCM", misl=None, hit=None, shields=1.0, faces=None, health=1.0, gear="RETRACTED", alt=None, landed=False,
         noise=10, decoy=10, weapons=None, coupled=True, spooled=False, pwr=None, name="AEGS_Gladius_1",
         cls="AEGS_Gladius", vsi=None, speed=None, prox=None, thr=None, qdrv=None, gsafe=None, esp=None, power=None,
         density=None, vtol=None, role="PILOT", vtype="SPACESHIP", boost_crit=None, quantum_active=False):
    """A seated frame. `coupled` is the pilot's setting (enabled); `quantum_active` makes the flight
    computer's own value (active) differ from it, as quantum travel does."""
    ann = {"misl": "ANNUNCIATOR_STATE_" + (misl or "NOMINAL"), "hit": "ANNUNCIATOR_STATE_" + (hit or "NOMINAL"),
           "pwr": "ANNUNCIATOR_STATE_" + (pwr or "NOMINAL"), "prox": "ANNUNCIATOR_STATE_" + (prox or "NOMINAL"),
           "thr": "ANNUNCIATOR_STATE_" + (thr or "NOMINAL")}
    if qdrv:
        ann["qdrv"] = "ANNUNCIATOR_STATE_" + qdrv
    inst = {"radar_altitude": alt if alt is not None else 3.4e38, "altitude": alt if alt is not None else 3.4e38}
    if vsi is not None:
        inst["vertical_speed_indicator"] = vsi
    if speed is not None:
        inst["speed"] = speed
    if density is not None:
        inst["atmospheric_density"] = density
    if boost_crit is not None:
        inst["boost"] = {"critical": boost_crit}
    settings = {"ifcs_coupled": {"enabled": coupled, "active": (not coupled) if quantum_active else coupled}}
    if gsafe is not None:
        settings["ifcs_g_safe"] = {"enabled": True, "active": gsafe}
    if esp is not None:
        settings["ifcs_esp"] = {"enabled": True, "active": esp}
    fstate = {"is_landed": landed, "gear": "VEHICLE_COMPONENT_DEPLOYMENT_STATE_" + gear}
    if vtol:
        fstate["vtol"] = "VEHICLE_COMPONENT_DEPLOYMENT_STATE_" + vtol
    vs = {"name": name, "class_name": cls, "type": "VEHICLE_TYPE_" + vtype, "annunciators": ann,
          "flight": {"state": fstate, "settings": settings, "instruments": inst},
          "shields": {"level": shields, "faces": faces if faces is not None else [shields]}, "health": health}
    if power is not None:
        vs["power"] = power
    if mode:
        vs["master_mode"] = {"mode": "VEHICLE_MASTER_MODE_" + mode, "spooled": spooled}
    return {
        "vehicle": {"state": vs},
        "weapons": {"weapons": weapons if weapons is not None else [{"name": "gun1", "is_powered": True, "ready_to_fire": True}],
                    "countermeasures": [{"type": "COUNTERMEASURE_TYPE_NOISE", "amount": noise}, {"type": "COUNTERMEASURE_TYPE_DECOY", "amount": decoy}]},
        "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "pilot", "crew_role": "ACTOR_CREW_ROLE_" + role},
                  "vitals": {"health": {"current": 100, "max": 100}}},
    }


def foot(health=100, oxygen=100, breathable=True, hr=60, radiation=0.0, loco="ON_FOOT"):
    return {"actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_" + loco},
                      "vitals": {"health": {"current": health, "max": 100}, "oxygen": {"current": oxygen, "max": 100},
                                 "thirst": {"current": 80, "max": 100}, "hunger": {"current": 80, "max": 100}, "heart_rate": hr},
                      "environment": {"breathable_atmosphere": breathable, "ambient_radiation_rate": radiation}}}
