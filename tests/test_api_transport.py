"""0.36.1: calls to 7Net share a few kept connections instead of opening one each."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from sevenhills_link import api


class Net(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    connections = 0
    requests = 0
    drop_next = False          # close the connection instead of answering, once
    status = 200
    answer = b'{"ok": true}'

    def setup(self):
        super().setup()
        Net.connections += 1

    def _answer(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        Net.requests += 1
        if Net.drop_next:
            Net.drop_next = False
            self.close_connection = True
            self.connection.close()
            return
        self.send_response(Net.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(Net.answer)))
        self.end_headers()
        self.wfile.write(Net.answer)

    do_GET = do_POST = _answer

    def log_message(self, *a):
        pass


@pytest.fixture
def net(monkeypatch):
    Net.connections = Net.requests = 0
    Net.drop_next = False
    Net.status, Net.answer = 200, b'{"ok": true}'
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Net)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api.close_connections()
    monkeypatch.setattr(api, "BASE", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setattr(api.urllib.request, "getproxies", lambda: {})
    yield Net
    api.close_connections()
    srv.shutdown()
    srv.server_close()


def test_calls_share_one_connection(net):
    for _ in range(20):
        assert api._call("POST", "/api/telemetry/ingest", {"frame": {"speed": 1}}, token="7hl_x") == {"ok": True}
    assert (net.requests, net.connections) == (20, 1)


def test_a_connection_the_far_end_closed_is_tried_once_more(net):
    api._call("GET", "/a")
    net.drop_next = True                       # the kept connection dies under the next call
    assert api._call("GET", "/b") == {"ok": True}
    assert net.connections == 2 and net.requests == 3


def test_a_new_connection_that_dies_is_an_error_not_a_loop(net):
    net.drop_next = True
    with pytest.raises(api.ApiError) as e:
        api._call("GET", "/a")
    assert e.value.status == 0 and net.requests == 1


def test_an_old_idle_connection_is_not_reused(net, monkeypatch):
    api._call("GET", "/a")
    monkeypatch.setattr(api, "IDLE_MAX_S", 0.0)
    api._call("GET", "/b")
    assert net.connections == 2


def test_a_refusal_keeps_its_code_and_the_connection(net):
    net.status, net.answer = 401, json.dumps({"error": "Unlinked.", "code": "unlinked", "reason": "admin"}).encode()
    for _ in range(2):
        with pytest.raises(api.ApiError) as e:
            api._call("GET", "/a", token="7hl_x")
        assert (e.value.status, e.value.code, e.value.reason) == (401, "unlinked", "admin")
    assert net.connections == 1


def test_threads_at_once_each_get_a_connection_and_few_are_kept(net):
    go = threading.Barrier(8)

    def work():
        go.wait()
        for _ in range(5):
            api._call("GET", "/a")

    ts = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert net.requests == 40 and net.connections <= 8
    assert len(api._pool) <= api.POOL_MAX


def test_behind_a_proxy_the_call_goes_the_old_way(net, monkeypatch):
    seen = []
    monkeypatch.setattr(api.urllib.request, "getproxies", lambda: {"http": "http://proxy:3128"})
    monkeypatch.setattr(api.urllib.request, "proxy_bypass", lambda host: False)
    monkeypatch.setattr(api, "_by_urllib", lambda *a: seen.append(a[1]) or (200, "OK", b"{}"))
    assert api._call("GET", "/a") == {}
    assert seen and seen[0].endswith("/a") and net.requests == 0


def test_raw_bodies_use_the_same_connections(net):
    net.answer = b"\x1f\x8bblob"
    assert api._raw("GET", "/api/bind/backups/x/download", None, "7hl_x") == b"\x1f\x8bblob"
    net.answer = b"{}"
    api._call("GET", "/a")
    assert net.connections == 1
