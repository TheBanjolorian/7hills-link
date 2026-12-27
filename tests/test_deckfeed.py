"""The Stream Deck feed (deckfeed.py): who may read it, what it streams, the ship view."""

import http.client
import json
import threading
import time
from pathlib import Path

from sevenhills_link import deckfeed, gamecfg


class FakeStream:
    connected = True
    port = 50051

    def __init__(self):
        self.frame = {"vehicle": {"state": {"class_name": "AEGS_Idris_P"}}, "actor": {"state": {"uec_balance": 123}}}

    def peek(self):
        return self.frame


class FakePrefs:
    def __init__(self):
        self.v = {"ship_actions": True}

    def get(self, k):
        return self.v.get(k)


class FakeCore:
    def __init__(self):
        self.stream = FakeStream()
        self.channel = "PTU"
        self.linked = True
        self.last_upload = time.time()
        self.upload_error = None
        self.place_only = False
        self.prefs = FakePrefs()
        self.member = {"handle": "TheBanjolorian"}
        self.token = "7hl_test"
        self.tracker = FakeTracker()


class FakeTracker:
    def snapshot(self):
        return {"place_id": "nyx1", "pos": {"body": "nyx1", "lat": 12.5, "lon": -40.25, "alt": 1.2, "hdg": 73, "r": 1100}, "shard": "x"}


VIEW = {
    "party": {"id": "p1", "name": "Nightfall", "share_vitals": True},
    "my_ship_id": "AEGS_Idris_P_1",
    "ships": [{"vehicle_id": "AEGS_Idris_P_1", "label": "AEGS Idris P", "crew_seated": ["a", "b"], "crew_aboard": ["me"], "stations": []}],
}


def _feed(tmp_path: Path, view=VIEW, calls=None):
    def get_view(token):
        if calls is not None:
            calls.append(token)
        return view
    f = deckfeed.DeckFeed(FakeCore(), folder=tmp_path, port=0, get_view=get_view)
    f.start()
    return f


def _req(feed, path="/v1/state", key=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", feed.port, timeout=5)
    h = {"Host": f"127.0.0.1:{feed.port}"}
    if key is not None:
        h["Authorization"] = "Bearer " + key
    h.update(headers or {})
    c.request("GET", path, headers=h)
    r = c.getresponse()
    return r, c


def test_writes_deck_json_with_port_and_key(tmp_path):
    f = _feed(tmp_path)
    try:
        d = json.loads((tmp_path / "deck.json").read_text())
        assert d["port"] == f.port and d["key"] == f.key and d["api"] == 1
    finally:
        f.stop()
    assert not (tmp_path / "deck.json").exists()


def test_refuses_without_key_browsers_and_other_hosts(tmp_path):
    f = _feed(tmp_path)
    try:
        assert _req(f)[0].status == 401
        assert _req(f, key="wrong")[0].status == 401
        assert _req(f, key=f.key, headers={"Origin": "https://evil.example"})[0].status == 403
        assert _req(f, key=f.key, headers={"Host": "evil.example:80"})[0].status == 403
        r, _ = _req(f, key=f.key)
        assert r.status == 200
        state = json.loads(r.read())
        assert state["status"]["channel"] == "PTU" and state["status"]["ship_actions"] is True
        assert "uec_balance" not in json.dumps(state["frame"])
    finally:
        f.stop()


def test_stream_sends_hello_status_frame_and_view(tmp_path):
    calls = []
    f = _feed(tmp_path, calls=calls)
    try:
        r, c = _req(f, "/v1/stream", key=f.key, headers={"User-Agent": "7HillsDeck/0.2.0"})
        assert r.status == 200 and r.getheader("Content-Type") == "text/event-stream"
        seen, buf, end = {}, b"", time.time() + 5
        # The first view event is null (nothing fetched yet); wait for the fetched one.
        while time.time() < end and not ({"hello", "status", "frame"} <= set(seen) and seen.get("view")):
            buf += r.fp.read1(65536) if hasattr(r.fp, "read1") else r.read(1)
            while b"\n\n" in buf:
                block, buf = buf.split(b"\n\n", 1)
                lines = dict(line.split(": ", 1) for line in block.decode().splitlines() if ": " in line)
                if "event" in lines:
                    seen[lines["event"]] = json.loads(lines["data"])
        assert seen["hello"]["api"] == 1
        assert seen["frame"]["vehicle"]["state"]["class_name"] == "AEGS_Idris_P"
        assert seen["view"]["party"]["name"] == "Nightfall"
        assert calls and calls[0] == "7hl_test"
        st = f.status()
        assert st["clients"][0]["name"] == "7HillsDeck/0.2.0"
        assert st["ship"] == "AEGS Idris P" and st["aboard"] == 3 and st["party"] == "Nightfall"
        c.close()
    finally:
        f.stop()


def test_new_key_cuts_off_old_streams(tmp_path):
    f = _feed(tmp_path)
    try:
        old = f.key
        f.new_key()
        assert f.key != old
        assert _req(f, key=old)[0].status == 401
        assert json.loads((tmp_path / "deck.json").read_text())["key"] == f.key
    finally:
        f.stop()


def test_no_view_requests_without_a_plugin(tmp_path):
    calls = []
    f = _feed(tmp_path, calls=calls)
    try:
        time.sleep(1.3)
        assert calls == []
    finally:
        f.stop()


def test_ship_actions_line(tmp_path):
    cfg = tmp_path / "user.cfg"
    cfg.write_text("server.game.telemetry.enabled = 1\n")
    assert gamecfg.actions_on(cfg) is False
    assert gamecfg.set_actions(cfg, False) is False, "off and absent: nothing to write"
    assert gamecfg.set_actions(cfg, True) is True
    assert gamecfg.actions_on(cfg) is True
    assert "server.game.telemetry.enabled = 1" in cfg.read_text()
    assert gamecfg.set_actions(cfg, True) is False
    assert gamecfg.set_actions(cfg, False) is True
    assert gamecfg.actions_on(cfg) is False
    assert gamecfg.missing(cfg) == {k: v for k, v in gamecfg.WANTED.items() if k != "server.game.telemetry.enabled"}


def test_window_mode_buttons_all_have_a_mode():
    """0.12.0 hung on "Starting…": the Stream Deck boxes had class "mode", and the window's
    start code reads data-mode from every .mode element. Only the sharing buttons may use it."""
    import re
    html = (Path(__file__).parent.parent / "src" / "sevenhills_link" / "ui" / "index.html").read_text(encoding="utf-8")
    tags = re.findall(r'<[^>]*class="mode[ "][^>]*>', html)
    assert tags and all("data-mode=" in t for t in tags), [t for t in tags if "data-mode=" not in t]


def test_state_carries_where_for_waypoints_only_place_and_position(tmp_path):
    f = _feed(tmp_path)
    try:
        r, _ = _req(f, key=f.key)
        where = json.loads(r.read())["where"]
        assert where == {"place_id": "nyx1", "pos": {"body": "nyx1", "lat": 12.5, "lon": -40.25, "alt": 1.2, "hdg": 73, "r": 1100}}
    finally:
        f.stop()


class FakeVoice:
    def __init__(self):
        self.calls = []

    def deck_ptt(self, net, down):
        self.calls.append(("ptt", net, down))

    def set_option(self, key, value):
        self.calls.append((key, value))

    def set_mute(self, on, source):
        self.calls.append(("deafen", on, source))

    def toggle_mute(self, source):
        self.calls.append(("toggle", source))

    def step_voices(self, step, source):
        self.calls.append(("comms", step, source))

    def release_deck(self):
        self.calls.append(("release",))

    def deck_payload(self):
        return {"on": True, "deaf": False, "nets": [{"id": "org", "type": "org", "label": "Org"}]}


def _post(feed, path, body, key):
    c = http.client.HTTPConnection("127.0.0.1", feed.port, timeout=5)
    data = json.dumps(body).encode()
    c.request("POST", path, body=data, headers={"Host": f"127.0.0.1:{feed.port}", "Authorization": "Bearer " + key,
                                                "Content-Type": "application/json", "Content-Length": str(len(data))})
    r = c.getresponse()
    r.read()
    c.close()
    return r.status


def test_voice_keys_talk_mute_all_and_let_go_when_the_plugin_leaves(tmp_path, monkeypatch):
    monkeypatch.setattr(deckfeed, "KEEPALIVE", 0.2)       # a closed plugin is noticed at the next write
    f = _feed(tmp_path)
    voice = FakeVoice()
    f.core.voice = voice
    try:
        assert _post(f, "/v1/voice/ptt", {"net": "org", "down": True}, f.key) == 204
        assert _post(f, "/v1/voice/deafen", {"on": True}, f.key) == 204
        assert _post(f, "/v1/voice/deafen", {}, f.key) == 400
        assert _post(f, "/v1/voice/deafen", {"on": True}, "wrong") == 401
        assert _post(f, "/v1/voice/deafen", {"toggle": True}, f.key) == 204        # 0.30.0: Mute comms key
        assert _post(f, "/v1/voice/comms", {"step": 1}, f.key) == 204              # Comms +
        assert _post(f, "/v1/voice/comms", {"step": 3}, f.key) == 400
        assert voice.calls == [("ptt", "org", True), ("deafen", True, "Stream Deck"), ("toggle", "Stream Deck"), ("comms", 1, "Stream Deck")]
        assert f.snapshot()["voice"]["nets"][0]["id"] == "org"
        r, c = _req(f, "/v1/stream", key=f.key)
        assert r.status == 200
        r.fp.read1(65536) if hasattr(r.fp, "read1") else r.read(1)
        r.close()
        c.close()
        end = time.time() + 5
        while time.time() < end and ("release",) not in voice.calls:
            time.sleep(0.05)
        assert ("release",) in voice.calls
    finally:
        f.stop()


def test_game_timers_are_fetched_now_and_then_and_carry_the_clock_offset(tmp_path, monkeypatch):
    """0.26.0: the Executive Hangar timer for the plugin's TIMERS page."""
    from datetime import datetime, timezone
    calls = []

    def timers(token):
        calls.append(token)
        return {"timers": [{"key": "exec-hangar", "name": "Executive Hangar", "anchor_at": "2026-12-10T10:00:00Z", "phases": [], "status": "confirmed"}],
                "server_now": datetime.fromtimestamp(time.time() + 30, timezone.utc).isoformat().replace("+00:00", "Z")}
    monkeypatch.setattr(deckfeed.api, "get_device_timers", timers)
    f = deckfeed.DeckFeed(FakeCore(), folder=tmp_path, port=0, get_view=lambda token: {"party": None})
    assert f.timers_payload() is None and f.snapshot()["timers"] is None
    f._fetch_timers("7hl_test")
    f._fetch_timers("7hl_test")                       # not again within five minutes
    assert len(calls) == 1
    p = f.timers_payload()
    assert p["timers"][0]["key"] == "exec-hangar"
    assert 29000 <= p["clock_offset_ms"] <= 31000     # 7Net's clock is 30 s ahead of this PC's
    # 7Net cannot be reached: what we have is kept.
    f._timers_try = 0
    monkeypatch.setattr(deckfeed.api, "get_device_timers", lambda token: (_ for _ in ()).throw(deckfeed.api.ApiError(503, "down")))
    f._fetch_timers("7hl_test")
    assert f.timers_payload()["timers"][0]["key"] == "exec-hangar"


def test_the_plugin_gets_the_passphrase_the_game_took(tmp_path):
    """0.55.1: the game's own passphrase (Read the passphrase from the game) can differ from the kept one."""
    f = deckfeed.DeckFeed(FakeCore(), folder=tmp_path, port=0, get_view=lambda token: VIEW)
    core = f.core
    core.passphrase = "kept"
    assert f.status_payload()["game_passphrase"] == "kept"     # the stream has not said yet
    core.stream.secret = "from-the-game"
    assert f.status_payload()["game_passphrase"] == "from-the-game"
    core.prefs.v["ship_actions"] = False
    assert f.status_payload()["game_passphrase"] is None


def _press(feed, what, **more):
    c = http.client.HTTPConnection("127.0.0.1", feed.port, timeout=5)
    c.request("POST", "/v1/ship", body=json.dumps({"do": what, **more}).encode(),
              headers={"Host": f"127.0.0.1:{feed.port}", "Authorization": "Bearer " + feed.key, "Content-Type": "application/json"})
    r = c.getresponse()
    out = r.status, json.loads(r.read())
    c.close()
    return out


def test_ship_keys_go_to_7net_and_the_answer_is_in_the_view(tmp_path):
    """0.56.0: MARK MY SHIP and BACK TO MY SHIP."""
    f = _feed(tmp_path)
    asked = []
    ship = {"mark": {"name": "Carrack"}, "way": {"n": 1, "of": 3}}

    def ask(token, what, ship_id):
        asked.append((token, what, ship_id))
        return {"ok": True, "text": "Back to your Carrack", "ship": ship}
    f.ask_ship = ask
    f.view = dict(VIEW)
    try:
        assert _press(f, "back") == (200, {"ok": True, "text": "Back to your Carrack", "ship": ship})
        assert asked == [("7hl_test", "back", None)]
        assert f.view_payload()["my_ship"] == ship and f.view_payload()["my_ship_id"] == "AEGS_Idris_P_1"
        # Only the three presses, never removing a mark or changing a switch.
        assert _press(f, "remove")[0] == 400 and len(asked) == 1
        # NEXT SHIP picked one: its id goes with "back" alone, and nothing that is not an id.
        mark = "0f0e0d0c-1111-4222-8333-444455556666"
        assert _press(f, "back", id=mark)[0] == 200 and asked[-1] == ("7hl_test", "back", mark)
        assert _press(f, "stop", id=mark)[0] == 200 and asked[-1] == ("7hl_test", "stop", None)
        for bad in ("x", mark + "/..", 7, ""):
            assert _press(f, "back", id=bad)[0] == 400
        assert len(asked) == 3

        def no(status, message, code=None, reason=None):
            def raises(token, what, ship_id):
                raise deckfeed.api.ApiError(status, message, code, reason)
            return raises
        f.ask_ship = no(409, "Here your ship is in a hangar", "ship", "in a hangar")
        assert _press(f, "mark") == (409, {"error": "Here your ship is in a hangar", "short": "in a hangar"})
        # A 7Net without the ship keys: not the 404 that tells the plugin to ask for a newer Link.
        f.ask_ship = no(404, "Not Found")
        assert _press(f, "mark")[0] == 502
        f.ask_ship = no(401, "This PC was unlinked from 7Net. Link it again.", "unlinked", "user")
        assert _press(f, "mark") == (502, {"error": "This PC was unlinked from 7Net. Link it again.", "short": "link this PC"})
        f.ask_ship = no(0, "timed out")
        assert _press(f, "mark") == (502, {"error": "timed out", "short": "7Net not reached"})
        f.core.token = None
        assert _press(f, "mark")[1]["short"] == "link this PC"
    finally:
        f.stop()


def test_the_view_is_asked_for_more_often_on_the_way_back_to_a_ship(tmp_path, monkeypatch):
    monkeypatch.setattr(deckfeed, "VIEW_WAY", 0.05)
    calls = []
    view = {"party": None, "my_ship": {"way": None}}
    f = _feed(tmp_path, view=view, calls=calls)
    f.ask_ship = lambda token, what, ship_id: {"ok": True, "ship": {"way": {"n": 1, "of": 3}}}
    try:
        f.clients[1] = {"name": "t", "since": ""}
        end = time.time() + 5
        while time.time() < end and not calls:
            time.sleep(0.02)
        time.sleep(0.3)
        assert len(calls) == 1                         # not in a party and no way: every ten seconds
        view["my_ship"] = {"way": {"n": 1, "of": 3}}   # what 7Net answers once the way is on
        assert _press(f, "back")[0] == 200
        time.sleep(0.6)
        assert len(calls) >= 4
    finally:
        f.stop()
