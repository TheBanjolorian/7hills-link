"""Made-up telemetry frames for the callout rules, in the shape the game sends (field names as in
the proto, enums as their full names). Shared by tests/test_callouts.py and
tools/make_callout_cases.py, which writes the cases 7Net's copy of the rules is checked against
(lib/callout-rules.mjs there builds the same frames from the same arguments)."""


def ship(mode="SCM", misl=None, hit=None, shields=1.0, faces=None, health=1.0, gear="RETRACTED", alt=None, landed=False,
         noise=10, decoy=10, weapons=None, coupled=True, spooled=False, pwr=None, name="AEGS_Gladius_1",
         cls="AEGS_Gladius", vsi=None, speed=None, prox=None, thr=None, qdrv=None, gsafe=None, esp=None, power=None,
         density=None, vtol=None, role="PILOT", vtype="SPACESHIP", boost_crit=None, quantum_active=False,
         air=None, qt=None, opmode=None, doors=None, lights=None):
    """A seated frame. `coupled` is the pilot's setting (enabled); `quantum_active` makes the flight
    computer's own value (active) differ from it, as quantum travel does. 0.38.0: `air` is
    [oxygen 0..100, pressure, breathable]; `qt` is [state, calibration, eta seconds, destination]
    (the drive's own state, 5.0); `opmode` the operator mode ("MISSILE")."""
    ann = {"misl": "ANNUNCIATOR_STATE_" + (misl or "NOMINAL"), "hit": "ANNUNCIATOR_STATE_" + (hit or "NOMINAL"),
           "pwr": "ANNUNCIATOR_STATE_" + (pwr or "NOMINAL"), "prox": "ANNUNCIATOR_STATE_" + (prox or "NOMINAL"),
           "thr": "ANNUNCIATOR_STATE_" + (thr or "NOMINAL")}
    if qdrv:
        ann["qdrv"] = "ANNUNCIATOR_STATE_" + qdrv
    for k, v in (lights or {}).items():      # other lights by name: {"shld": "MAJOR_ON"} (0.40.1)
        ann[k] = "ANNUNCIATOR_STATE_" + v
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
    if doors is not None:      # [open, locked] (0.39.0)
        vs["doors"] = {"open_state": "DOOR_OPEN_STATE_" + ("OPENED" if doors[0] else "CLOSED"),
                       "lock_state": "DOOR_LOCK_STATE_" + ("LOCKED" if doors[1] else "UNLOCKED")}
    if qt is not None:
        vs["quantum_travel"] = {"state": "QUANTUM_TRAVEL_STATE_" + qt[0], "calibration_ratio": qt[1], "eta_seconds": qt[2]}
        if qt[3]:
            vs["quantum_travel"]["destination"] = {"id": qt[3], "display_name": qt[3]}
    actor = {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "pilot", "crew_role": "ACTOR_CREW_ROLE_" + role},
             "vitals": {"health": {"current": 100, "max": 100}}}
    if opmode:
        actor["state"]["operator_mode"] = "ACTOR_OPERATOR_MODE_" + opmode
    if air is not None:
        actor["vitals"]["oxygen"] = {"current": air[0], "max": 100}
        actor["vitals"]["pressure"] = air[1]
        actor["environment"] = {"breathable_atmosphere": air[2]}
    return {
        "vehicle": {"state": vs},
        "weapons": {"weapons": weapons if weapons is not None else [{"name": "gun1", "is_powered": True, "ready_to_fire": True}],
                    "countermeasures": [{"type": "COUNTERMEASURE_TYPE_NOISE", "amount": noise}, {"type": "COUNTERMEASURE_TYPE_DECOY", "amount": decoy}]},
        "actor": actor,
    }


JURISDICTION_IDS = {"Ungoverned": "UnclaimedSpace", "Klescher Rehabilitation": "KlescherPrison"}


def foot(health=100, oxygen=100, breathable=True, hr=60, radiation=0.0, loco="ON_FOOT", pressure=None, crime=None,
         system=None, jur=None, armistice=None, contract=None, net=None, clock=None):
    """A frame on foot. 0.38.0: `loco="UNSPECIFIED"` is the empty frame a respawn sends; `system`
    ("Stanton"), `jur` (the jurisdiction's name) and `armistice` make the location; `contract` is
    [id, objective, objectives done, ends at (ms) or None]; `net` is [ping ms, loss %, server fps]
    (Debug Info); `clock` the game's time in ms."""
    state = {"locomotion": "ACTOR_LOCOMOTION_STATE_" + loco}
    vitals = {"health": {"current": health, "max": 100}, "oxygen": {"current": oxygen, "max": 100},
              "thirst": {"current": 80, "max": 100}, "hunger": {"current": 80, "max": 100}, "heart_rate": hr}
    if pressure is not None:
        vitals["pressure"] = pressure
    if crime is not None:
        state["crime_stat"] = crime
    if system is not None or jur is not None or armistice is not None:
        state["location"] = {
            "hierarchy": [{"id": system + "SolarSystem", "display_name": system + " System"}] if system else [],
            "jurisdiction": {"id": JURISDICTION_IDS.get(jur, jur.replace(" ", "")), "display_name": jur} if jur else {},
            "armistice_zone": bool(armistice)}
    if contract is not None:
        details = {"contract_id": contract[0], "title": "Contract", "current_objective": {"text": contract[1]},
                   "objectives_completed": contract[2], "objectives_total": 3}
        if contract[3] is not None:
            details["ends_at_unix_ms"] = str(contract[3])
        state["tracked_contract"] = {"revision": 1, "details": details}
    out = {"actor": {"state": state, "vitals": vitals,
                     "environment": {"breathable_atmosphere": breathable, "ambient_radiation_rate": radiation}}}
    if net is not None:
        out["game"] = {"debug": {"network": {"ping_ms": net[0], "packet_loss_percent": net[1]}, "server": {"fps": net[2]}}}
    if clock is not None:
        out["header"] = {"game_time_unix_ms": str(clock)}
    return out
