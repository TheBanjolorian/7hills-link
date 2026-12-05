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


def test_metadata_only_with_a_passphrase():
    assert pp.metadata(None) is None
    md = dict(pp.metadata(SECRET))
    assert all(md[k] == SECRET for k in pp.METADATA_KEYS)
    assert md["authorization"] == f"Bearer {SECRET}"
    assert all(k == k.lower() for k in md)   # gRPC refuses upper-case metadata keys


def test_request_field_found_by_name():
    for name, want in (("passphrase", "passphrase"), ("auth_token", "auth_token"), ("interval_ms", None)):
        pool = descriptor_pool.DescriptorPool()
        pool.Add(_fds(name).file[0])
        d = pool.FindMessageTypeByName("sc.game.telemetry.v1.TelemetryStreamRequest")
        assert pp.request_field(d) == want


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
    srv, port, state = _game(fds, lambda req, md, s: md.get("x-passphrase") == s)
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


def test_sent_in_the_request_when_the_build_has_a_field():
    fds = _fds("passphrase")
    srv, port, _ = _game(fds, lambda req, md, s: req.passphrase == s)
    gs = GameStream(fds, port, get_passphrase=lambda: SECRET)
    try:
        assert gs.passphrase_field == "passphrase"
        gs.start()
        assert _wait(lambda: gs.connected)
    finally:
        gs.stop()
        srv.stop(0)


def test_core_never_shows_the_passphrase(tmp_path, monkeypatch):
    from sevenhills_link import core
    monkeypatch.setattr(pp, "save", lambda v: None)
    c = core.Core.__new__(core.Core)
    c.passphrase, c.stream = None, None
    assert c.set_passphrase("  ") is not None
    assert c.set_passphrase(f" {SECRET}\n") is None
    assert c.passphrase == SECRET
    st = c.passphrase_status()
    assert st == {"set": True, "state": None, "in_request": False}
    assert SECRET not in repr(st)
