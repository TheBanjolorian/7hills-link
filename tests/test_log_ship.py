"""The ship from Game.log (0.42.0): the player's own navigation names it, leaving the pilot seat
names it too, and nothing in the log says when someone sits down. Lines copied from a LIVE
4.10 session on 2026-12-20 (Idris-M at Castra), times kept."""

from datetime import datetime, timezone

from sevenhills_link.location import LOG_SHIP_KEEP_S, Places, Tracker

PLACES = Places.load()
SHIP = "AEGS_Idris_M_1010460158846"


def L(t: str, rest: str) -> str:
    return f"<2026-12-20T{t}Z> {rest}"


def at(t: str) -> float:
    return datetime.fromisoformat(f"2026-12-20T{t}+00:00").timestamp()


JOIN = L("19:50:00.000", "[Notice] <Join PU> address[1.2.3.4] port[64298] shard[pub_euw1b_13436512_110] locationId[562954248454145] [Team_GameServices]")
# A place first (Orison, as in test_location.py): the snapshot is None until there is one.
LAND = "\n".join([
    L("19:50:01.000", "[Notice] <Planet CPU Maps Loaded> Planet 'OOC_Stanton_2_Crusader' (entity 1) CPU maps: x [Team_PlanetTech][Planet]"),
    L("19:50:02.000", "[Notice] <ATC_Reset_VehiclesBeingStoredCleared> ATC 'ATC_DataManager_Port_Lawful-Orison' [878129606879] clearing 0 entries [Team_MissionFeatures][ATC]"),
    L("19:50:05.000", "[Notice] <Update Inventory Location> Player [X] is changing location. Landing [0] -> [1105811199]. Location [0] -> [1105811199]. Pending [0] "),
])
FUEL = L("19:55:49.510", f"[Notice] <Player Requested Fuel to Quantum Target - Server Routing> [ItemNavigation][CL][39420] | NOT AUTH | {SHIP}[1010460158846]|CSCItemNavigation::OnPlayerRequestFuelToQuantumTarget|Player has requested fuel calculation to destination 990515266145 [Team_CGP4][QuantumTravel]")
SELECT = L("19:57:14.827", f"[Notice] <Player Selected Quantum Target - Local> [ItemNavigation][CL][39420] | NOT AUTH | {SHIP}[1010460158846]|CSCItemNavigation::OnPlayerSelectedQuantumTarget|Player has selected point 989745618176 as their destination, routing locally [Team_CGP4][QuantumTravel]")
ROUTE_DATA = L("20:01:25.193", "[Notice] <Failed to get starmap route data!> [ItemNavigation][CL][39420] | NOT AUTH | ANVL_Carrack_900000000001[900000000001]|CSCItemNavigation::GetStarmapRouteSegmentData|No Route loaded! [Team_CGP4][QuantumTravel]")
CLEAR = L("21:06:52.737", f"[Notice] <Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node [204710975110] releasing control token for '{SHIP}' [1010460158846] [Team_CGP4][Vehicle]")
INVENTORY = L("21:20:00.000", "[Notice] <RequestLocationInventory> Player[TheBanjolorian] requested inventory for Location[RR_CRU_LEO] [Team_CoreGameplayFeatures][Inventory]")


def run(lines, now: str):
    t = Tracker(PLACES)
    for block in lines:
        for line in block.split("\n"):
            t.feed(line)
    t.clock = lambda: at(now)      # after the lines: a <Join PU> resets the tracker, clock included
    return t


def test_own_navigation_names_the_ship():
    snap = run([JOIN, LAND, FUEL], "19:56:00").snapshot()
    assert snap and snap["ship"] == SHIP and snap["ship_src"] == "log"


def test_route_data_about_another_ship_does_not_count():
    snap = run([JOIN, LAND, ROUTE_DATA], "20:02:00").snapshot()
    assert snap and "ship" not in snap


def test_leaving_the_pilot_seat_keeps_the_ship():
    t = run([JOIN, LAND, SELECT, CLEAR], "21:07:00")
    assert t.log_ship and t.log_ship["pilot_left"] is True
    assert t.snapshot()["ship"] == SHIP


def test_clear_driver_alone_names_the_ship():
    # A pilot who never touched the star map shows up when he gets up.
    assert run([JOIN, LAND, CLEAR], "21:07:00").snapshot()["ship"] == SHIP


def test_forgotten_after_a_while_and_at_an_inventory_and_a_new_server():
    t = run([JOIN, LAND, FUEL], "19:55:49")
    t.clock = lambda: at("19:55:49.510") + LOG_SHIP_KEEP_S + 1
    assert "ship" not in (t.snapshot() or {})
    assert run([JOIN, LAND, CLEAR, INVENTORY], "21:21:00").log_ship is None
    assert run([JOIN, LAND, CLEAR, JOIN], "21:21:00").log_ship is None


def test_the_screen_wins_over_the_log():
    t = run([JOIN, LAND, FUEL], "19:56:00")
    import time
    t.screen_ship = {"name": "ANVL_Carrack", "number": "900000000001", "at": time.time()}
    snap = t.snapshot()
    assert snap["ship_src"] == "screen"
