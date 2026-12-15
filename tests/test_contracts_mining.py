"""Edge v3 (0.34.0): the contract card from Game.log, and the mining scanner read off the screen."""

from sevenhills_link import contracts, edgewin, gamecfg, miningread
from sevenhills_link.contracts import Contracts

T0 = 1797290000.0


def line(ts: str, text: str) -> str:
    return f'<{ts}.123Z> [Notice] <SHUDEvent_OnNotification> Added notification "{text}" [12] to queue. New queue size: 1, MissionId: [00000000], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]'


def test_contract_taken_objectives_and_reward():
    c = Contracts(clock=lambda: T0)
    c.feed('<2026-12-15T00:00:00.000Z> [Notice] <Join PU> address[1.2.3.4] port[64300] shard[pub_euw1b_123] locationId[-1]')
    c.feed(line("2026-12-15T00:01:00", "Contract Accepted: <EM4>(XP +200)</EM4> <EM4>(BP)</EM4> Orange Lvl. Contract: Protect Fuel Tanks: "))
    c.feed(line("2026-12-15T00:02:00", "New Objective: Go to the outpost: "))
    c.feed(line("2026-12-15T00:05:00", "Objective Complete: Go to the outpost: "))
    c.feed(line("2026-12-15T00:05:01", "New Objective: Defend the tanks: "))
    s = c.snapshot(now=T0)
    assert s["name"] == "Orange Lvl. Contract: Protect Fuel Tanks"
    assert s["status"] == "active" and s["active"] == 1
    assert s["objectives"] == [{"text": "Go to the outpost", "state": "complete"}, {"text": "Defend the tanks", "state": "new"}]
    assert s["taken"] == "2026-12-15T00:01:00Z"
    assert c.session()["joined"] == "2026-12-15T00:00:00Z"

    c.feed(line("2026-12-15T00:20:00", "Contract Complete: Orange Lvl. Contract: Protect Fuel Tanks: "))
    c.feed(line("2026-12-15T00:20:02", "Awarded 23,500 aUEC: "))
    end = contracts._ts("<2026-12-15T00:20:00.000Z>")
    s = c.snapshot(now=end + 30)
    assert s["status"] == "complete" and s["reward"] == 23500
    # Shown for two minutes, then nothing is running.
    assert c.snapshot(now=end + contracts.SHOW_ENDED_S + 1) is None


def test_two_contracts_and_a_new_log():
    c = Contracts()
    c.feed(line("2026-12-15T01:00:00", "Contract Accepted: Bounty: Wanted Criminal: "))
    c.feed(line("2026-12-15T01:01:00", "Contract Accepted: Orange Lvl. Contract: Protect Fuel Tanks: "))
    c.feed(line("2026-12-15T01:02:00", "New Objective: Defend the tanks: "))
    now = contracts._ts("<2026-12-15T01:03:00.000Z>")
    s = c.snapshot(now=now)
    assert s["name"].endswith("Protect Fuel Tanks") and s["active"] == 2 and s["others"] == ["Bounty: Wanted Criminal"]
    c.on_new_log()
    assert c.snapshot(now=now) is None


def test_rs_values_need_a_real_signature():
    # 25 620 = 6 × Iron (4 270), read with a comma, a space or a point for the thousands.
    assert miningread.rs_values("25,620\n140 160 180 200", [4270, 4240]) == [25620]
    assert miningread.rs_values("25 620", [4270]) == [25620]
    assert miningread.rs_values("25.620", [4270]) == [25620]
    # A heading or a distance is not a signature × rocks.
    assert miningread.rs_values("166 5.0km 2.41", [4270]) == []
    # Without signatures: any whole number from 1 000 to 200 000.
    assert miningread.rs_values("21 200", None) == [21200]


def test_scan_panel_game_words_and_starstrings():
    game = "MASS 18,135\nRESISTANCE 25%\nINSTABILITY 1.24\nCOMPOSITION\nIRON (ORE) 11.63% 874\nIRON (ORE) 55.40% 325\nINERT MATERIALS 32.97%"
    p = miningread.read_panel(game)
    assert p["mass"] == 18135 and p["resistance"] == 25 and p["instability"] == 1.24
    assert p["composition"][0] == {"name": "Iron", "pct": 11.63, "quality": 874}
    assert [x["name"] for x in p["composition"]] == ["Iron", "Iron", "Inert Materials"]
    short = "Type: Iron (RS 4270)\nMass: 18135\nRes: 25%\nInst: 1.24\nComp.\nIron: 11.63%"
    q = miningread.read_panel(short)
    assert q["mass"] == 18135 and q["composition"] == [{"name": "Iron", "pct": 11.63, "quality": None}]
    assert miningread.read_panel("SCM 49 M/S\nNO TARGET") is None


def test_operator_mode_and_band():
    assert miningread.operator_mode({"actor_state": {"operator_mode": "OPERATOR_MODE_SCANNING"}}) == "scanning"
    assert miningread.operator_mode({"vehicle": {}}) is None
    l, t, r, b = miningread.band((0, 0, 2560, 1440))
    assert l < 1290 < r and t < 488 < b      # where the RS number sat on the 2026-12-15 screenshot


def test_new_flight_buttons_are_allowed_and_known_to_the_game():
    for a in ("v_ifcs_vector_decoupling_toggle", "v_invoke_ping", "v_power_toggle_shields", "v_set_mining_mode",
              "v_enter_remote_turret_3", "v_toggle_docking_request"):
        assert a in edgewin.ALLOWED_ACTIONS
    assert "v_self_destruct" not in edgewin.ALLOWED_ACTIONS and "v_eject" not in edgewin.ALLOWED_ACTIONS
    assert set(edgewin.KEY_BUTTONS) == {"speed_limiter", "grav_comp", "gimbal", "fire_mode"}


def test_debug_line_is_optional(tmp_path):
    cfg = tmp_path / "user.cfg"
    cfg.write_text("grpc.client.server.enabled = 1\nserver.game.telemetry.enabled = 1\ngrpc.client.server.port = 50051\n")
    assert gamecfg.missing(cfg) == {}
    assert gamecfg.apply(cfg) is False
    assert gamecfg.apply(cfg, debug_info=True) is True
    assert gamecfg.read_cfg(cfg)[gamecfg.DEBUG_KEY] == "1"
    assert gamecfg.apply(cfg, debug_info=True) is False
