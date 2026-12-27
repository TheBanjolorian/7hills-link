"""The game's telemetry passphrase: kept on the PC, sent to the game, never to 7Net."""

import time
from concurrent import futures

import grpc
import pytest
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from sevenhills_link import passphrase as pp
from sevenhills_link.stream import GameStream

SECRET = "amber-falcon-0042"


def _fds(request_field: str | None = None):
    f = descriptor_pb2.FileDescriptorProto(name="sc/game/telemetry/v1/api.proto", package="sc.game.telemetry.v1", syntax="proto3")
    req = f.message_type.add(name="TelemetryStreamRequest")
    if request_field:
        req.field.add(name=request_field, number=1, type=9, label=1)
    r = f.message_type.add(name="TelemetryStreamResponse")
    r.field.add(name="speed", number=3, type=2, label=1)
    s = f.service.add(name="GameTelemetryService")
    s.method.add(name="TelemetryStream", input_type=".sc.game.telemetry.v1.TelemetryStreamRequest",
                 output_type=".sc.game.telemetry.v1.TelemetryStreamResponse", server_streaming=True)
    fds = descriptor_pb2.FileDescriptorSet()
    fds.file.append(f)
    return fds


def _game(fds, check):
    """A fake game that streams only when check(request, metadata) is true."""
    pool = descriptor_pool.DescriptorPool()
    pool.Add(fds.file[0])
    Req = message_factory.GetMessageClass(pool.FindMessageTypeByName("sc.game.telemetry.v1.TelemetryStreamRequest"))
    Resp = message_factory.GetMessageClass(pool.FindMessageTypeByName("sc.game.telemetry.v1.TelemetryStreamResponse"))
    state = {"secret": SECRET, "calls": 0}

    def stream(req, ctx):
        state["calls"] += 1
        if not check(req, dict(ctx.invocation_metadata()), state["secret"]):
            ctx.abort(grpc.StatusCode.UNAUTHENTICATED, "passphrase")
        for i in range(10_000):
            yield Resp(speed=float(i))
            time.sleep(0.02)

    srv = grpc.server(futures.ThreadPoolExecutor(4))
    srv.add_generic_rpc_handlers([grpc.method_handlers_generic_handler("sc.game.telemetry.v1.GameTelemetryService", {
        "TelemetryStream": grpc.unary_stream_rpc_method_handler(stream, request_deserializer=Req.FromString,
                                                                response_serializer=lambda m: m.SerializeToString()),
    })])
    port = srv.add_insecure_port("127.0.0.1:0")
    srv.start()
    return srv, port, state


def _wait(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_clean_strips_what_a_clipboard_adds():
    assert pp.clean('  "amber-falcon-0042"\r\n') == SECRET
    assert pp.clean("amber-\nfalcon-0042") == SECRET
    assert pp.clean(None) == ""
    assert len(pp.clean("x" * 1000)) == pp.MAX_LEN


def test_metadata_is_the_games_authorization_header():
    assert pp.metadata(None) is None
    assert pp.metadata(SECRET) == [("authorization", f"Bearer {SECRET}")]


def test_problem_mirrors_the_games_check():
    assert pp.problem(SECRET) is None
    assert pp.problem("-amber-falcon") and pp.problem("amber-falcon-")
    assert pp.problem("amber falcon")


def test_kept_in_a_file_when_keyring_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "data_dir", lambda: tmp_path)
    import builtins
    real_import = builtins.__import__

    def no_keyring(name, *a, **k):
        if name == "keyring":
            raise ImportError
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_keyring)
    assert pp.load() is None
    pp.save(SECRET)
    assert pp.load() == SECRET
    assert (tmp_path / "telemetry-passphrase").stat().st_mode & 0o077 == 0
    pp.clear()
    assert pp.load() is None


def test_no_check_in_the_game_streams_with_or_without_one():
    """Today's builds: nothing changes, whether or not a passphrase is set."""
    fds = _fds()
    srv, port, _ = _game(fds, lambda req, md, s: True)
    try:
        for secret in (None, SECRET):
            gs = GameStream(fds, port, get_passphrase=lambda: secret)
            gs.start()
            assert _wait(lambda: gs.connected)
            assert gs.auth is None
            gs.stop()
    finally:
        srv.stop(0)


def test_needed_then_pasted_connects_at_once():
    fds = _fds()
    srv, port, state = _game(fds, lambda req, md, s: md.get("authorization") == f"Bearer {s}")
    box = {"v": None}
    gs = GameStream(fds, [port, 1], get_passphrase=lambda: box["v"])
    try:
        gs.start()
        assert _wait(lambda: gs.auth == "needed")
        assert gs.port == port             # stays on the game's port, does not wander to the next
        calls = state["calls"]
        time.sleep(0.5)
        assert state["calls"] == calls     # waits for a passphrase instead of knocking every few seconds
        box["v"] = SECRET
        gs.retry_now()
        assert _wait(lambda: gs.connected, timeout=3)
        assert gs.auth is None
    finally:
        gs.stop()
        srv.stop(0)


def test_new_passphrase_in_the_game_is_rejected():
    fds = _fds()
    srv, port, state = _game(fds, lambda req, md, s: md.get("authorization") == f"Bearer {s}")
    state["secret"] = "made-new-in-game"
    gs = GameStream(fds, port, get_passphrase=lambda: SECRET)
    try:
        gs.start()
        assert _wait(lambda: gs.auth == "rejected")
        assert not gs.connected
    finally:
        gs.stop()
        srv.stop(0)


def test_core_never_shows_the_passphrase(tmp_path, monkeypatch):
    from sevenhills_link import core
    monkeypatch.setattr(pp, "save", lambda v: None)
    c = core.Core.__new__(core.Core)
    c.passphrase, c.stream, c.installs, c.channel = None, None, [], None
    assert c.set_passphrase("  ") is not None
    assert c.set_passphrase("-amber-") is not None
    assert c.set_passphrase(f" {SECRET}\n") is None
    assert c.passphrase == SECRET
    st = c.passphrase_status()
    assert st == {"set": True, "state": None, "in_cfg": False}
    assert SECRET not in repr(st)


def test_user_cfg_line(tmp_path):
    from sevenhills_link import gamecfg
    cfg = tmp_path / "user.cfg"
    cfg.write_text("r_displayinfo = 3\n", encoding="utf-8")
    assert gamecfg.apply(cfg, passphrase=SECRET)
    assert gamecfg.passphrase_in(cfg) == SECRET
    assert gamecfg.missing(cfg) == {}
    assert "r_displayinfo = 3" in cfg.read_text()
    # apply never replaces a passphrase already there (the member's or the game's own)
    assert not gamecfg.apply(cfg, passphrase="other-one")
    assert gamecfg.passphrase_in(cfg) == SECRET
    assert gamecfg.set_passphrase(cfg, "pasted1")
    assert gamecfg.passphrase_in(cfg) == "pasted1"
    # a file without the line is still "switched on"
    plain = tmp_path / "b" / "user.cfg"
    plain.parent.mkdir()
    gamecfg.apply(plain)
    assert gamecfg.missing(plain) == {} and gamecfg.passphrase_in(plain) is None


def test_generated_passphrase_is_one_the_game_accepts():
    for _ in range(50):
        p = pp.generate()
        assert pp.problem(p) is None and 4 <= len(p) <= pp.MAX_LEN


def _core_with(tmp_path, monkeypatch, files):
    from types import SimpleNamespace

    from sevenhills_link import core
    kept = {}
    monkeypatch.setattr(pp, "save", lambda v: kept.__setitem__("v", v))
    c = core.Core.__new__(core.Core)
    c.passphrase, c.stream, c.channel = None, None, "PTU"
    c.installs = []
    for ch, text in files.items():
        f = tmp_path / ch / "user.cfg"
        f.parent.mkdir()
        f.write_text(text, encoding="utf-8")
        c.installs.append(SimpleNamespace(channel=ch, user_cfg=f))
    return c, kept


def test_sync_writes_one_passphrase_where_telemetry_is_on(tmp_path, monkeypatch):
    from sevenhills_link import gamecfg
    on = "server.game.telemetry.enabled = 1\n"
    c, kept = _core_with(tmp_path, monkeypatch, {"LIVE": on, "PTU": on, "HOTFIX": "r_displayinfo = 3\n"})
    c._sync_passphrase()
    secret = c.passphrase
    assert secret and kept["v"] == secret and pp.problem(secret) is None
    assert gamecfg.passphrase_in(c.installs[0].user_cfg) == secret
    assert gamecfg.passphrase_in(c.installs[1].user_cfg) == secret
    assert gamecfg.passphrase_in(c.installs[2].user_cfg) is None     # telemetry not switched on there
    c._sync_passphrase()
    assert c.passphrase == secret                                    # stable across scans
    assert c.passphrase_status()["in_cfg"]


def test_sync_adopts_one_already_in_user_cfg(tmp_path, monkeypatch):
    c, _ = _core_with(tmp_path, monkeypatch, {"PTU": "server.game.telemetry.enabled = 1\nserver.game.telemetry.passphrase = mine-123\n"})
    c._sync_passphrase()
    assert c.passphrase == "mine-123"


def test_pasted_one_replaces_user_cfg(tmp_path, monkeypatch):
    from sevenhills_link import gamecfg
    c, _ = _core_with(tmp_path, monkeypatch, {"PTU": "server.game.telemetry.enabled = 1\nserver.game.telemetry.passphrase = old-1\n"})
    assert c.set_passphrase(SECRET) is None
    assert gamecfg.passphrase_in(c.installs[0].user_cfg) == SECRET


def test_stream_tries_the_next_and_keeps_the_one_taken():
    fds = _fds()
    srv, port, _ = _game(fds, lambda req, md, s: md.get("authorization") == f"Bearer {s}")
    taken = []
    gs = GameStream(fds, port, get_passphrase=lambda: ["stale-1", SECRET], on_accepted=taken.append)
    try:
        gs.start()
        assert _wait(lambda: gs.connected)
        assert taken == [SECRET] and gs.auth is None
        assert gs.secret == SECRET         # what the Stream Deck plugin is given (0.55.1)
    finally:
        gs.stop()
        srv.stop(0)
