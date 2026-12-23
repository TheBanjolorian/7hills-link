"""Edge v2 helpers (edgekit.py) and the Edge window's new calls (edgewin.py, 0.33.0)."""

from types import SimpleNamespace

from sevenhills_link import edgekit, edgewin


# ------------------------------------------------------------------ keys

def test_key_names_become_scan_codes_with_modifiers_first():
    assert edgekit.key_inputs("n") == [(0x31, False)]
    assert edgekit.key_inputs("lalt+n") == [(0x38, False), (0x31, False)]
    assert edgekit.key_inputs("n+rctrl") == [(0x1D, True), (0x31, False)]
    assert edgekit.key_inputs("np_add") == [(0x4E, False)]
    assert edgekit.key_inputs("np_enter") == [(0x1C, True)]
    assert edgekit.key_inputs("pgup") == [(0x49, True)]
    assert edgekit.key_inputs("F5") == [(0x3F, False)]
    assert edgekit.key_inputs("") is None
    assert edgekit.key_inputs(None) is None
    assert edgekit.key_inputs("lalt+whatever") is None


def B(key, removed=False, kind="keyboard", activation=None, multitap=None):
    b = SimpleNamespace(kind=kind, key=key, removed=removed, activation=activation, multitap=multitap)
    a = (activation or "").lower()
    b.press = "double_tap" if (multitap and multitap >= 2) or "double" in a else "hold" if "hold" in a else "tap"
    return b


def test_the_players_own_keyboard_bind_wins_over_the_default():
    assert edgekit.keyboard_bind([B("np_7")], "f8") == ("np_7", None)
    assert edgekit.keyboard_bind([], "f8") == ("f8", None)
    # A stick bind does not change the keyboard default.
    assert edgekit.keyboard_bind([B("button7", kind="joystick")], "f8") == ("f8", None)
    # A removed keyboard bind means no key.
    assert edgekit.keyboard_bind([B("", removed=True)], "f8")[0] is None
    assert edgekit.keyboard_bind([], "")[0] is None
    # Only a single press is ever sent.
    k, why = edgekit.keyboard_bind([B("g", multitap=2)], None)
    assert k is None and "double tap" in why


# ------------------------------------------------------------------ the fence

def test_the_fence_is_every_screen_but_the_edge_when_it_lies_along_one_side():
    virtual = (0, 0, 2560, 2160)
    assert edgekit.fence_rect(virtual, (0, 1440, 2560, 2160)) == (0, 0, 2560, 1440)    # under the main screen
    assert edgekit.fence_rect(virtual, (0, 0, 2560, 720)) == (0, 720, 2560, 2160)      # above it
    assert edgekit.fence_rect((0, 0, 5120, 1440), (2560, 0, 5120, 1440)) == (0, 0, 2560, 1440)   # to the right
    # In a corner (not along a whole side): no single rectangle, no fence.
    assert edgekit.fence_rect((0, 0, 4480, 1440), (2560, 720, 4480, 1440)) is None
    assert edgekit.fence_rect(virtual, (0, 0, 0, 0)) is None


# ------------------------------------------------------------------ status checks

def test_checks_say_what_to_do_in_plain_words():
    checks, fix = edgekit.diag_checks({"game_found": False})
    assert checks[0]["ok"] is False and "Settings" in fix

    base = {"game_found": True, "channel": "LIVE", "running": True, "cfg_ok": True, "connected": False, "ports": [50051, 2942]}
    checks, fix = edgekit.diag_checks({**base, "cfg_changed_after_start": True})
    assert any(c["id"] == "read" and c["ok"] is False for c in checks)
    assert "Restart Star Citizen" in fix
    checks, fix = edgekit.diag_checks({**base, "read_lines": True})
    assert any(c["id"] == "stream" and "50051 or 2942" in c["text"] for c in checks)
    assert "may not send telemetry" in fix
    checks, fix = edgekit.diag_checks({**base, "cfg_ok": False, "cfg_missing": ["server.game.telemetry.enabled"]})
    assert "Switch on Telemetry" in fix
    checks, fix = edgekit.diag_checks({**base, "connected": True, "port": 2942, "frames": 19, "read_lines": True})
    assert fix is None and all(c["ok"] is not False for c in checks)


def test_the_log_tells_whether_the_game_read_the_lines(tmp_path):
    log = tmp_path / "Game.log"
    assert edgekit.read_lines_in_log(log) is None
    log.write_text("<2026> [User CFG] r_displayinfo = 1\n")
    assert edgekit.read_lines_in_log(log) is False
    log.write_text("<2026> [User CFG] grpc.client.server.enabled = 1\n")
    assert edgekit.read_lines_in_log(log) is True


# ------------------------------------------------------------------ the bridge

class FakeGame:
    def __init__(self, binds=None, default=None, has=True):
        self._binds = binds or []
        self.catalogue = SimpleNamespace(has=lambda ch: has, default_input=lambda ch, a, kind: (default or {}).get(a, ""))

    def profile(self, channel):
        return SimpleNamespace(bindings=self._binds)

    def game_running(self, channel):
        return False


class FakeCore:
    def __init__(self, keys=True, game=None):
        self._prefs = {"edge_keys": keys, "edge_hide_capture": True}
        self.prefs = SimpleNamespace(get=lambda k: self._prefs.get(k, False), set=lambda k, v: self._prefs.__setitem__(k, v))
        self.game = game or FakeGame()
        self.channel = "LIVE"
        self.stream = None
        self.installs = []
        self.cfg_state = {}

    def current(self):
        return None


def api(core, url="https://www.7hills.space/edge", owner=None):
    return edgewin.EdgeApi(core, lambda: url, owner=owner)


def test_key_buttons_are_refused_off_the_site_off_the_list_and_when_switched_off():
    a = "v_engineering_assignment_shields_max"
    assert api(FakeCore(), url="https://evil.example/edge").edge_key(a)["ok"] is False
    assert api(FakeCore()).edge_key("v_self_destruct")["error"] == "Not one of Cockpit's key buttons"
    assert "off" in api(FakeCore(keys=False)).edge_key(a)["error"]


def test_key_buttons_need_a_keyboard_key_and_the_game_in_front():
    a = "v_engineering_assignment_shields_max"
    core = FakeCore(game=FakeGame(default={a: ""}))
    assert "No keyboard key" in api(core).edge_key(a)["error"]
    core = FakeCore(game=FakeGame(default={a: "f8"}))
    # Off Windows (and with no game window in front) nothing is pressed.
    assert api(core).edge_key(a)["error"] == "Star Citizen is not the window in front"


def test_edge_keys_lists_the_bound_key_per_action():
    a = "v_weapon_countermeasure_decoy_launch"
    k = api(FakeCore(game=FakeGame(default={a: "g"}))).edge_keys()
    assert k["keys"][a] == "g"
    assert k["keys"]["v_engineering_assignment_reset"] is None
    assert api(FakeCore(), url="https://evil.example/").edge_keys() is None


def test_a_tab_window_only_for_an_edge_tab():
    owner = SimpleNamespace(popout=lambda t: {"ok": True, "tab": t}, popouts=lambda: [])
    assert api(FakeCore(), owner=owner).edge_popout("crew") == {"ok": True, "tab": "crew"}
    assert api(FakeCore(), owner=owner).edge_popout("../admin")["ok"] is False
    assert api(FakeCore(), url="https://evil.example/", owner=owner).edge_popout("crew")["ok"] is False


def test_diag_answers_even_without_a_game():
    d = api(FakeCore()).edge_diag()
    assert d["checks"][0]["text"] == "Star Citizen not found on this PC"
    assert d["hide_capture"] is True


def test_capture_switch_is_kept():
    core = FakeCore()
    called = []
    owner = SimpleNamespace(apply_capture=lambda: called.append(1), popouts=lambda: [])
    assert api(core, owner=owner).edge_capture(False) == {"ok": True, "hidden": False}
    assert core._prefs["edge_hide_capture"] is False and called


def test_screen_choice_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(edgewin, "_edge_store", lambda: tmp_path / "edge.json")
    assert edgewin.load_choice() == {"screen": "auto", "mode": "fill"}
    edgewin.save_choice("0,1440,2560x720", "window")
    assert edgewin.load_choice() == {"screen": "0,1440,2560x720", "mode": "window"}
    s = SimpleNamespace(x=0, y=1440, width=2560, height=720)
    main = SimpleNamespace(x=0, y=0, width=2560, height=1440)
    assert edgewin.pick_chosen([main, s], "0,1440,2560x720") is s
    assert edgewin.pick_chosen([main, s], "auto") is s
    assert edgewin.pick_chosen([main], "gone") is None
