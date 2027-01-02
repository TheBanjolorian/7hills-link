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


def reader_with(reads):
    """A MiningReader whose ways read what `reads` says: one {way: numbers} a look."""
    r = miningread.MiningReader(None)
    asked = []

    def look(i, now):
        def read(way):
            asked.append(way)
            return reads[i].get(way, [])
        r._count(r._read_band(read), now)
        return r._rs and r._rs[0]
    return r, look, asked


def test_a_look_that_reads_nothing_does_not_start_the_rs_number_over():
    """0.63.4: the same as 0.63.1 did for the position."""
    plain = miningread.RS_WAYS[0]
    r, look, _ = reader_with([{plain: [25620]}, {}, {plain: [25620]}])
    assert [look(i, T0 + i) for i in range(3)] == [None, None, 25620]
    # Once alone is still not enough, nor two looks too far apart, nor two numbers that differ.
    r, look, _ = reader_with([{plain: [25620]}, {plain: [25620]}])
    assert look(0, T0) is None and look(1, T0 + miningread.CONFIRM_S + 1) is None
    r, look, _ = reader_with([{plain: [25620]}, {plain: [21350]}])
    assert look(0, T0) is None and look(1, T0 + 1) is None
    # A second number beside the right one does not hide it.
    r, look, _ = reader_with([{plain: [25620]}, {plain: [8540, 25620]}])
    assert look(0, T0) is None and look(1, T0 + 1) == 25620


def test_the_rs_number_is_read_another_way_when_the_first_gives_nothing():
    warm = miningread.RS_WAYS[1]
    r, look, asked = reader_with([{warm: [25620]}] * 8)
    seen = [look(i, T0 + i) for i in range(8)]
    assert seen[-1] == 25620 and seen.index(25620) <= 4
    assert miningread.RS_WAYS[r._way] == warm
    asked.clear(); look(0, T0 + 9)
    assert asked == [warm]                                    # the way that works comes first, and alone
    assert len(set(miningread.RS_WAYS)) == len(miningread.RS_WAYS)


def test_an_orange_number_stands_alone_on_snow():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from make_rs_picture import draw
    from PIL import Image
    from sevenhills_link import screen
    for backdrop in ("dark", "sky", "snow", "hud"):
        part = draw(backdrop).crop((1200, 440, 1360, 560))
        px, w, h, _ = screen._enlarge(part.tobytes("raw", "BGRX"), *part.size, 4000, 2, "warm_inv")
        img = Image.frombuffer("RGB", (w, h), px, "raw", "BGRX", 0, 1).convert("L")
        assert img.getpixel((4, 4)) == 255 and min(img.crop((80, 70, 240, 120)).getdata()) == 0
        black = sum(1 for v in img.getdata() if v < 128) / (w * h)
        assert 0.01 < black < 0.12, backdrop                  # the number and its pin, and nothing else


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


def test_with_several_active_the_card_follows_the_game_or_the_members_switch():
    """0.39.5: the contract tracked in the game decides; with none tracked the member can switch."""
    c = Contracts(clock=lambda: T0)
    for when, name in (("00:01:00", "New Defense Contract: Jonathon Deltoro Elimination"), ("00:02:00", "Seeking Experienced Combat Pilots"),
                       ("00:03:00", "New Defense Contract: Ampelio Atienza Elimination")):
        c.feed(line("2026-12-15T" + when, "Contract Accepted:  " + name + ": "))
    s = c.snapshot(now=T0)
    assert s["name"].endswith("Ampelio Atienza Elimination") and s["follows"] == "latest" and s["active"] == 3
    # The game tracks another one (the title as the telemetry stream writes it): the card shows that one.
    s = c.snapshot(now=T0, tracked="New Defense Contract: Jonathon Deltoro Elimination")
    assert s["name"].endswith("Jonathon Deltoro Elimination") and s["follows"] == "game"
    assert [o for o in s["others"]] == ["Seeking Experienced Combat Pilots", "New Defense Contract: Ampelio Atienza Elimination"]
    c.next_shown(tracked="New Defense Contract: Jonathon Deltoro Elimination")           # the game decides: the tap does nothing
    assert c.snapshot(now=T0, tracked="New Defense Contract: Jonathon Deltoro Elimination")["name"].endswith("Deltoro Elimination")
    # Nothing tracked, or something the log does not know: the tap goes round the active ones.
    seen = []
    for _ in range(4):
        c.next_shown(tracked="Some contract the log never saw")
        s = c.snapshot(now=T0, tracked="Some contract the log never saw")
        seen.append(s["name"].split(": ")[-1]); assert s["follows"] == "choice"
    assert seen == ["Jonathon Deltoro Elimination", "Seeking Experienced Combat Pilots", "Ampelio Atienza Elimination", "Jonathon Deltoro Elimination"]
    # The chosen one ends: the card shows the ending, then falls back to the latest still running.
    c.feed(line("2026-12-15T00:10:00", "Contract Complete: New Defense Contract: Jonathon Deltoro Elimination: "))
    assert c.snapshot(now=contracts._ts("<2026-12-15T00:10:01.000Z>"))["status"] == "complete"
    later = c.snapshot(now=contracts._ts("<2026-12-15T02:00:00.000Z>"))
    assert later["name"].endswith("Ampelio Atienza Elimination") and later["follows"] == "latest"


def test_one_active_contract_has_nothing_to_switch():
    c = Contracts(clock=lambda: T0)
    c.feed(line("2026-12-15T00:01:00", "Contract Accepted:  Seeking Experienced Combat Pilots: "))
    c.next_shown()
    assert c.snapshot(now=T0)["follows"] == "latest" and c._pick is None


def test_the_same_contract_under_two_spellings():
    same = contracts.same_contract
    assert same("New Defense Contract: Jonathon Deltoro Elimination", "New Defense Contract:  Jonathon Deltoro Elimination")
    assert same("Jonathon Deltoro Elimination", "New Defense Contract: Jonathon Deltoro Elimination")
    assert same("Orange Lvl. Contract: Protect Fuel Tanks [BP]", "orange lvl. contract: protect fuel tanks")
    assert not same("New Defense Contract: Ampelio Atienza Elimination", "New Defense Contract: Jonathon Deltoro Elimination")
    assert not same("Tanks", "Protect Fuel Tanks") and not same("", "x") and not same("x", None)


def test_the_tracked_title_comes_from_the_kept_details():
    from sevenhills_link import stream
    assert stream.title_of({"revision": 1, "details": {"title": " New Defense Contract: X Elimination "}}) == "New Defense Contract: X Elimination"
    assert stream.title_of({"revision": 1}) is None and stream.title_of(None) is None and stream.title_of({"details": {"title": ""}}) is None
