"""position.py: the debug text → latitude, longitude and height, and the checks that guard it.

The blocks are the lines a real 4.10 screen showed on and over Cellin and over Crusader
on 2026-11-25 (only the lines position.py reads; no session or server names).
"""

import time

import pytest

from sevenhills_link import location, position
from sevenhills_link.location import Places, Tracker
from sevenhills_link.screen import ScreenReader

PLACES = Places.load()

ON_FOOT = """Zone: OOC_Stanton_2a_Cellin Pos: -102.1047km -72.5157km -228.7069km
Zone: SolarSystem_926655998358 Pos: -18987729.9791km -2708970.2118km -228.7069km
Zone: Root Pos: -18987729.9791km -2708970.2118km -228.7069km
Current player location : Stanton2a
Planet:OOC_Stanton_2a_Cellin  (Load Complete)
Radius: 260000.000000 ElevationUnderCam: 748.671875 Altitude 1.714687
XYPos: -116075.242613 -82437.771268 Page: 5 (-Z)"""

IN_SHIP = """Zone: AEGS_Idris_M_900000000001 Pos: -1.90m -11.21m 21.05m
Zone: OOC_Stanton_2a_Cellin Pos: -209.1607km 353.0190km 85.5262km
Zone: SolarSystem_926655998358 Pos: -18987406.9417km -2708653.7363km 85.5262km
Zone: Root Pos: -18987406.9417km -2708653.7363km 85.5262km
Current player location : Stanton2a
Planet:OOC_Stanton_2a_Cellin (working) (Load Complete)
Radius: 260000.000000 ElevationUnderCam: 783.593750 Altitude 158364.758253
XYPos: -154047.798684 62990.391739 Page: 2 (+Y)"""

OVER_CRUSADER = """Zone: OOC_Stanton_2_Crusader Pos: -2135.36m 2703.84m 10684.4272km
Zone: SolarSystem_926655998358 Pos: -18962172.5763km -2664960.3854km 10684.4272km
Planet:OOC_Stanton_2_Crusader  (Load Complete)
Radius: 7450010.000000 ElevationUnderCam: 5.500000 Altitude 3234412.241793
XYPos: -1488.935917 1885.324695 Page: 4 (+Z)"""

OPEN_SPACE = """Zone: AEGS_Idris_M_900000000001 Pos: -1.91m -11.22m 21.06m
Zone: jumppoint_nyx_castra Pos: 9035.69m 55.2258km -5200.68m
Zone: SolarSystem_926655998363 Pos: -13499926.6148km -23382659.9120km -5200.68m
Current player location : RR_JP_NyxCastra  (LZ : RR_JP_NyxCastra)
No Current Planet"""


def test_on_foot_on_cellin():
    p = position.body_position(ON_FOOT, PLACES)
    assert p["body"] == "stanton/crusader/cellin"
    assert p["lat"] == pytest.approx(-61.296, abs=0.002) and p["lon"] == pytest.approx(-144.617, abs=0.002)
    assert 700 < p["alt"] < 800
    assert p["checked"] == ["distance", "side"]


def test_in_a_ship_the_body_is_the_second_zone_and_the_height_is_the_orbit():
    p = position.body_position(IN_SHIP, PLACES)
    assert p["body"] == "stanton/crusader/cellin"
    assert p["lat"] == pytest.approx(11.77, abs=0.01) and p["lon"] == pytest.approx(120.65, abs=0.01)
    assert p["alt"] == pytest.approx(159148, abs=5)


def test_mixed_units_over_a_planet():
    p = position.body_position(OVER_CRUSADER, PLACES)
    assert p["body"] == "stanton/crusader" and p["lat"] > 89.9 and p["alt"] == pytest.approx(3234418, abs=10)


def test_open_space_gives_no_position():
    assert position.body_position(OPEN_SPACE, PLACES) is None
    assert position.body_position("", PLACES) is None
    assert position.body_position(None, PLACES) is None


def test_no_radius_line_no_position():
    assert position.body_position("\n".join(x for x in ON_FOOT.splitlines() if not x.startswith("Radius")), PLACES) is None


@pytest.mark.parametrize("wrong", [
    ON_FOOT.replace("-102.1047km", "-162.1047km"),     # a digit misread
    ON_FOOT.replace("-102.1047km", "-1021047km"),      # the decimal point lost
    ON_FOOT.replace("-72.5157km -228.7069km\nZone: Solar", "-72.5157km 228.7069km\nZone: Solar"),   # the minus sign of the largest number lost
    ON_FOOT.replace("260000.000000", "280000.000000"),  # the radius misread
    ON_FOOT.replace("-102.1047km -72.5157km", "-102.1047km"),   # a number missing
])
def test_a_misread_number_is_thrown_away(wrong):
    assert position.body_position(wrong, PLACES) is None


def test_reads_what_text_recognition_makes_of_it():
    as_read = ON_FOOT.replace("OOC_Stanton_2a_Cellin Pos", "OOC Stanton 2a Cellin Pos").replace("-102.1047km", "−102.1047krn").replace("-72.5157km -228", "-72. 5157kn -228") \
        .replace("260000.000000", "26øøøø.øøøøøø").replace("Radius:", "Radius;").replace("ElevationUnderCam:", "ElevationUnderCam?")
    p = position.body_position(as_read, PLACES)
    assert p and p["body"] == "stanton/crusader/cellin" and p["lat"] == pytest.approx(-61.296, abs=0.002)


def test_two_positions_apart():
    a = position.body_position(ON_FOOT, PLACES)
    b = position.body_position(ON_FOOT.replace("-102.1047km -72.5157km -228.7069km\nZone: Solar", "-102.0441km -72.4713km -228.7454km\nZone: Solar")
                               .replace("748.671875 Altitude 1.714687", "746.281250 Altitude 1.759458"), PLACES)
    assert b and 60 < position.apart_m(a, b) < 150


def test_five_decimals_and_the_radius_to_the_metre():
    """0.33.1: lat/lon to five decimals, and the radius in km to the metre, so 7Net's
    r * 1000 + alt is the distance from the middle. Crusader's radius is 7 450 010 m: in whole
    km the 10 m were lost (on a body up to 500 m)."""
    p = position.body_position(ON_FOOT, PLACES)
    lat, lon = p["exact"]
    assert p["lat"] == round(lat, 5) and p["lon"] == round(lon, 5)
    r, t = reader(True)
    over = OVER_CRUSADER
    r.look(over); r.look(over)
    q = position.body_position(over, PLACES)
    assert q["radius"] == 7450010.0
    assert r.position["r"] == 7450.01
    x, y, z = -2135.36, 2703.84, 10684427.2
    assert r.position["r"] * 1000 + r.position["alt"] == pytest.approx((x * x + y * y + z * z) ** 0.5, abs=1)
    assert r.last["position"]["radius"] == 7450010.0    # shown under "Test screen reading"


def reader(share: bool):
    t = Tracker(PLACES)
    t.share_position = share
    return ScreenReader(t, PLACES), t


def test_a_position_counts_after_two_readings_and_is_sent_only_when_shared():
    r, t = reader(True)
    r.look(ON_FOOT)
    assert t.screen_pos is None                      # one reading is not enough
    r.look(ON_FOOT)
    assert t.screen_pos["body"] == "stanton/crusader/cellin"
    snap = t.snapshot()
    assert snap["place_id"] == "stanton/crusader/cellin"
    assert snap["pos"] == {"body": "stanton/crusader/cellin", "lat": pytest.approx(-61.296, abs=0.002), "lon": pytest.approx(-144.617, abs=0.002), "alt": pytest.approx(750, abs=3),
                           "hdg": None, "r": 260, "agl": 1.7}
    assert set(snap["pos"]) == {"body", "lat", "lon", "alt", "hdg", "r", "agl"}     # nothing else leaves the PC
    assert r.last["position"]["checked"] == ["distance", "side"]

    r2, t2 = reader(False)
    r2.look(ON_FOOT); r2.look(ON_FOOT)
    assert t2.screen_pos is not None                 # read, for "Test screen reading"
    assert "pos" not in t2.snapshot()                # but not sent: the setting is off


def test_a_jump_between_two_readings_does_not_count():
    r, t = reader(True)
    r.look(ON_FOOT)
    # The minus sign of a smaller number lost: the distance check cannot see it, the jump can.
    r.look(ON_FOOT.replace("-72.5157km -228.7069km\nZone: Solar", "72.5157km -228.7069km\nZone: Solar"))
    assert t.screen_pos is None
    r.look(ON_FOOT)
    assert t.screen_pos is None                      # the reading before it was the wrong one
    r.look(ON_FOOT)
    assert t.screen_pos is not None


def test_an_old_position_is_not_sent_and_one_on_another_body_neither():
    r, t = reader(True)
    r.look(ON_FOOT); r.look(ON_FOOT)
    t.screen_pos["at"] = t._pos_kept[0]["at"] = time.time() - location.POS_KEEP_S - 1
    assert "pos" not in t.snapshot()
    t.screen_pos["at"] = time.time()
    t.screen = {"place_id": "stanton/crusader/daymar", "at": time.time()}
    assert "pos" not in t.snapshot()


def test_no_debug_block_puts_the_position_in_radio_shadow():
    """0.12.2: the debug text gone (the map open, the menu, a misread) no longer clears the
    position at once: the last one is sent on with its age (radio shadow)."""
    r, t = reader(True)
    t.snapshot()
    r.look(ON_FOOT); r.look(ON_FOOT)
    t.snapshot()                              # the client asks every moment
    r.look("FPS 60")
    assert t.screen_pos is None
    pos = t.snapshot()["pos"]
    assert pos["body"] == "stanton/crusader/cellin" and pos["hdg"] is None and abs(pos["read_at"] - time.time()) < 5


def test_the_radio_shadow_lasts_five_minutes_on_a_body(monkeypatch):
    r, t = reader(True)
    t.snapshot()
    r.look(ON_FOOT); r.look(ON_FOOT)
    t.snapshot()
    read = t.screen_pos["at"]
    r.look("FPS 60")
    real = time.time
    for later, sent in ((location.POS_STALE_S + 1, True), (location.POS_KEEP_S - 1, True), (location.POS_KEEP_S + 1, False)):
        monkeypatch.setattr(location.time, "time", lambda d=later: read + d)
        snap = t.snapshot()
        assert ("pos" in snap) == sent, later
        if sent:
            from sevenhills_link.core import aged
            assert abs(aged(snap, read + later)["pos"]["seen_s"] - later) <= 1
    monkeypatch.setattr(location.time, "time", real)


def test_the_radio_shadow_ends_when_sharing_stops_or_screen_reading_is_switched_off():
    r, t = reader(True)
    t.snapshot()
    r.look(ON_FOOT); r.look(ON_FOOT)
    t.snapshot()                              # the client asks every moment
    r.look("FPS 60")
    assert "pos" in t.snapshot()
    t.share_position = False
    assert "pos" not in t.snapshot()
    t.share_position = True
    assert "pos" in t.snapshot()
    r.set_enabled(False)
    assert "pos" not in t.snapshot()


def test_the_radio_shadow_ends_when_game_log_says_something_new():
    """A landing, a new place, a server join: the last position no longer says where the
    member is."""
    r, t = reader(True)
    t.snapshot()
    r.look(ON_FOOT); r.look(ON_FOOT)
    t.snapshot()                              # the client asks every moment
    r.look("FPS 60")
    assert "pos" in t.snapshot()
    t.system = "nyx"                          # what a jump to another system sets
    assert "pos" not in (t.snapshot() or {})
    t2 = Tracker(PLACES); t2.share_position = True
    r2 = ScreenReader(t2, PLACES)
    t2.snapshot(); r2.look(ON_FOOT); r2.look(ON_FOOT); t2.snapshot(); r2.look("FPS 60")
    t2.reset()
    assert t2._pos_kept is None and t2._space_kept is None


def test_a_fresh_position_has_no_age_and_nothing_but_what_was_sent_before():
    from sevenhills_link.core import aged
    r, t = reader(True)
    r.look(ON_FOOT); r.look(ON_FOOT)
    snap = t.snapshot()
    assert "read_at" not in snap["pos"] and aged(snap, time.time()) == snap


def test_the_course_is_the_way_the_member_moves():
    assert position.bearing((0, 0), (1, 0)) == pytest.approx(0)          # towards the north pole
    assert position.bearing((0, 0), (0, 1)) == pytest.approx(90)         # east
    assert position.bearing((10, 20), (9, 20)) == pytest.approx(180)
    assert position.bearing((0, 0), (0, -1)) == pytest.approx(270)
    assert position.ground_m((0, 0), (0, 1), 260000) == pytest.approx(4537.9, abs=1)


def at(lat: float, lon: float) -> str:
    """ON_FOOT with the member moved to this latitude and longitude, at the same height."""
    import math
    r = 260.7503860                     # km from Cellin's middle, as in ON_FOOT
    la, lo = math.radians(lat), math.radians(lon)
    x, y, z = r * math.cos(la) * math.cos(lo), r * math.cos(la) * math.sin(lo), r * math.sin(la)
    return ON_FOOT.replace("-102.1047km -72.5157km -228.7069km\nZone: Solar", f"{x:.4f}km {y:.4f}km {z:.4f}km\nZone: Solar")


def test_a_course_comes_after_twenty_metres_and_stays_while_standing_still():
    r, t = reader(True)
    r.look(at(-61.2958, -144.6173)); r.look(at(-61.2958, -144.6173))
    assert t.snapshot()["pos"]["hdg"] is None and t.snapshot()["pos"]["r"] == 260      # no course yet; the radius in km
    r.look(at(-61.2948, -144.6173))                     # 5 m north: not enough
    assert t.snapshot()["pos"]["hdg"] is None
    r.look(at(-61.2858, -144.6173))                     # 45 m north of where it started
    hdg = t.snapshot()["pos"]["hdg"]
    assert hdg is not None and (hdg <= 3 or hdg >= 357), hdg
    r.look(at(-61.2858, -144.6173))                     # standing still: the course stays
    assert t.snapshot()["pos"]["hdg"] == hdg
    r.look(at(-61.2858, -144.5973))                     # 43 m east
    assert 85 <= t.snapshot()["pos"]["hdg"] <= 95


def test_a_landing_name_with_the_games_own_word_for_the_kind_of_place():
    assert PLACES.outpost("Stanton2a_IndyMiner_TramMyers") == "stanton/crusader/cellin/tram-myers-mining"
    assert PLACES.outpost("Stanton2a_IndyFarmer_GalleteFamily") == "stanton/crusader/cellin/gallete-family-farms"
    assert PLACES.outpost("Stanton2a_Hickes") == "stanton/crusader/cellin/hickes-research-outpost"
    assert PLACES.outpost("Stanton2b_ShubinMining_SCD1") == "stanton/crusader/daymar/shubin-mining-facility-scd-1"
    assert PLACES.outpost("Stanton2a_IndyMiner_Nowhere") is None          # nothing telling left
    assert PLACES.outpost("Stanton2a_Security") is None                   # eight security posts: not one


def test_the_position_on_terminus_from_a_misread_zone_name():
    from sevenhills_link.location import Places
    text = "\n".join(["Zone: pyr06 Pos: -199.4489km 199.1949km -50.5566km",
                      "Zone: SolarSystem 926675998371 Pos: -48118219.6840km 48503407.6580km -50.5566km",
                      "Zone: Root Pos: -48118219.6840km 48503407.6580km -50.5566km",
                      "Radius: 285000.000000 ElevationUnderCam: 1379.906250 Altitude 1.739387",
                      "XYPos: 284636.953127 -72242.190123 Page: 1 (-X)"])
    pos = position.body_position(text, Places.load())
    assert pos and pos["body"] == "pyro/terminus" and pos["checked"] == ["distance", "side"]
    assert abs(pos["lat"] + 10.168) < 0.01 and abs(pos["lon"] - 135.037) < 0.01 and abs(pos["alt"] - 1382) <= 1


# ---- 0.9.0: the position in the solar system's own frame (open space)

def test_the_system_position_is_read_in_km_and_checked_against_the_root_line():
    p = position.system_position(ON_FOOT)
    assert (p["x"], p["y"], p["z"]) == (-18987730.0, -2708970.2, -228.7)
    assert p["checked"] == ["root"] and p["zone"] == "926655998358"
    # In open space the block has no Root line: the two readings in a row are the check.
    q = position.system_position(OPEN_SPACE)
    assert (q["x"], q["y"]) == (-13499926.6, -23382659.9) and q["z"] == pytest.approx(-5.2, abs=0.01)
    assert q["checked"] == []


def test_a_system_line_that_disagrees_with_the_root_line_does_not_count():
    wrong = ON_FOOT.replace("Zone: Root Pos: -18987729.9791km", "Zone: Root Pos: -18987129.9791km")
    assert position.system_position(wrong) is None
    assert position.system_position("Zone: OOC_Stanton_2a_Cellin Pos: -102.1047km -72.5157km -228.7069km") is None
    assert position.system_position(None) is None


def test_the_space_position_counts_after_two_readings_and_is_sent_only_when_shared():
    r, t = reader(True)
    r.look(OPEN_SPACE)
    assert t.screen_space is None                    # one reading is not enough
    r.look(OPEN_SPACE)
    assert set(t.screen_space) == {"sys", "x", "y", "z", "at"}
    snap = t.snapshot()
    assert snap["space"] == {"sys": "nyx", "x": -13499926.6, "y": -23382659.9, "z": pytest.approx(-5.2, abs=0.01)}
    assert "pos" not in snap                         # no planet or moon here

    r2, t2 = reader(False)
    r2.look(OPEN_SPACE); r2.look(OPEN_SPACE)
    assert t2.screen_space is not None               # read, for "Test screen reading"
    assert "space" not in t2.snapshot()              # but not sent: the setting is off


def test_a_quantum_jump_between_two_readings_does_not_count_in_space():
    r, t = reader(True)
    r.look(OPEN_SPACE)
    r.look(OPEN_SPACE.replace("-13499926.6148km", "-13299926.6148km"))   # 200 000 km in one look
    assert t.screen_space is None
    r.look(OPEN_SPACE.replace("-13499926.6148km", "-13299926.6148km"))
    assert t.screen_space["x"] == -13299926.6


def test_an_old_space_position_is_not_sent_and_no_block_clears_it():
    r, t = reader(True)
    r.look(OPEN_SPACE); r.look(OPEN_SPACE)
    t.screen_space["at"] = time.time() - 60
    assert "space" not in t.snapshot()
    r.look("nothing here")
    assert t.screen_space is None


# ---- 0.9.1: which system the numbers belong to comes from the screen, never from Game.log

DEEP_SPACE_NYX = "Zone: AEGS_Idris_M_900000000001 Pos: -1.91m -11.22m 21.06m\nZone: SolarSystem_926655998363 Pos: -13499926.6148km -23382659.9120km -5200.68m\nNo Current Planet"


def test_space_is_not_sent_until_the_screen_has_named_a_place_in_that_system():
    r, t = reader(True)
    t.system, t.body, t._body_by = "stanton", "stanton/hurston", "name"   # Game.log: hours ago, in Stanton
    r.look(DEEP_SPACE_NYX); r.look(DEEP_SPACE_NYX)
    assert t.screen_space is None                    # the zone's system is not known: nothing to send
    assert "space" not in t.snapshot()
    r.look(OPEN_SPACE); r.look(OPEN_SPACE)           # the jump point's zone names a place in Nyx
    r.look(DEEP_SPACE_NYX); r.look(DEEP_SPACE_NYX)   # back out in the open: the zone is known now
    assert t.screen_space["sys"] == "nyx"


def test_a_place_from_game_log_carries_its_age_and_a_screen_place_does_not():
    r, t = reader(True)
    now = [1000.0]
    t.clock = lambda: now[0]
    t.system, t.body, t._body_by = "stanton", "stanton/hurston", "name"
    assert t.snapshot()["age_s"] == 0
    now[0] += 3600
    snap = t.snapshot()
    assert snap["place_id"] == "stanton/hurston" and snap["age_s"] == 3600
    r.look(OPEN_SPACE); r.look(OPEN_SPACE)
    snap = t.snapshot()
    assert snap["source"] == "screen" and "age_s" not in snap


# ---- 0.9.3: an unknown name on the location line still says which system (seen in Nyx, 2026-11-28)

NYX_GAS_CLOUD = """Zone: AEGS_Idris_m_960434414469 Pos: -1.91m -11.22m 21.06m
Zone: tsg_gascloud_005 Pos: 120.5km -33.1km 2.2km
Zone: SolarSystem_926901610001 Pos: 27106.1000km 16034847.7000km -1300.00m
Zone: Root Pos: 27106.1000km 16034847.7000km -1300.00m
Current player location : Nyx_TSG_QVExtractionStation_005  (LZ : Nyx_TSG_QVExtractionStation_005)
No Current Planet"""


def test_a_station_the_place_list_lacks_still_places_you_in_its_system():
    r, t = reader(True)
    t.system, t.body, t._body_by = "stanton", "stanton/hurston", "name"   # what Game.log last said
    assert r.look(NYX_GAS_CLOUD) == "nyx"
    r.look(NYX_GAS_CLOUD)
    snap = t.snapshot()
    assert snap["place_id"] == "nyx" and snap["source"] == "screen"
    assert snap["space"] == {"sys": "nyx", "x": 27106.1, "y": 16034847.7, "z": -1.3}


def test_the_location_line_as_the_screen_shows_it_with_the_underscores_lost():
    r, _ = reader(True)
    assert r.look(NYX_GAS_CLOUD.replace("Nyx_TSG_QVExtractionStation_005", "Nyx•TS QVExtractionStation 005").replace("tsg_gascloud_005", "tsg_gascloud 005")) == "nyx"


JOIN_PU = "<2026-11-29T14:30:00.000Z> [Notice] <Join PU> address[1.2.3.4] port[64298] shard[pub_euw1b_13165946_330] locationId[562954248454145] [Team_GameServices]"


def test_the_share_switch_survives_a_reset_and_a_server_join():
    # Up to 0.10.0 Tracker.reset() switched "Share exact position" off. reset() runs when the
    # client finds Game.log, when the game starts a new one and at every <Join PU>, so the
    # position stopped being sent at the first server join while the window still said "shared".
    r, t = reader(True)
    t.reset()
    assert t.share_position is True
    t.feed(JOIN_PU)
    assert t.share_position is True and t.shard == "pub_euw1b_13165946_330"
    r.look(ON_FOOT); r.look(ON_FOOT)
    assert t.snapshot()["pos"]["body"] == "stanton/crusader/cellin"
    assert r.report()["sending"] is True

    r2, t2 = reader(False)
    t2.reset(); t2.feed(JOIN_PU)
    r2.look(ON_FOOT); r2.look(ON_FOOT)
    assert "pos" not in t2.snapshot()                # off stays off
    assert r2.report()["sending"] is False


# A PTU 5.0 screen on Nyx I, 2026-11-29: the game ran windowed at the screen's own size, so
# the last character of every line of the block lay outside the screen. {u} is what was left
# of the last "km", {m} of the last "m". Session and server lines are not kept here.
CUT_AT_EDGE = """Zone: TMBL_Cyclone_883357600144 Pos: -0.45m 0.47m 0.77{m}
Zone: nyx1 Pos: -461.2609km -888.8961km 25.6973{u}
Zone: SolarSystem_881311687118 Pos: 6468576.1063km -3793776.9664km 25.6973{u}
Zone: Root Pos: 6468576.1063km -3793776.9664km 25.6973{u}
Planet:nyx1  (Load Complete
CamPos Planet Zone: -461260.883950 -888896.105346 25697.27669
Radius: 1000000.000000 ElevationUnderCam: 1775.375000 Altitude 2.16477
XYPos: -518914.275546 28909.202136 Page: 3 (-Y"""


@pytest.mark.parametrize("u, m", [("km", "m"), ("kn", "n"), ("k", ""), ("kr", ""), ("k|", "r"), ("", ""), ("kI", "I")])
def test_a_unit_cut_off_at_the_screen_edge_is_worked_out_from_the_decimals(u, m):
    text = CUT_AT_EDGE.format(u=u, m=m)
    p = position.body_position(text, PLACES)
    assert p and p["body"] == "nyx/nyx-i"
    assert p["lat"] == pytest.approx(1.47, abs=0.002) and p["lon"] == pytest.approx(-117.425, abs=0.002)
    assert p["alt"] == pytest.approx(1778, abs=3) and p["checked"] == ["distance", "side"]
    s = position.system_position(text)
    assert s and (s["x"], s["y"], s["z"]) == (6468576.1, -3793777.0, 25.7) and s["checked"] == ["root"]
    assert position.cut_at_edge(text) is (u not in ("km", "kn"))
    # the vehicle's own line: two decimals, so metres
    assert position.zone_positions(text)[0] == ("TMBL_Cyclone_883357600144", (-0.45, 0.47, 0.77))


def test_a_cut_line_that_lost_a_digit_too_is_still_no_position():
    for left in ("25.697", "25.69", "25.", "25", "25.69731"):
        text = CUT_AT_EDGE.replace("25.6973{u}", left).format(m="m")
        assert position.body_position(text, PLACES) is None
        assert position.system_position(text) is None
    # a whole line is never touched by the rule for cut ones
    whole = CUT_AT_EDGE.format(u="km", m="m")
    assert position.cut_at_edge(whole) is False
    assert position.cut_at_edge(ON_FOOT) is False


def test_the_window_is_told_when_the_text_is_cut_at_the_edge():
    r, t = reader(True)
    r.look(CUT_AT_EDGE.format(u="k", m=""))
    assert r.last["cut"] is True and r.last["place"] == "nyx/nyx-i"
    r.look(CUT_AT_EDGE.format(u="kr", m=""))
    snap = t.snapshot()
    assert snap["pos"]["body"] == "nyx/nyx-i" and snap["space"]["sys"] == "nyx"
    assert snap["ship"] == "TMBL_Cyclone_883357600144"
    r.look(ON_FOOT)
    assert r.last["cut"] is False


# Near the plane through the body's middle the last number is small and written in metres.
# With its unit cut off it has two decimals, and so has a kilometre number that lost two
# digits as well: only the camera's line, or a four-decimal number elsewhere in the block,
# tells them apart.
LOW_Z = """Zone: nyx1 Pos: -461.2609km -889.2670km 512.33
Zone: SolarSystem_881311687118 Pos: 6468576.1063km -3793776.9664km 512.33
Zone: Root Pos: 6468576.1063km -3793776.9664km 512.33
{cam}Radius: 1000000.000000 ElevationUnderCam: 1775.375000 Altitude 2.16477
XYPos: -518914.275546 28909.202136 Page: 3 (-Y"""


def test_a_cut_metre_number_counts_only_when_something_confirms_it():
    cam = "CamPos Planet Zone: -461260.883950 -889267.012346 512.3312\n"
    p = position.body_position(LOW_Z.format(cam=cam), PLACES)
    assert p and p["body"] == "nyx/nyx-i" and p["lat"] == pytest.approx(0.029, abs=0.002)
    # no camera line and no four-decimal number in the block: it could be 512 km cut short
    assert position.body_position(LOW_Z.format(cam=""), PLACES) is None
    assert position.system_position(LOW_Z.format(cam=cam)) is None
    # the camera's line says something else: the guess is wrong
    wrong = "CamPos Planet Zone: -461260.883950 -889267.012346 512331.2\n"
    assert position.body_position(LOW_Z.format(cam=wrong), PLACES) is None
    assert position.cam_position(cam) == (-461260.88395, -889267.012346, 512.3312)


# A PTU 5.0 screen at the Castra jump point in Nyx, 2026-11-29 (the lines position.py reads).
AT_CASTRA = """Zone: AEGS_Gladius_879522643281 Pos: -0.00m 8.31m 0.30m
Zone: jumppoint_nyx_castra Pos: 5164.26m 33.8278km -29.4051km
Zone: SolarSystem_881311687118 Pos: -13499930.4862km -23382681.3101km -29.4051km
Zone: Root Pos: -13499930.4862km -23382681.3101km -29.4051km"""


def test_a_number_read_in_two_pieces_is_no_position():
    # 7Net got y = 170 km for a member at y = -23 382 702 km: the reader had split the number,
    # its tail alone was taken, and the Root line, misread the same way, agreed.
    s = position.system_position(AT_CASTRA)
    assert s and (s["x"], s["y"], s["z"]) == (-13499930.5, -23382681.3, -29.4)
    for broken in ("-23382 170.3101km", "-23382l70.3101km", "-233826B1.3101km", "- 2338268 1.3101km"):
        text = AT_CASTRA.replace("-23382681.3101km", broken)
        assert position.system_position(text) is None, broken
        assert [n for n, _ in position.zone_positions(text)] == ["AEGS_Gladius_879522643281", "jumppoint_nyx_castra"]
    # stray marks the reader adds between the numbers are not digits and do no harm
    assert position.system_position(AT_CASTRA.replace("km -29.4051km", "km | -29.4051km"))


def test_a_number_with_the_wrong_count_of_decimals_is_no_position():
    for broken in ("-23382681.310km", "-23382681.31012km", "-23382681km", "-23382681.3101m"):
        assert position.system_position(AT_CASTRA.replace("-23382681.3101km", broken)) is None, broken
    assert position.zone_positions("Zone: X_1 Pos: 1.00m -2.00m -3.00m") == [("X_1", (1.0, -2.0, -3.0))]
    assert position.zone_positions("Zone: X_1 Pos: 1.0m -2.00m -3.00m") == []


def test_the_camera_line_must_agree_with_the_planets_line_when_it_checks_out():
    whole = CUT_AT_EDGE.format(u="km", m="m")
    assert position.body_position(whole, PLACES)["body"] == "nyx/nyx-i"
    # The planet's line misread in a way that keeps its distance from the middle (two numbers
    # swapped places): only the camera's line shows it.
    swapped = whole.replace("-461.2609km -888.8961km", "-888.8961km -461.2609km")
    assert position.body_position(swapped, PLACES) is None
    # A camera line that was misread itself says nothing: the planet's line stands.
    bad_cam = whole.replace("-461260.883950", "-46126.883950")
    assert position.body_position(bad_cam, PLACES)["lat"] == pytest.approx(1.47, abs=0.002)
    no_cam = "\n".join(x for x in swapped.splitlines() if "CamPos" not in x)
    assert position.body_position(no_cam, PLACES) is not None       # without the camera's line there is nothing to hold it against


def test_a_position_must_be_reachable_from_the_last_one_that_counted():
    r, t = reader(True)
    now = [1000.0]
    import sevenhills_link.screen as screen_mod
    real = screen_mod.time.time
    screen_mod.time.time = lambda: now[0]
    try:
        r.look(AT_CASTRA); now[0] += 2; r.look(AT_CASTRA)
        assert t.screen_space and t.screen_space["y"] == -23382681.3
        # The same misreading twice in a row, 23 million km away: it agrees with itself, and is not believed.
        far = AT_CASTRA.replace("-23382681.3101km", "-170.3101km")
        now[0] += 2; r.look(far); now[0] += 2; r.look(far)
        assert t.screen_space["y"] == -23382681.3
        # Back at the right reading it goes on.
        now[0] += 2; r.look(AT_CASTRA); now[0] += 2; r.look(AT_CASTRA.replace("-29.4051km", "-29.9051km"))
        assert t.screen_space["z"] == -29.9
        # A quantum jump: far away, but after a time in which it can be flown.
        now[0] += 120
        jumped = AT_CASTRA.replace("-23382681.3101km", "-3382681.3101km")
        r.look(jumped); now[0] += 2; r.look(jumped)
        assert t.screen_space["y"] == -3382681.3
    finally:
        screen_mod.time.time = real


def test_a_hop_round_the_planet_counts_after_four_looks(monkeypatch):
    """0.63.2: a quantum jump to the other side of Nyx I, seen in the game: the place was read right
    in every look and refused for eight minutes, since nobody flies that far in that time."""
    import sevenhills_link.screen as screen_mod
    now = [1000.0]
    monkeypatch.setattr(screen_mod.time, "time", lambda: now[0])
    here = {"body": "nyx/nyx-i", "radius": 1000000.0, "alt": 7700, "checked": ["distance"]}
    places = {"north": {**here, "lat": 20.1405, "lon": 165.44093}, "south": {**here, "lat": -53.1706, "lon": 79.47489},
              "west": {**here, "lat": 5.0, "lon": -100.0}}
    for p in places.values():
        p["exact"] = (p["lat"], p["lon"])
    monkeypatch.setattr(screen_mod.position, "body_position", lambda text, _places: dict(places[text]) if text else None)
    r, t = reader(True)

    def look(what):
        now[0] += 2
        r._look_position(what, now[0])
        return t.screen_pos and t.screen_pos["lat"]

    assert [look("north"), look("north")] == [None, 20.1405]
    now[0] += 34
    assert [look("south") for _ in range(4)] == [20.1405, 20.1405, 20.1405, -53.1706]
    # Two or three looks misread the same way are not believed, and do not add up.
    assert [look(w) for w in ("west", "west", "west", "south", "west", "west", "west")][-1] == -53.1706
    # Nor does a look between them that reads nothing start it over.
    now[0] += 60
    assert [look(w) for w in ("north", "north", None, "north", "north")][-1] == 20.1405


def test_the_place_in_space_counts_when_the_systems_number_is_read_differently():
    """0.63.2: "SolarSystem 990393156068" in one look and "996393156068" in the next."""
    import re
    r, t = reader(True)
    name = re.search(r"SolarSystem_(\d+)", AT_CASTRA).group(1)
    other = AT_CASTRA.replace(name, name[:2] + "6" + name[3:])
    pid = "stanton/hurston"
    now = 1000.0
    for text in (AT_CASTRA, other):
        now += 2
        r._look_space(text, now, pid, sure=True)
    assert t.screen_space
    r, t = reader(True)
    for text in (AT_CASTRA, other):      # the OCR's own numbers: as strict as before
        now += 2
        r._look_space(text, now, pid)
    assert not t.screen_space


def test_height_above_the_ground():
    """0.34.1: the screen's Altitude goes with the position as "agl", for 7Net's 3D view of a place."""
    p = position.body_position(ON_FOOT, PLACES)
    assert p["agl"] == 1.7
    r, t = reader(True)
    r.look(ON_FOOT); r.look(ON_FOOT)
    assert r.position["agl"] == 1.7
