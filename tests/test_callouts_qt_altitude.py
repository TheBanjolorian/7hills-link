"""The quantum altitude callout (0.41.0): climbing through the height where a quantum jump can
start on the planet or moon the game's location names. 7Net's copy of the rule
(lib/callout-rules.mjs) is checked with the same frames in lib/callout-qt-altitude.test.mjs."""

from sevenhills_link.callouts import Engine, _qt_key

STANTON = {"id": "StantonSolarSystem", "display_name": "Stanton"}
ORISON = [STANTON, {"id": "Stanton2", "display_name": "Crusader"}, {"id": "Orison", "display_name": "Orison"}]
TABLE = {"crusader": 90_000, "daymar": 3_830}


def frame(altitude, role="ACTOR_CREW_ROLE_PILOT", where=ORISON):
    return {
        "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "crew_role": role, "seat_name": "Pilot",
                            "location": {"hierarchy": where}}},
        "vehicle": {"state": {"class_name": "AEGS_Gladius", "name": "AEGS_Gladius_1",
                              "flight": {"instruments": {"altitude": altitude}}}},
    }


def run(alts, table=TABLE, **kw):
    e = Engine()
    e.configure({"quantum_altitude": {"rearm_pct": 5}})
    e.set_qt_altitudes(table)
    said = []
    for i, a in enumerate(alts):
        if "quantum_altitude" in [k for k, _ in e.feed(frame(a, **kw), [], i * 0.5)]:
            said.append(i)
    return said


def test_climbing_from_orison_through_90_km_is_called_once_after_a_second_above():
    assert run([79_250, 85_000, 89_900, 90_100, 90_200, 90_400, 91_000, 95_000]) == [5]


def test_starting_above_the_line_is_quiet_until_the_ship_has_been_below_it():
    assert run([95_000, 96_000, 97_000, 98_000]) == []
    assert run([95_000, 84_000, 91_000, 91_000, 91_000, 91_000]) == [4]


def test_hovering_around_the_line_is_not_called_twice():
    assert run([80_000, 90_500, 90_500, 90_500, 89_500, 90_500, 90_500, 90_500]) == [3]


def test_the_deepest_body_counts_and_gunners_and_unknown_places_are_quiet():
    daymar = [STANTON, {"display_name": "Crusader"}, {"display_name": "Daymar"}, {"display_name": "Shubin Mining Facility SCD-1"}]
    assert run([1_000, 3_000, 4_000, 4_100, 4_200], where=daymar) == [4]
    assert run([79_250, 91_000, 91_000, 91_000], role="ACTOR_CREW_ROLE_GUNNER") == []
    assert run([79_250, 91_000, 91_000, 91_000], where=[STANTON]) == []
    assert run([79_250, 1e30, 1e30, 1e30]) == []      # space: the game sends no altitude


def test_nothing_without_the_table_from_7net():
    assert run([79_250, 91_000, 91_000, 91_000], table={}) == []
    assert _qt_key("Pyro V") == "pyrov"
