"""Cockpit is signed in with this PC's own key (cockpitlogin.py, 0.48.0): the proof that the key sits on
the member's own PC, the door it comes through, and what the window's page is told.

7Net's side is tested there (scripts/tests in 7hillsnyweb); here it is played by Net below, with the
same answers."""

import base64
import hashlib
import http.client
import secrets
import socket
import threading
import time
import urllib.parse
from types import SimpleNamespace

import pytest

from sevenhills_link import api, cockpitlogin, core as core_mod, edgewin

BASE = api.BASE


def code():
    return secrets.token_urlsafe(32)


def until(what, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.01)
    raise AssertionError("it never happened")


class Net:
    """7Net: which keys are proved, the proofs it has given out and the windows' codes."""

    def __init__(self, monkeypatch):
        self.proved, self.asks, self.proofs, self.codes, self.calls = set(), {}, {}, [], []
        self.fail: dict[str, api.ApiError] = {}
        for name in ("start_proof", "send_proof", "window_code"):
            monkeypatch.setattr(api, name, self._answer(name))

    def _answer(self, name):
        def call(*a):
            self.calls.append(name)
            if name in self.fail:
                raise self.fail[name]
            return getattr(self, name)(*a)
        return call

    def start_proof(self, token, port, challenge):
        ask = code()
        self.asks[ask] = (token, port, challenge)
        return {"url": f"{BASE}/link/here?ask={ask}", "ask": ask, "expires_in": 600}

    def give(self, ask):
        """The member's signed-in browser (or the window's page) asks for the proof: (port, proof)."""
        token, port, challenge = self.asks.pop(ask)
        proof = code()
        self.proofs[proof] = (token, challenge)
        return port, proof

    def send_proof(self, token, proof, verifier):
        have = self.proofs.pop(proof, None)
        if not have:
            raise api.ApiError(410, "This proof has been used or is too old.", "gone")
        if have != (token, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")):
            raise api.ApiError(403, "This proof is not for this PC.", "refused")
        self.proved.add(token)
        return {"ok": True}

    def window_code(self, token):
        if token not in self.proved:
            raise api.ApiError(409, "This PC is not confirmed.", "unproved")
        self.codes.append(code())
        return {"code": self.codes[-1]}


class Core:
    def __init__(self, token="key-1"):
        self.token, self.member, self.refused = token, {"id": "me", "name": "TheBanjolorian"}, []

    def refresh_settings(self, force=False):
        pass

    def key_refused(self, e):
        self.refused.append(e.code)


@pytest.fixture
def net(monkeypatch):
    return Net(monkeypatch)


@pytest.fixture
def make(net):
    made = []

    def f(core=None, open_url=None):
        s = cockpitlogin.SignIn(core or Core(), open_url or (lambda url: True))
        made.append(s)
        return s
    yield f
    for s in made:
        s.reset()


def post(port, body, path="/proof", host=None, origin="null", method="POST"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    head = {"Host": host or f"127.0.0.1:{port}", "Content-Type": "application/x-www-form-urlencoded"}
    if origin:
        head["Origin"] = origin
    c.request(method, path, body, head)
    r = c.getresponse()
    text = r.read().decode()
    c.close()
    return r.status, r.getheader("Location"), text


def form(proof):
    return urllib.parse.urlencode({"code": proof})


# ------------------------------------------------------------------ the door

@pytest.fixture
def door():
    took = []
    d = cockpitlogin.Door(lambda c: took.append(c) or (None if c != WRONG else "it does <not> work"), BASE + "/link?done=1")
    yield d, took
    d.shut()


WRONG = "w" * 43


def test_the_door_takes_a_proof_and_sends_the_browser_back(door):
    d, took = door
    good = code()
    assert post(d.port, form(good)) == (303, BASE + "/link?done=1", "")
    assert took == [good]
    status, back, text = post(d.port, form(WRONG))
    assert status == 200 and back is None and "it does &lt;not&gt; work" in text     # said in the browser, and the door stays open
    assert post(d.port, form(good), origin=BASE)[0] == 303 and post(d.port, form(good), origin=None)[0] == 303


def test_the_door_opens_for_nothing_else(door):
    d, took = door
    good = code()
    assert post(d.port, None, method="GET")[0] == 404
    assert post(d.port, form(good), path="/")[0] == 403
    assert post(d.port, form(good), host="www.7hills.space.evil.example")[0] == 403      # another name that leads here
    assert post(d.port, form(good), origin="https://evil.example")[0] == 403
    for bad in ("", "code=", "code=short", "x=" + good, "code=" + "a" * 44, "code=" + "a" * 5000):
        assert post(d.port, bad)[0] == 400, bad
    assert took == []


def test_the_door_only_listens_on_this_pc(door):
    d, _ = door
    assert d._server.server_address[0] == "127.0.0.1"


def test_a_shut_door_is_shut(net, make):
    s = make()
    got = s.for_link()
    s.reset()
    until(lambda: _closed(got["port"]))


def _closed(port):
    with socket.socket() as c:
        return c.connect_ex(("127.0.0.1", port)) != 0


# ------------------------------------------------------------------ as a part of linking

def test_linking_proves_the_pc_when_the_browser_comes_before_the_key(net, make):
    core = Core(token=None)
    s = make(core)
    ask = s.for_link()
    proof = code()
    net.proofs[proof] = ("key-1", ask["challenge"])
    assert post(ask["port"], form(proof))[:2] == (303, BASE + "/link?done=1")
    assert s.came.is_set() and not s.proved and net.calls == []       # there is no key to send it with yet
    core.token = "key-1"
    s.key_arrived()
    assert s.proved and net.proved == {"key-1"}


def test_linking_proves_the_pc_when_the_key_comes_first(net, make):
    core = Core(token=None)
    s = make(core)
    ask = s.for_link()
    proof = code()
    net.proofs[proof] = ("key-1", ask["challenge"])
    core.token = "key-1"
    s.key_arrived()
    assert not s.proved
    # Cockpit is up already and asks to be signed in: it waits for the browser instead of opening another tab.
    opened = []
    s._open = lambda url: opened.append(url) or True
    s.ask()
    post(ask["port"], form(proof))
    got = until(lambda: (r := s.ask())["state"] == "code" and r)
    assert got["code"] == net.codes[-1] and opened == [] and s.proved


def test_a_link_somebody_else_started_proves_nothing(net, make):
    """The member's browser ends up on their own PC: Link there has no secret that fits, and says so."""
    core = Core(token="mine")
    mine, theirs = make(core), make(Core(token=None))
    ask = theirs.for_link()
    proof = code()
    net.proofs[proof] = ("theirs", ask["challenge"])
    own = mine._open_door(mine._hand_in, "/link/here?done=1")
    status, back, text = post(own["port"], form(proof))
    assert status == 200 and back is None and "not for this PC" in text and net.proved == set() and not mine.proved


def test_a_proof_that_waited_too_long_is_not_sent(net, make, monkeypatch):
    core = Core(token=None)
    s = make(core)
    ask = s.for_link()
    post(ask["port"], form(code()))
    monkeypatch.setattr(cockpitlogin, "HELD_S", 0.0)
    core.token = "key-1"
    s.key_arrived()
    assert net.calls == [] and not s.proved


def test_without_a_port_the_pc_is_linked_all_the_same(net, make, monkeypatch):
    def no(*a):
        raise OSError("no")
    monkeypatch.setattr(cockpitlogin, "Door", no)
    s = make()
    assert s.for_link() is None
    s.ask()
    got = until(lambda: (r := s.ask())["state"] == "error" and r)
    assert "port" in got["error"]


# ------------------------------------------------------------------ the window asks

def test_a_proved_pc_gets_a_code_for_the_window_once(net, make):
    net.proved.add("key-1")
    opened = []
    s = make(open_url=opened.append)
    assert s.ask() == {"state": "wait"}
    got = until(lambda: (r := s.ask())["state"] == "code" and r)
    assert got["code"] == net.codes[0] and opened == []
    assert s.ask() == {"state": "wait"}                       # the next one is a new code
    assert until(lambda: (r := s.ask())["state"] == "code" and r)["code"] == net.codes[1] != got["code"]


def test_a_pc_linked_before_048_is_confirmed_by_the_browser(net, make):
    opened = []
    s = make(open_url=lambda url: opened.append(url) or True)
    s.ask()
    until(lambda: s.ask()["state"] == "browser")
    assert len(opened) == 1 and opened[0].startswith(BASE + "/link/here?ask=")
    port, proof = net.give(opened[0].split("ask=")[1])
    assert post(port, form(proof))[:2] == (303, BASE + "/link/here?done=1")
    assert until(lambda: (r := s.ask())["state"] == "code" and r)["code"] == net.codes[0]
    until(lambda: _closed(port))                              # one proof, and the door is gone


def test_try_again_opens_the_browser_once_more(net, make):
    opened = []
    s = make(open_url=lambda url: opened.append(url) or True)
    s.ask()
    until(lambda: s.ask()["state"] == "browser")
    assert s.ask()["state"] == "browser" and len(opened) == 1    # asking on its own does not
    s.ask(again=True)
    until(lambda: len(opened) == 2)
    # The first tab was still open: its proof is for a door that is shut, the second one's works.
    port, proof = net.give(opened[1].split("ask=")[1])
    assert post(port, form(proof))[0] == 303
    assert until(lambda: (r := s.ask())["state"] == "code" and r)["code"]


@pytest.mark.parametrize("answer", [False, OSError("no browser")])
def test_a_browser_that_does_not_open_is_said(net, make, answer):
    def no(url):
        if isinstance(answer, Exception):
            raise answer
        return answer
    s = make(open_url=no)
    s.ask()
    assert until(lambda: (r := s.ask())["state"] == "error" and r)["error"] == "Your browser did not open."
    assert s.ask() == {"state": "wait"}                       # said once; Try again starts over


@pytest.mark.parametrize("e, said, refused", [
    (api.ApiError(401, "Unknown key.", "unlinked"), cockpitlogin.NO_LONGER, ["unlinked"]),
    (api.ApiError(0, "offline", None), "7Net cannot be reached", []),
    (api.ApiError(503, "x", None), "7Net is busy", []),
    (api.ApiError(429, "x", None), "7Net is busy", []),
    (api.ApiError(404, "x", None), "does not have this yet", []),       # Link is newer than 7Net
    (api.ApiError(403, "Your account is closed.", "refused"), "Your account is closed.", []),
])
def test_what_goes_wrong_is_said_in_words(net, make, e, said, refused):
    core = Core()
    s = make(core)
    net.fail["window_code"] = e
    s.ask()
    assert said in until(lambda: (r := s.ask())["state"] == "error" and r)["error"]
    assert core.refused == refused


def test_an_answer_that_is_not_7nets_is_not_used(net, make, monkeypatch):
    net.proved.add("key-1")
    s = make()
    monkeypatch.setattr(api, "window_code", lambda t: {"code": "<script>"})
    s.ask()
    assert "understand" in until(lambda: (r := s.ask())["state"] == "error" and r)["error"]
    # Nor does Link open an address off the site.
    opened = []
    s = make(open_url=opened.append)
    monkeypatch.setattr(api, "window_code", net.window_code)
    net.proved.clear()
    monkeypatch.setattr(api, "start_proof", lambda *a: {"url": "https://evil.example/", "ask": code()})
    s.ask()
    assert "understand" in until(lambda: (r := s.ask())["state"] == "error" and r)["error"] and opened == []


def test_a_code_nobody_fetched_in_time_is_not_given(net, make):
    net.proved.add("key-1")
    s = make()
    s.ask()
    until(lambda: s._round.state == "code")
    s._round.at -= cockpitlogin.CODE_S + 1
    assert s.ask() == {"state": "wait"}
    assert until(lambda: (r := s.ask())["state"] == "code" and r)["code"] == net.codes[1]


def test_unlinked_while_it_waits_for_the_browser_it_gives_up(net, make):
    core, opened = Core(), []
    s = make(core, open_url=lambda url: opened.append(url) or True)
    s.ask()
    until(lambda: s.ask()["state"] == "browser")
    port = net.asks[opened[0].split("ask=")[1]][1]
    core.token = None
    s.reset()
    until(lambda: _closed(port))
    s.ask()
    assert until(lambda: (r := s.ask())["state"] == "error" and r)["error"] == cockpitlogin.NOT_LINKED


# ------------------------------------------------------------------ a window that is signed in already

def test_a_window_signed_in_since_before_confirms_the_pc_itself(net, make):
    s = make()
    got = s.account("me")
    port, proof = net.give(got["ask"])                        # the page asks 7Net for it, signed in as the same member
    assert s.take(proof) is None and s.proved and net.proved == {"key-1"}
    assert s.account("me") == {}                              # nothing more to do
    until(lambda: _closed(port))


def test_a_window_signed_in_as_somebody_else_is_told(net, make):
    s = make()
    assert s.account("another") == {"other": True} and net.calls == []
    assert s.account("") == {}
    core = Core()
    core.member = None                                        # 7Net has not answered: say nothing yet
    assert make(core).account("another") == {}


def test_a_proof_that_is_not_one_goes_nowhere(net, make):
    s = make()
    assert s.take("<script>") and s.take("") and net.calls == []
    assert s.take(code()) == "7Hills Link was not waiting for this." and net.calls == []


def test_the_page_may_only_ask_on_7hills_space(net, make):
    core = Core()
    core.signin = make(core)
    net.proved.add("key-1")
    evil = edgewin.EdgeApi(core, lambda: "https://www.7hills.space.evil.example/auth/cockpit")
    assert evil.edge_sign_in() is None and evil.edge_account("me") is None and evil.edge_proof(code())["ok"] is False
    assert net.calls == []
    page = edgewin.EdgeApi(core, lambda: "https://www.7hills.space/auth/cockpit?next=%2Fedge")
    assert page.edge_sign_in() == {"state": "wait"}
    assert until(lambda: (r := page.edge_sign_in())["state"] == "code" and r)["code"] == net.codes[0]
    assert page.edge_account("another") == {"other": True}
    old = edgewin.EdgeApi(SimpleNamespace(), lambda: "https://www.7hills.space/edge")
    assert old.edge_sign_in()["state"] == "error" and old.edge_account("me") == {}


# ------------------------------------------------------------------ in the core

@pytest.fixture
def core(tmp_path, monkeypatch, net):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    c = core_mod.Core()
    for part in (c.voice, c.ai):
        monkeypatch.setattr(part, "wake", lambda: None)
    yield c
    c.signin.reset()


def test_linking_end_to_end(core, net, monkeypatch):
    """Link this PC: the browser approves, comes by with the proof, and the key is fetched at once."""
    sent, told, opened = [], [], []
    ready = threading.Event()
    monkeypatch.setattr(api, "start_link", lambda proof=None: sent.append(proof) or {"url": BASE + "/link?code=ABC", "code": "ABC", "poll_secret": "p", "expires_in": 60})
    monkeypatch.setattr(api, "poll_link", lambda *a: {"status": "linked", "token": "key-1"} if ready.is_set() else {"status": "pending"})
    monkeypatch.setattr(api, "save_token", lambda t: None)
    monkeypatch.setattr(api, "get_settings", lambda t: {"member": {"id": "me"}, "settings": {}, "cockpit": {"open": True, "proved": t in net.proved}})
    monkeypatch.setattr(core_mod.webbrowser, "open", opened.append)
    core.on_linked = lambda: told.append(core.member)
    core.start_link()
    assert opened == [BASE + "/link?code=ABC"] and sent[0]["port"] and len(sent[0]["challenge"]) == 43
    proof = code()
    net.proofs[proof] = ("key-1", sent[0]["challenge"])
    ready.set()
    t = time.monotonic()
    assert post(sent[0]["port"], form(proof))[0] == 303
    until(lambda: told)
    assert time.monotonic() - t < 1.5                         # not at the next two-second look
    assert core.linked and core.signin.proved and told == [{"id": "me"}] and core.cockpit == {"open": True, "proved": True}


def test_7net_says_whether_the_member_may_open_it(core, monkeypatch):
    core.token = "key-1"
    assert core.cockpit_open()                                # an older 7Net says nothing about it
    for answer, may, proved in (({"open": False, "proved": False}, False, False), ({"open": True, "proved": True}, True, True), (None, True, True)):
        monkeypatch.setattr(api, "get_settings", lambda t, a=answer: {"member": {"id": "me"}, "settings": {}, "cockpit": a})
        core.refresh_settings(force=True)
        assert core.cockpit_open() is may and core.signin.proved is proved, answer


def test_unlinking_ends_the_sign_in(core, net):
    told = []
    core.on_unlinked = lambda: told.append(core.token)
    core.token, core.linked, core.cockpit = "key-1", True, {"open": True, "proved": True}
    core.signin.note(core.cockpit)
    core.key_refused(api.ApiError(503, "x", None))            # only 7Net's own no counts
    core.key_refused(api.ApiError(401, "x", None))
    assert core.token == "key-1" and core.signin.proved
    core.key_refused(api.ApiError(401, "x", "unlinked"))
    assert core.token is None and core.cockpit is None and not core.signin.proved and told == [None]


def test_an_error_in_the_window_does_not_stop_the_linking(core):
    def bad():
        raise RuntimeError("no window")
    core._tell(bad)
    core._tell(None)
