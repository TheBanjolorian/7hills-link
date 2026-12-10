"""The status pills (pills.py): one list for the main window and the Edge page."""

from sevenhills_link import edgewin
from sevenhills_link.pills import pills

from test_edgewin import FakeCore


def colours(s):
    return {p["name"]: p["color"] for p in pills(s)}


def test_game_not_running_is_not_three_red():
    # Linked, uploads arrive, the game is found but not running: nothing is broken.
    c = colours({"game_found": True, "cfg_ok": True, "linked": True, "last_upload_ago": 3.0})
    assert c == {"Game": "g", "7Net": "g", "Telemetry": "x"}


def test_telemetry_colours():
    base = {"game_found": True, "cfg_ok": True, "linked": True, "last_upload_ago": 1.0}
    assert colours({**base, "game_connected": True})["Telemetry"] == "g"
    assert colours({**base, "passphrase": {"state": "needed"}})["Telemetry"] == "y"
    assert colours({**base, "place_only": True})["Telemetry"] == "r"
    assert colours({**base, "cfg_ok": False})["Telemetry"] == "r"
    assert colours({**base, "env_ok": False})["Telemetry"] == "r"
    assert colours({"game_found": False})["Telemetry"] == "x"


def test_7net_colours():
    assert colours({"linked": False})["7Net"] == "y"
    assert colours({"linked": True})["7Net"] == "y"                      # nothing sent yet
    assert colours({"linked": True, "last_upload_ago": 2, "upload_error": "HTTP 500"})["7Net"] == "r"
    assert colours({"game_found": False})["Game"] == "y"


def test_stream_deck_and_voice_only_while_on():
    assert [p["name"] for p in pills({})] == ["Game", "7Net", "Telemetry"]
    c = colours({"deck": {"on": True, "clients": []}, "voice": {"on": True, "running": True, "nets": [{"state": "waiting"}]}})
    assert c["Stream Deck"] == "x" and c["Voice"] == "y"
    c = colours({"deck": {"on": True, "clients": [{"name": "Deck"}]}, "voice": {"on": True, "running": True, "nets": [{"state": "connected"}]}})
    assert c["Stream Deck"] == "g" and c["Voice"] == "g"
    assert "Voice" not in colours({"voice": {"on": True, "running": False}})


def test_edge_gets_the_same_pills():
    core = FakeCore()
    core.pills = lambda: [{"name": "Game", "color": "g"}]
    a = edgewin.EdgeApi(core, lambda: "https://www.7hills.space/edge")
    assert a.edge_status()["pills"] == [{"name": "Game", "color": "g"}]
    # A core without pills (or one that fails): the page keeps its own dots.
    assert edgewin.EdgeApi(FakeCore(), lambda: "https://www.7hills.space/edge").edge_status()["pills"] is None
