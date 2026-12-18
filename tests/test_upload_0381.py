"""0.38.1: the upload no longer fires on every frame, the 5.0 fields follow the share level,
a new passphrase replaces one set by hand, and the game can be set back to this PC only."""

from sevenhills_link import gamecfg
from sevenhills_link.core import comparable, for_upload


def frame(seq=1, clock="1797600000000", fps=87.0):
    return {
        "header": {"sequence": seq, "game_time_unix_ms": clock},
        "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "uec_balance": 123, "operator_mode": "ACTOR_OPERATOR_MODE_FLIGHT",
                            "location": {"hierarchy": [{"id": "NyxSolarSystem"}]}, "tracked_contract": {"revision": 1},
                            "crime_stat": 2, "player_name": "Someone"},
                  "vitals": {"pressure": 1.0, "oxygen": {"current": 100, "max": 100}}},
        "vehicle": {"state": {"name": "s", "quantum_travel": {"state": "QUANTUM_TRAVEL_STATE_IDLE"}}},
        "game": {"state": "GAME_STATE_IN_GAME", "debug": {"fps": fps, "shard_id": "x"}},
    }


def test_a_new_header_or_debug_number_is_not_a_change():
    for mode in ("online", "full"):
        a = for_upload(frame(1, "1797600000000", 87.0), mode)
        b = for_upload(frame(2, "1797600000050", 91.5), mode)
        assert comparable(a) == comparable(b)
        assert b["header"]["sequence"] == 2                      # the header still goes up
    changed = frame(3)
    changed["actor"]["vitals"]["pressure"] = 0.0
    assert comparable(for_upload(changed, "full")) != comparable(for_upload(frame(1), "full"))
    assert comparable(None) == ""


def test_online_only_sends_none_of_the_new_fields():
    out = for_upload(frame(), "online", place=True)
    st = out["actor"]["state"]
    assert set(st) == {"locomotion", "operator_mode"}
    # What 7Net already reads for the member's own pages goes as before.
    assert out["vehicle"]["state"]["quantum_travel"] and out["game"]["debug"]["fps"] == 87.0
    assert out["actor"]["vitals"]["pressure"] == 1.0             # as before: 7Net decides who sees vitals


def test_full_sends_contract_and_crime_stat():
    out = for_upload(frame(), "full", place=False)
    st = out["actor"]["state"]
    assert set(st) == {"locomotion", "operator_mode", "tracked_contract", "crime_stat"}
    assert "location" in for_upload(frame(), "full", place=True)["actor"]["state"]   # the place: only with the map's own setting
    assert "player_name" not in for_upload(frame(), "full", place=True)["actor"]["state"]


def test_the_frame_itself_is_not_changed():
    f = frame()
    for_upload(f, "online")
    assert "uec_balance" in f["actor"]["state"] and "location" in f["actor"]["state"]


def test_this_pc_only(tmp_path):
    cfg = tmp_path / "user.cfg"
    cfg.write_text("grpc.client.server.enabled = 1\ngrpc.client.server.external = 1\nr_displayinfo = 3\n", encoding="utf-8")
    assert gamecfg.external_on(cfg) is True
    assert gamecfg.set_local_only(cfg) is True
    text = cfg.read_text(encoding="utf-8")
    assert "grpc.client.server.external = 0" in text and "r_displayinfo = 3" in text and gamecfg.external_on(cfg) is False
    assert gamecfg.set_local_only(cfg) is False                  # nothing to do the second time
    plain = tmp_path / "other.cfg"
    plain.write_text("grpc.client.server.enabled = 1\n", encoding="utf-8")
    assert gamecfg.external_on(plain) is False and gamecfg.set_local_only(plain) is False
    assert plain.read_text(encoding="utf-8") == "grpc.client.server.enabled = 1\n"


def test_a_hand_set_passphrase_is_replaced(tmp_path):
    cfg = tmp_path / "user.cfg"
    cfg.write_text("server.game.telemetry.enabled = 1\nserver.game.telemetry.passphrase = set-by-hand\n", encoding="utf-8")
    assert gamecfg.set_passphrase(cfg, "7hl" + "a" * 32) is True
    assert gamecfg.passphrase_in(cfg) == "7hl" + "a" * 32
    assert cfg.read_text(encoding="utf-8").count("passphrase") == 1
