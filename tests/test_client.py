from pathlib import Path

from google.protobuf import descriptor_pb2

from sevenhills_link import gamecfg, protoset
from sevenhills_link.core import _summary


def test_patch_keeps_other_lines_and_replaces_wrong_values(tmp_path: Path):
    cfg = tmp_path / "user.cfg"
    cfg.write_text("r_DisplayInfo = 0\n-- comment\nserver.game.telemetry.enabled = 0\n")
    assert set(gamecfg.missing(cfg)) == {"grpc.client.server.enabled", "grpc.client.server.port", "server.game.telemetry.enabled"}
    assert gamecfg.apply(cfg) is True
    text = cfg.read_text()
    assert "r_DisplayInfo = 0" in text and "-- comment" in text
    assert "server.game.telemetry.enabled = 1" in text and "server.game.telemetry.enabled = 0" not in text
    assert gamecfg.missing(cfg) == {}
    assert gamecfg.apply(cfg) is False


def test_player_port_is_kept(tmp_path: Path):
    cfg = tmp_path / "user.cfg"
    cfg.write_text("grpc.client.server.port = 50999\n")
    assert "grpc.client.server.port" not in gamecfg.missing(cfg)
    assert gamecfg.port_of(cfg) == 50999


def _fake_exe(tmp_path: Path) -> Path:
    types = descriptor_pb2.FileDescriptorProto(name="sc/game/telemetry/v1/types.proto", package="sc.game.telemetry.v1", syntax="proto3")
    types.message_type.add(name="VehicleFrame")
    api = descriptor_pb2.FileDescriptorProto(name="sc/game/telemetry/v1/api.proto", package="sc.game.telemetry.v1", syntax="proto3", dependency=["sc/game/telemetry/v1/types.proto"])
    api.message_type.add(name="TelemetryStreamRequest")
    r = api.message_type.add(name="TelemetryStreamResponse")
    r.field.add(name="vehicle", number=3, type=11, label=1, type_name=".sc.game.telemetry.v1.VehicleFrame")
    s = api.service.add(name="GameTelemetryService")
    s.method.add(name="TelemetryStream", input_type=".sc.game.telemetry.v1.TelemetryStreamRequest", output_type=".sc.game.telemetry.v1.TelemetryStreamResponse", server_streaming=True)
    exe = tmp_path / "StarCitizen.exe"
    # api first in the file, so the extractor has to order dependencies itself
    exe.write_bytes(b"\x00junk" * 500 + api.SerializeToString() + b"\xff\xfe" * 100 + types.SerializeToString() + b"\xff\xff\xff tail")
    return exe


def test_protoset_extracts_and_orders(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    exe = _fake_exe(tmp_path)
    fds = protoset.load(exe)
    assert [f.name for f in fds.file] == ["sc/game/telemetry/v1/types.proto", "sc/game/telemetry/v1/api.proto"]
    assert protoset.has_service(fds)
    assert any(p.name.startswith("protoset-") for p in (tmp_path / "7HillsLink").iterdir())


def test_summary():
    frame = {"actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "X"}},
             "vehicle": {"state": {"class_name": "AEGS_Idris_M", "flight": {"state": {"gear": "VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED"}},
                                   "master_mode": {"mode": "VEHICLE_MASTER_MODE_SCM"}, "power": {"powerplants": True, "engines": True}}}}
    s = _summary(frame)
    assert s["ship"] == "AEGS Idris M" and s["gear"] == "retracted" and s["mode"] == "SCM" and s["power_on"]


def test_uploads_on_change_at_most_4_per_second(tmp_path, monkeypatch):
    import threading, time
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from sevenhills_link import core as core_mod

    def beat(n):        # a value that is sent (outgoing.py), so a new one is a change
        return {"actor": {"vitals": {"heart_rate": n}}}

    class FakeStream:
        connected = True
        def __init__(self):
            self.lock = threading.Lock(); self.frame = beat(0); self.at = time.time(); self.events = []
        def pending(self, since):
            with self.lock: return self.at > since, bool(self.events)
        def peek(self):
            with self.lock: return dict(self.frame)
        def take(self):
            with self.lock:
                ev, self.events = self.events, []
                return dict(self.frame), self.at, ev
        def stop(self): pass

    sent = []
    # Nothing in this test may reach 7Net: with the fake key a real answer would be 401, the
    # client would drop the key and stop uploading (the ship view and the location sync both
    # call 7Net from their own threads).
    def offline(*a, **k):
        raise core_mod.api.ApiError(0, "offline in tests")
    monkeypatch.setattr(core_mod.api, "_call", offline)
    monkeypatch.setattr(core_mod.api, "ingest", lambda token, frame, events: sent.append((time.time(), frame, events)))
    c = core_mod.Core()
    monkeypatch.setattr(c, "scan", lambda: None)
    monkeypatch.setattr(c, "ensure_stream", lambda: None)
    monkeypatch.setattr(c, "refresh_settings", lambda force=False: None)
    c.token = "7hl_test"
    c.sharing.mode = "online"                  # 7Net has answered (0.57.0): before that no telemetry goes
    s = FakeStream(); c.stream = s
    t = threading.Thread(target=c.run, daemon=True); t.start()
    # The loop starts more than the uploads (voice, the deck feed): wait for its first upload,
    # so a slow start on the build machine does not eat into the second that is counted.
    ready = time.time() + 5
    while not sent and time.time() < ready:
        time.sleep(0.02)
    start = time.time()
    # 2 s: the frame changes 20 times a second for 1 s, then stays the same.
    end = time.time() + 1.0
    while time.time() < end:
        with s.lock: s.frame = beat(s.frame["actor"]["vitals"]["heart_rate"] + 1); s.at = time.time()
        time.sleep(0.05)
    with s.lock: s.events.append("GAME_EVENT_TYPE_ACTOR_ENTER_SEAT"); s.at = time.time()
    time.sleep(1.0)
    c.stop()
    t.join(2)       # the loop must be gone before the stand-ins above are: its last round would otherwise reach 7Net for real
    assert not t.is_alive()
    changing = [x for x in sent if start < x[0] < end + 0.01]
    assert 3 <= len(changing) <= 5, len(changing)                 # ~4 a second, not 20
    assert any("GAME_EVENT_TYPE_ACTOR_ENTER_SEAT" in e for _, _, e in sent)
    assert len([x for x in sent if x[0] > start]) <= len(changing) + 1   # unchanged frame is not resent
    gaps = [b[0] - a[0] for a, b in zip(sent, sent[1:])]
    assert min(gaps) >= 0.24


def test_prefs_survive_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from sevenhills_link import core as core_mod
    c = core_mod.Core()
    assert "sound" not in c.status()                  # the music is gone (0.30.0)
    assert c.status()["prefs"] == {"start_with_windows": True, "tray": True, "online_on_start": True, "install_declined": False,
                                  "exact_position": True, "chat_tone": True, "ai_sound": True, "blueprints": False,      # the exact position is on until the member turns it off; blueprints are off until turned on
                                  "deck_feed": True, "ship_actions": False,         # the Stream Deck feed is on (this PC only); ship actions off until turned on
                                  "blackbox": True, "gamelog": True,                # the black box is on
                                  "edge_window": True, "cockpit_settled": False, "edge_on_top": True,   # 0.48.0: Cockpit shows by itself, over the game while that is in front
                                  "game_backup": True, "game_cloud": True, "game_change": True, "game_fill": False,          # Link backs up and sends to 7Net (0.27.0)
                                  "edge_keys": True, "edge_hide_capture": True, "edge_focus_guard": True,
                                  "mining_read": True,   # Edge v2 (0.33.0)
                                  "sticks_sdl": False,   # 0.35.0: DirectInput unless the member picks SDL
                                  "edge_demo": False,    # 0.35.1: Cockpit's demo only once turned on
                                  "edge_banner": False, "kill_edge": True, "kill_float": True, "kill_live": False, "kill_settled": True, "guide_seen": False, "guide_done": False,   # 0.44.0: the banner only once turned on
                                  "off_told": False,     # 0.57.0: Off sends no telemetry, told once
                                  "assist": False, "external_ok": False, "bindings": False, "read_profile": False, "assist_helmet": False, "assist_dropout": False}   # 0.38.0: Assist presses nothing until turned on
    c.prefs.set("start_with_windows", False)          # no registry outside the packaged exe
    c2 = core_mod.Core()
    assert c2.prefs.as_dict() == {"start_with_windows": False, "tray": True, "online_on_start": True, "install_declined": False,
                                  "exact_position": True, "chat_tone": True, "ai_sound": True, "blueprints": False, "deck_feed": True, "ship_actions": False, "blackbox": True, "gamelog": True,
                                  "edge_window": True, "cockpit_settled": False, "edge_on_top": True, "game_backup": True, "game_cloud": True, "game_change": True, "game_fill": False,
                                  "edge_keys": True, "edge_hide_capture": True, "edge_focus_guard": True,
                                  "mining_read": True, "sticks_sdl": False, "edge_banner": False, "kill_edge": True, "kill_float": True, "kill_live": False, "kill_settled": True, "guide_seen": False, "guide_done": False, "edge_demo": False, "off_told": False,
                                  "assist": False, "external_ok": False, "bindings": False, "read_profile": False, "assist_helmet": False, "assist_dropout": False}


def test_kills_start_on_in_cockpit_and_a_choice_is_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    import json
    from sevenhills_link import prefs
    def kills(stored=None):
        if stored is not None:
            prefs.Prefs().path.write_text(json.dumps(stored), encoding="utf-8")
        p = prefs.Prefs()
        return p, [p.get("kill_" + k) for k in ("edge", "float", "live")]
    off = {"kill_edge": False, "kill_float": False, "kill_live": False}
    assert kills()[1] == [True, True, False]                                # new
    assert kills({"edge_keys": True})[1] == [True, True, False]             # from before 0.60
    assert kills(off)[1] == [True, True, False]                             # 0.60, never chosen
    assert kills({**off, "kill_live": True})[1] == [False, False, True]     # 0.60, chosen
    p, _ = kills(off)
    p.set("kill_edge", False); p.set("kill_float", False)
    assert kills()[1] == [False, False, False]                              # turned off now: stays off


def test_kills_pop_up_only_where_switched_on(tmp_path, monkeypatch):
    """7Net gets every kill, and is told where it may pop up. In Cockpit from the start (0.61.0)."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from sevenhills_link import core as core_mod
    c, sent, tests = core_mod.Core(), [], []
    monkeypatch.setattr(c, "token", "t")
    monkeypatch.setattr(c, "may", lambda feature: True)
    monkeypatch.setattr(core_mod.api, "send_kill", lambda token, event: sent.append(event) or {})
    monkeypatch.setattr(core_mod.api, "test_kill", lambda token, place, kind: tests.append((place, kind)))
    c._send_kill({"id": "k1", "other": "PilotTwo"})
    c.prefs.set("kill_edge", False); c._send_kill({"id": "k1", "other": "PilotTwo"})
    c.prefs.set("kill_float", False); c.prefs.set("kill_live", True); c._send_kill({"id": "k1", "other": "PilotTwo"})
    assert [e["show"] for e in sent] == [["edge", "float"], ["float"], ["live"]]
    # Only players pop up. The rest is still sent, for Follow the fight.
    c._send_kill({"id": "k2", "kind": "win", "other": None, "other_id": "204000000002"})
    c._send_kill({"id": "k3", "kind": "loss", "npc": True, "other": None, "other_id": None})
    c._send_kill({"id": "k4", "kind": "died", "npc": False, "other": None, "other_id": None})
    assert [e["show"] for e in sent[3:]] == [["live"], [], []]
    assert c.kill_test("edge") is None and c.kill_test("live") is None and c.kill_test("game")
    assert tests == [("edge", "win"), ("live", "loss")]
    c.prefs.set("gamelog", False)
    assert "Share game log events" in c.kill_test("edge") and len(tests) == 2


def test_chosen_game_path_wins(tmp_path, monkeypatch):
    from sevenhills_link import detect
    def mk(root, ch):
        exe = tmp_path / root / ch / "Bin64" / "StarCitizen.exe"
        exe.parent.mkdir(parents=True); exe.write_bytes(b"x"); return exe
    auto = detect.Install("PTU", mk("a", "PTU").parent.parent)
    picked = mk("b", "PTU")
    live = detect.Install("LIVE", mk("a", "LIVE").parent.parent)
    out = detect.apply_choices([auto, live], {"PTU": str(picked)})
    assert [i.channel for i in out] == ["LIVE", "PTU"]
    assert out[1].source == "chosen" and out[1].exe == picked
    assert detect.install_from_exe(tmp_path / "nope.exe") is None
    assert detect.apply_choices([auto], {"PTU": str(tmp_path / "gone.exe")})[0].source == "auto"


def test_install_is_windows_only(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from sevenhills_link import install
    assert install.needs_install(False) is False          # not the packaged Windows exe
    assert install.install(True, True, True, True) == "Installing works only in the packaged 7HillsLink.exe"
    assert install.install_dir() == tmp_path / "Programs" / "7HillsLink"


def test_log_writes_uncaught_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    import sys
    from sevenhills_link import log as logmod
    logmod.log.handlers.clear()
    old = sys.excepthook
    try:
        logmod.setup()
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())
        for h in logmod.log.handlers:
            h.flush()
        assert "boom" in (tmp_path / "7HillsLink" / "link.log").read_text()
    finally:
        sys.excepthook = old
        for h in list(logmod.log.handlers):
            h.close(); logmod.log.removeHandler(h)


def test_linux_single_instance_and_show_request(tmp_path, monkeypatch):
    import subprocess, sys, textwrap, time
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from sevenhills_link import instance
    assert instance.acquire() is True
    # A second process cannot take the lock while this one holds it, and can ask for the window.
    code = textwrap.dedent("""
        import sys
        from sevenhills_link import instance
        print(instance.acquire(), instance.signal_running())
    """)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env={"LOCALAPPDATA": str(tmp_path), "PYTHONPATH": "src"}).stdout.split()
    assert out == ["False", "True"]
    shown = []
    instance.listen(lambda: shown.append(1))
    instance.signal_running()
    for _ in range(20):
        if shown:
            break
        time.sleep(0.1)
    assert shown


def test_linux_autostart_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from sevenhills_link import prefs
    assert prefs.can_autostart() is True
    assert prefs.apply_startup(True) is True
    entry = (tmp_path / "autostart" / "7hills-link.desktop").read_text()
    assert "-m sevenhills_link --autostart" in entry and "PYTHONPATH=" in entry
    assert prefs.apply_startup(False) is True
    assert not (tmp_path / "autostart" / "7hills-link.desktop").exists()


def test_install_id_is_made_once_and_kept(tmp_path, monkeypatch):
    import uuid
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from sevenhills_link import api
    first = api.install_id()
    assert str(uuid.UUID(first)) == first
    assert api.install_id() == first
    (tmp_path / "7HillsLink" / "install.id").write_text("not a uuid")
    again = api.install_id()
    assert again != first and api.install_id() == again


def test_link_start_sends_the_install_id(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from sevenhills_link import api
    seen = {}
    monkeypatch.setattr(api, "_call", lambda method, path, body=None, token=None, timeout=10: seen.update(path=path, body=body) or {})
    api.start_link()
    assert seen["path"] == "/api/telemetry/link/start"
    assert seen["body"]["install_id"] == api.install_id()


def _core_with_key(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from sevenhills_link import core as core_mod
    calls = []
    monkeypatch.setattr(core_mod.api, "clear_token", lambda: calls.append("forget"))
    c = core_mod.Core()
    c.token, c.linked = "7hl_test", True
    return core_mod, c, calls


def test_unlink_tells_7net_before_forgetting_the_key(tmp_path, monkeypatch):
    core_mod, c, calls = _core_with_key(tmp_path, monkeypatch)
    monkeypatch.setattr(core_mod.api, "unlink_device", lambda token: calls.append("unlink " + token) or {"ok": True})
    c.unlink()
    assert calls == ["unlink 7hl_test", "forget"]
    assert c.token is None and not c.linked and c.link_error is None


def test_unlink_without_7net_still_forgets_and_says_so(tmp_path, monkeypatch):
    core_mod, c, calls = _core_with_key(tmp_path, monkeypatch)
    def down(token):
        raise core_mod.api.ApiError(0, "timed out")
    monkeypatch.setattr(core_mod.api, "unlink_device", down)
    c.unlink()
    assert calls == ["forget"] and c.token is None
    assert c.link_error == core_mod.UNLINK_UNCONFIRMED


def test_unlink_of_a_key_7net_already_refuses_is_quiet(tmp_path, monkeypatch):
    core_mod, c, calls = _core_with_key(tmp_path, monkeypatch)
    def refused(token):
        raise core_mod.api.ApiError(401, "Unauthorized", "unauthorized")
    monkeypatch.setattr(core_mod.api, "unlink_device", refused)
    c.unlink()
    assert calls == ["forget"] and c.link_error is None


def test_refused_key_says_why(tmp_path, monkeypatch):
    core_mod, c, calls = _core_with_key(tmp_path, monkeypatch)
    E = core_mod.api.ApiError
    def refuse(code, reason=None):
        def f(token):
            raise E(401, "refused", code, reason)
        return f
    cases = [
        (("expired",), "90 days"),
        (("unlinked", "admin"), "An admin unlinked"),
        (("unlinked", "limit"), "you can have 5"),
        (("unlinked", "user"), "This PC was unlinked on 7Net"),
        (("unauthorized",), "This PC was unlinked on 7Net"),
    ]
    for args, text in cases:
        c.token, c.linked = "7hl_test", True
        monkeypatch.setattr(core_mod.api, "get_settings", refuse(*args))
        c.refresh_settings(force=True)
        assert c.token is None and not c.linked
        assert text in c.link_error, (args, c.link_error)


def test_api_error_carries_code_and_reason(monkeypatch):
    from sevenhills_link import api
    body = b'{"error": "This PC was unlinked from 7Net. Link it again.", "code": "unlinked", "reason": "admin"}'
    monkeypatch.setattr(api, "_send", lambda method, path, data, headers, timeout, limit=None: (401, "Unauthorized", body))
    try:
        api.get_settings("7hl_test")
    except api.ApiError as e:
        assert (e.status, e.code, e.reason) == (401, "unlinked", "admin")
    else:
        raise AssertionError("expected ApiError")


def test_a_web_page_instead_of_json_is_a_network_error(monkeypatch):
    from sevenhills_link import api
    page = b"<html><body>Sign in to the hotel wifi</body></html>"
    monkeypatch.setattr(api, "_send", lambda method, path, data, headers, timeout, limit=None: (200, "OK", page))
    try:
        api._call("GET", "/api/telemetry/device/settings", token="7hl_test")
        assert False, "should raise"
    except api.ApiError as e:
        assert e.status == 0 and "web page" in e.message


def test_a_json_list_is_not_an_answer(monkeypatch):
    from sevenhills_link import api
    monkeypatch.setattr(api, "_send", lambda method, path, data, headers, timeout, limit=None: (200, "OK", b"[1, 2]"))
    try:
        api._call("GET", "/x")
        assert False, "should raise"
    except api.ApiError as e:
        assert e.status == 0


def test_a_401_that_is_not_from_7net_keeps_the_key(tmp_path, monkeypatch):
    core_mod, c, calls = _core_with_key(tmp_path, monkeypatch)
    def proxy(token):
        raise core_mod.api.ApiError(401, "Unauthorized")
    monkeypatch.setattr(core_mod.api, "get_settings", proxy)
    c.refresh_settings(force=True)
    assert c.token == "7hl_test" and calls == []
    def seven_net(token):
        raise core_mod.api.ApiError(401, "Unauthorized", "unauthorized")
    monkeypatch.setattr(core_mod.api, "get_settings", seven_net)
    c.refresh_settings(force=True)
    assert c.token is None and calls == ["forget"]


def test_blueprints_switch_is_off_until_turned_on(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from sevenhills_link import core as core_mod
    c = core_mod.Core()
    try:
        assert c.status()["blueprints"]["state"] == "off" and not c.blueprints.enabled
        c.set_blueprints(True)
        assert c.prefs.get("blueprints") and c.blueprints.enabled
        assert core_mod.Core().blueprints.enabled          # remembered across restarts
        c.set_blueprints(False)
        assert c.status()["blueprints"]["state"] == "off" and not c.prefs.get("blueprints")
    finally:
        c.stop()


def test_blueprints_are_read_from_live_only(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from sevenhills_link import core as core_mod, detect
    c = core_mod.Core()
    try:
        c.installs = [detect.Install("PTU", tmp_path / "PTU")]
        c.channel = "PTU"
        assert c._live_folder() is None
        c.installs.append(detect.Install("LIVE", tmp_path / "LIVE"))
        assert c._live_folder() == tmp_path / "LIVE"       # PTU stays the chosen channel
    finally:
        c.stop()


def _place_only_core(tmp_path, monkeypatch, running: bool, stream=None, mode="online"):
    """A linked core whose game sends no telemetry, with a place already known from Game.log."""
    import threading, time
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from sevenhills_link import core as core_mod
    sent = []
    monkeypatch.setattr(core_mod.api, "ingest", lambda token, frame, events, **kw: sent.append((frame, events, kw)))
    c = core_mod.Core()
    monkeypatch.setattr(c, "scan", lambda: None)
    monkeypatch.setattr(c, "ensure_stream", lambda: None)
    monkeypatch.setattr(c, "refresh_settings", lambda force=False: None)
    monkeypatch.setattr(c, "_game_running", lambda now: running)
    c.token, c.stream, c.sharing.mode = "7hl_test", stream, mode
    c.tracker.system = "stanton"
    t = threading.Thread(target=c.run, daemon=True); t.start()
    time.sleep(0.8)
    c.stop(); t.join(2)
    return c, sent


def test_the_place_is_sent_when_the_game_runs_without_telemetry(tmp_path, monkeypatch):
    # No stream at all: the telemetry definitions could not be read from the exe.
    c, sent = _place_only_core(tmp_path, monkeypatch, running=True)
    assert sent and c.place_only is True
    frame, events, kw = sent[0]
    assert frame is None and events == []                     # no frame is made up
    assert kw["location"]["place_id"] == "stanton" and kw["location"]["state"] is None
    assert c.status()["place_only"] is True and c.status()["game_connected"] is False
    # 0.42.0: no install found here, so no reason is known and none is sent (7Net stores "unknown").
    assert "why" not in kw and c.status()["tele_why"] is None


def test_the_reason_goes_with_the_place_only_upload(tmp_path, monkeypatch):
    from sevenhills_link import core as core_mod
    monkeypatch.setattr(core_mod.Core, "_tele_reason", lambda self, now: "launcher")
    c, sent = _place_only_core(tmp_path, monkeypatch, running=True)
    assert sent and sent[0][2].get("why") == "launcher"
    assert c.status()["tele_why"] == "launcher"


def test_a_stream_that_went_quiet_does_not_send_its_old_frame(tmp_path, monkeypatch):
    class Quiet:
        connected = False
        def pending(self, since): return True, True
        def peek(self): return {"actor": {"vitals": {"health": {"current": 1, "max": 100}}}}
        def take(self): raise AssertionError("the old frame must stay where it is")
        def stop(self): pass
    c, sent = _place_only_core(tmp_path, monkeypatch, running=True, stream=Quiet())
    assert sent and all(frame is None for frame, _, _ in sent)


def test_nothing_is_sent_when_the_game_is_closed(tmp_path, monkeypatch):
    c, sent = _place_only_core(tmp_path, monkeypatch, running=False)
    assert sent == [] and c.place_only is False


def test_game_running_is_the_chosen_channels_game(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from sevenhills_link import core as core_mod
    c = core_mod.Core()
    live, ptu = tmp_path / "StarCitizen" / "LIVE", tmp_path / "StarCitizen" / "PTU"
    live.mkdir(parents=True); ptu.mkdir(parents=True)

    class Inst:
        folder = ptu
    monkeypatch.setattr(c, "current", lambda: Inst())
    monkeypatch.setattr(core_mod.detect, "running_game_folders", lambda: [live])
    assert c._game_running(100.0) is False
    monkeypatch.setattr(core_mod.detect, "running_game_folders", lambda: [ptu])
    assert c._game_running(101.0) is False                    # read again only every few seconds
    assert c._game_running(100.0 + core_mod.RUNNING_EVERY) is True


def test_stop_ends_the_loop_without_a_last_round(tmp_path, monkeypatch):
    # stop() used to be followed by one more round: with the stand-ins of a test already
    # gone, that round asked 7Net for the settings with a made-up key, was refused, and
    # "forgot the key" in the middle of whichever test ran next.
    import threading, time
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from sevenhills_link import core as core_mod
    c = core_mod.Core()
    rounds = []
    monkeypatch.setattr(c, "scan", lambda: None)
    monkeypatch.setattr(c, "ensure_stream", lambda: None)
    monkeypatch.setattr(c, "refresh_settings", lambda force=False: rounds.append(c._stop.is_set()))
    t = threading.Thread(target=c.run, daemon=True); t.start()
    time.sleep(0.3)
    c.stop(); t.join(2)
    assert not t.is_alive()
    assert rounds and rounds[1:] and not any(rounds[1:])      # after the forced first call, never once stopped


def test_0_30_reads_an_older_app_json_without_the_music_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    import json
    from sevenhills_link import prefs
    from sevenhills_link.paths import data_dir
    (data_dir() / "app.json").write_text(json.dumps({"play_on_start": True, "music_off_021": True, "tray": False}), encoding="utf-8")   # from 0.29
    p = prefs.Prefs()
    assert p.get("tray") is False and "play_on_start" not in p.as_dict() and "music_off_021" not in p.as_dict()



# ---- Going live (0.31.0): Settings → Going live, and Do not disturb left alone

def _live_core(tmp_path, monkeypatch, status):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from sevenhills_link import api, core as core_mod
    c = core_mod.Core()
    c.token = "7hl_test"
    monkeypatch.setattr(api, "get_presence", lambda token: {"status": status})
    calls = []
    monkeypatch.setattr(c.chats, "set_presence", lambda st, dnd=None: calls.append(st) or {"ok": True})
    return c, calls


def test_going_live_puts_hidden_back_online_and_joins_voice(tmp_path, monkeypatch):
    c, calls = _live_core(tmp_path, monkeypatch, "hidden")
    c.voice.p["on_start"] = True
    c._going_live()
    assert calls == ["auto"]
    assert c.voice.p["on"] is True and c.voice.status()["auto_note"]["why"] == "start"
    assert c._live_done is True


def test_going_live_keeps_hidden_when_the_member_chose_so_and_voice_off(tmp_path, monkeypatch):
    c, calls = _live_core(tmp_path, monkeypatch, "offline")
    c.prefs.set("online_on_start", False)
    c.voice.p["on_start"] = False
    c._going_live()
    assert calls == [] and c.voice.p["on"] is False


def test_going_live_leaves_do_not_disturb_alone(tmp_path, monkeypatch):
    c, calls = _live_core(tmp_path, monkeypatch, "dnd")
    c.voice.p["on_start"] = True
    c._going_live()
    assert calls == []                                  # still Do not disturb
    assert c.voice.p["on"] is False and c.voice.status()["auto_note"]["why"] == "dnd_start"


def test_star_citizen_starting_joins_voice_unless_do_not_disturb(tmp_path, monkeypatch):
    c, _ = _live_core(tmp_path, monkeypatch, "auto")
    c._game_started()
    assert c.voice.p["on"] is True and c.voice.status()["auto_note"]["why"] == "game"
    d, _ = _live_core(tmp_path / "b", monkeypatch, "dnd")
    d._game_started()
    assert d.voice.p["on"] is False and d.voice.status()["auto_note"]["why"] == "dnd_game"
    e, _ = _live_core(tmp_path / "c", monkeypatch, "auto")
    e.voice.p["with_game"] = False
    e._game_started()
    assert e.voice.p["on"] is False


def test_only_the_step_to_running_counts_as_a_game_start(tmp_path, monkeypatch):
    from pathlib import Path
    from sevenhills_link import detect
    c, _ = _live_core(tmp_path, monkeypatch, "auto")
    starts = []
    c._game_started = lambda: starts.append(1)
    running = []
    monkeypatch.setattr(detect, "running_game_folders", lambda: list(running))
    monkeypatch.setattr(detect, "RECENT_S", 0.0)        # the test's clock is not the wall clock
    c._watch_game(100.0)                                # not live yet: not looked at
    c._live_done = True
    c._watch_game(200.0)                                # not running
    running.append(Path("C:/SC/LIVE"))
    c._watch_game(201.0)                                # too soon after the last look
    c._watch_game(206.0)                                # started
    c._watch_game(212.0)                                # still running: no second start
    import time
    time.sleep(0.2)
    assert starts == [1]


def test_the_game_profile_is_read_only_when_switched_on(tmp_path, monkeypatch):
    """0.39.2: off by default; on, the profile's passphrase is tried first and is not kept or copied."""
    from sevenhills_link import core as core_mod, gameprofile

    class Inst:
        folder = tmp_path
        channel = "PTU"
        user_cfg = tmp_path / "user.cfg"

    class Prefs:
        def __init__(self): self.v = {"read_profile": False}
        def get(self, k): return self.v.get(k)

    c = core_mod.Core.__new__(core_mod.Core)
    c.prefs, c.passphrase, c._passphrase_before = Prefs(), "7hl-kept", []
    c.current = lambda: Inst()
    reads = []
    monkeypatch.setattr(gameprofile, "read", lambda folder: reads.append(folder) or {"passphrase": "from-the-game", "telemetry": True, "debug": False, "actions": None})
    assert c._passphrases() == ["7hl-kept"] and reads == []            # off: the file is not even opened
    assert c.profile_status() == {"read": False, "found": False, "has_passphrase": False, "telemetry": None, "debug": None, "actions": None}
    c.prefs.v["read_profile"] = True
    assert c._passphrases() == ["from-the-game", "7hl-kept"] and len(reads) == 1
    st = c.profile_status()
    assert st["read"] and st["found"] and st["has_passphrase"] and st["debug"] is False and "passphrase" not in st
    saved = []
    monkeypatch.setattr(core_mod.pp, "save", lambda v: saved.append(v))
    c._passphrase_accepted("from-the-game")
    assert saved == [] and c.passphrase == "7hl-kept"                  # the game's own one is never kept or copied
