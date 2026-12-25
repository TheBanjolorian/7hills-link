"""0.52.0: only the fields named in outgoing.py go to 7Net. What a patch adds to the game's telemetry
stays on the PC until somebody has written it there, and on the page about the member's data."""

import copy
import json

import callout_frames as cf
from sevenhills_link import outgoing
from sevenhills_link.outgoing import for_upload

NEVER = {"uec_balance": 123456, "player_name": "Somebody"}


def full_ship() -> dict:
    f = cf.ship(mode="NAV", qt=["TRAVELING", 1.0, 30, "Hurston"], air=[90, 1.0, True], opmode="MISSILE", doors=[True, False],
                power={"engines": True, "coolers": False}, gsafe=True, vsi=-2.0, speed=120.0, boost_crit=True, vtol="DEPLOYED")
    f["actor"]["state"].update(NEVER)
    return f


def at(frame, path):
    for part in path.split("."):
        frame = frame[int(part) if part.isdigit() else part]
    return frame


def test_all_that_7net_reads_goes_as_the_game_gave_it():
    f = full_ship()
    out = for_upload(f)
    want = copy.deepcopy(f)
    for name in NEVER:
        del want["actor"]["state"][name]
    assert out == want
    walk = cf.foot(radiation=0.2, pressure=0.9, net=[30, 0, 28], clock=5)
    del walk["header"]
    assert for_upload(walk) == walk


def test_what_a_patch_adds_stays_here_wherever_it_is():
    f = full_ship()
    new = {"who_is_near": ["a", "b"]}
    places = ["", "actor", "actor.state", "actor.vitals", "actor.vitals.health", "vehicle", "vehicle.state", "vehicle.state.flight",
              "vehicle.state.flight.instruments", "vehicle.state.flight.settings", "vehicle.state.power", "vehicle.state.shields",
              "vehicle.state.quantum_travel.destination", "weapons", "weapons.weapons.0", "weapons.countermeasures.1"]
    for place in places:
        g = copy.deepcopy(f)
        box = at(g, place) if place else g
        box["new_thing"], box["new_box"] = "secret", new
        for mode in ("off", "online", "full"):
            assert for_upload(g, mode, True) == for_upload(f, mode, True), place or "the frame"


def test_a_named_value_that_grows_parts_of_its_own_stays_here():
    f = full_ship()
    f["actor"]["state"]["seat_name"] = {"name": "pilot", "beside": "somebody"}
    f["vehicle"]["state"]["annunciators"]["new"] = {"text": "somebody"}
    f["vehicle"]["state"]["name"] = ["a", "b"]
    out = for_upload(f)
    assert "seat_name" not in out["actor"]["state"] and "name" not in out["vehicle"]["state"]
    assert "new" not in out["vehicle"]["state"]["annunciators"]
    # A new warning light with an ordinary value is a warning light.
    f["vehicle"]["state"]["annunciators"]["new"] = "ANNUNCIATOR_STATE_OFF"
    assert for_upload(f)["vehicle"]["state"]["annunciators"]["new"] == "ANNUNCIATOR_STATE_OFF"


def test_the_share_level_decides_the_rest():
    f = cf.foot(crime=3, system="Stanton", jur="Crusader", armistice=True, contract=["c1", "Go there", 1, 5])
    f["actor"]["state"].update(NEVER)
    f["actor"]["state"]["tracked_contract"]["details"]["shared_with"] = ["Somebody"]

    def state(mode, place): return for_upload(f, mode, place)["actor"]["state"]
    for place in (True, False):
        assert set(state("off", place)) == set(state("online", place)) == {"locomotion"}
        assert {"crime_stat", "tracked_contract"} <= set(state("full", place))
        assert ("location" in state("full", place)) == place
        assert "shared_with" not in state("full", place)["tracked_contract"]["details"]
    everything = json.dumps([for_upload(f, m, p) for m in ("off", "online", "full") for p in (True, False)])
    assert not any(str(v) in everything for v in NEVER.values())
    # A word Link does not know as a share level shares nothing more.
    assert set(state("everything", True)) == {"locomotion"}


def test_the_games_frame_is_not_changed():
    f = full_ship()
    before = copy.deepcopy(f)
    for_upload(f, "full", True)["actor"]["state"]["locomotion"] = "changed"
    assert f == before
    assert "crime_stat" not in outgoing.SENT["actor"]["state"]


def test_odd_frames():
    assert for_upload(None) is None
    for odd in ({}, {"actor": None}, {"actor": 1, "vehicle": []}, {"actor": {"state": None}}, {"weapons": {"weapons": None}},
                {"vehicle": {"state": {}}}, {"weapons": {"weapons": [None, 1, {"name": "g"}]}}):
        for mode in ("off", "full"):
            assert isinstance(for_upload(odd, mode, True), dict), odd
