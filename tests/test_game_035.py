"""0.35.0: DirectInput (the parts that do not need Windows), the flight check and the limiter
check, Put back from any backup, Known good, patch day, Joystick Gremlin, lock all, and the cards'
axes with the game's own names."""

import time

from sevenhills_link.game import backup, dinput, editor, gamefiles, gremlin, joysticks, putback
from gamefix import game, home  # noqa: F401 - fixtures
from test_game_guard import MISSILES, MOVE, RESET, _m, _rb

AM = gamefiles.ACTIONMAPS
G = {1: "{02593344-0000-0000-0000-504944564944}", 2: "{80CC3344-0000-0000-0000-504944564944}",
     3: "{BEAD1234-0000-0000-0000-504944564944}", 4: "{40CC3344-0000-0000-0000-504944564944}",
     5: "{01943344-0000-0000-0000-504944564944}"}
NAMES = {1: "VPC Panel #1", 2: "LEFT VPC Stick WarBRD", 3: "vJoy Device", 4: "RIGHT VPC Stick WarBRD",
         5: "VPC MongoosT-50CM3"}


def _live(m, axes=None, plugged=(1, 2, 3, 4, 5)):
    """Sticks as DirectInput would give them: dev = the instance GUID, guid = the product GUID."""
    m.live.want = True
    m.live.via = "dinput"
    m.live.sticks = [{"dev": f"{{I{n}}}", "name": NAMES[n], "guid": G[n], "vendor": dinput.product_ids(G[n])[0],
                      "product": dinput.product_ids(G[n])[1], "via": "dinput"} for n in plugged]
    m.live.axes = {f"{{I{n}}}": v for n, v in (axes or {}).items()}
    m.live.held = {}


# ---------------------------------------------------------------- DirectInput, without Windows

def test_dinput_values_hats_and_ids():
    assert dinput.norm(0) == -1.0 and dinput.norm(65535) == 1.0 and abs(dinput.norm(32768)) < 0.001
    assert [dinput.pov_dir(v) for v in (0, 9000, 18000, 27000, 0xFFFFFFFF, 65535, 4500, 31500)] == \
        ["up", "right", "down", "left", None, None, "right", "up"]
    assert dinput.product_ids(G[2]) == (0x3344, 0x80CC)
    assert dinput.product_ids("{6F1D2B61-D5A0-11CF-BFC7-444553540000}") is None


def test_tracker_turns_states_into_events():
    t = dinput.Tracker()
    axes = [0.0, 0.0, None, None, None, None, -1.0, -1.0]
    assert t.feed(axes, [None], [False, False]) == []                 # the first look only sets the start
    assert t.feed(axes, [None], [False, True]) == [("button", "button2")]
    assert t.feed(axes, ["up"], [False, True]) == [("hat", "hat1_up")]
    small = [0.3, 0.0, None, None, None, None, -1.0, -1.0]            # 15 % of the travel: noise
    assert t.feed(small, [None], [False, False]) == []
    moved = [0.3, 0.0, None, None, None, None, -1.0, -0.1]            # slider 2 moved 45 % of its travel
    assert t.feed(moved, [None], [False, False]) == [("axis", "slider2")]
    assert t.feed(moved, [None], [False, False]) == []                # told once, from where it rests now


def test_match_by_the_games_own_guid():
    game = joysticks.game_sticks(__import__("sevenhills_link.game.actionmaps", fromlist=["x"]).parse(
        __import__("gamefix").fixture_bytes("live_actionmaps.xml")))
    live = [{"dev": "{A}", "name": "RIGHT VPC Stick WarBRD", "guid": G[4]},
            {"dev": "{B}", "name": "Something", "guid": G[1].strip("{}").lower()}]
    assert joysticks.match(live, game) == {"{A}": 4, "{B}": 1}


# ---------------------------------------------------------------- the flight check

def _gremlin(m, missing=True, running=True):
    m.gremlin.get = lambda: {"running": running, "errors": 8 if missing else 0,
                             "vjoy_missing": ["{8B1BB390-98D1-11EF-8002-444553540000}"] if missing else []}


def test_flight_check_reads_every_control(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    orig = (game["LIVE"] / AM).read_bytes()
    backup.backup_channel(m.store, "LIVE", game["LIVE"])
    (game["LIVE"] / AM).write_bytes(editor.apply(orig, [editor.Change(MOVE, "v_pitch", "js4_ ")]))
    _gremlin(m)
    _live(m, {1: {"slider1": 1.0, "slider2": -0.76}, 2: {"x": 0.0, "y": -0.62, "z": -0.07},
              3: {"x": 0.0, "y": 0.0}, 4: {"x": -0.18, "y": 0.0, "z": 0.04}})
    rows = {r["id"]: r for r in m.flight_check("LIVE")["rows"]}
    assert rows["pitch"]["status"] == "none" and rows["pitch"]["watch"]["was_label"] == "JS4 Y axis"
    assert rows["yaw"]["inputs"] == ["JS4 X axis"] and rows["yaw"]["value"] == -0.18 and rows["yaw"]["status"] == "ok"
    assert rows["throttle"]["inputs"] == ["JS2 Y axis · inverted"] and rows["throttle"]["value"] == 0.62
    assert rows["throttle_rel"]["status"] == "virtual" and rows["throttle_rel"]["notes"] == ["Gremlin's log has errors"]
    assert rows["speed_limiter"]["pct"] == 100 and rows["speed_limiter"]["status"] == "ok"
    assert rows["accel_limiter"]["pct"] == 12 and rows["accel_limiter"]["status"] == "low"
    assert rows["accel_limiter"]["why"] == "the ship accelerates slowly"


def test_limiter_caution_on_the_edge_only_when_seated(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    _gremlin(m, missing=False)
    _live(m, {1: {"slider1": 1.0, "slider2": -0.76}})
    seated = {"v": False}
    m._seated = lambda: seated["v"]
    assert not any("limiter" in w["text"].lower() for w in m.edge_warnings())
    seated["v"] = True
    w = [x for x in m.edge_warnings() if "limiter" in x["text"].lower()]
    assert [(x["level"], x["text"].lower(), x["sub"]) for x in w] == \
        [("caution", "acceleration limiter at 12 %", "JS1 Slider 2 · the ship accelerates slowly")]
    from sevenhills_link.game import flight
    assert flight.has_limiter_lever(m, "LIVE")


def test_a_stick_that_is_not_plugged_in(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    _gremlin(m, missing=False)
    _live(m, {1: {"slider1": 1.0, "slider2": 1.0}}, plugged=(1, 3, 4, 5))
    rows = {r["id"]: r for r in m.flight_check("LIVE")["rows"]}
    assert rows["throttle"]["status"] == "unplugged"


# ---------------------------------------------------------------- Put back, Known good, patch day

def _tonight(m, game):
    orig = (game["LIVE"] / AM).read_bytes()
    good = backup.backup_channel(m.store, "LIVE", game["LIVE"])["backup"]
    bad = editor.apply(orig, [editor.Change(MISSILES, RESET, "js4_y"), editor.Change(MOVE, "v_pitch", "js4_ ")])
    (game["LIVE"] / AM).write_bytes(bad)
    return good


def test_put_back_lines_from_a_backup(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    good = _tonight(m, game)
    d = m.backup_diff("LIVE", good["id"])
    rows = {r["key"]: r for r in d["rows"]}
    pitch = rows[f"{MOVE}|v_pitch|js"]
    reset = rows[f"{MISSILES}|{RESET}|js"]
    assert pitch["status"] == "back" and pitch["backup_label"] == "JS4 Y axis" and pitch["now_label"] == "none"
    assert reset["goes_with"] == f"{MOVE}|v_pitch|js" and reset["frees"] == "JS4 Y axis"
    r = m.put_back_lines("LIVE", good["id"], [f"{MOVE}|v_pitch|js"])
    assert r["written"]
    rb = _rb(game["LIVE"] / AM)
    assert rb[(MOVE, "v_pitch", "js")][0] == "js4_y"
    assert (MISSILES, RESET, "js") not in rb                      # went with Pitch: as in the backup, the Y axis is free
    assert m.last_write("LIVE")["kind"] == "putback"
    assert m.backup_diff("LIVE", good["id"])["rows"] == []


def test_known_good_is_what_the_watch_compares_with(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    good = _tonight(m, game)
    m.set_known_good("LIVE", good["id"])
    k = m.known_good("LIVE")
    assert k["backup"] == good["id"] and k["n"] == 2
    assert [w["backup"] for w in m.flight_watch("LIVE")] == [good["id"]]
    m.set_known_good("LIVE", None)
    assert m.known_good("LIVE") is None


def test_patch_day_offers_what_the_patch_took(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    backup.backup_channel(m.store, "LIVE", game["LIVE"])           # the last 4.10 session
    orig = (game["LIVE"] / AM).read_bytes()
    (game["LIVE"] / AM).write_bytes(editor.apply(orig, [editor.Change(MOVE, "v_pitch", "js4_ "),
                                                         editor.Change(MOVE, "v_yaw", "js4_ ")]))
    da = game["LIVE"] / "user/client/0/Profiles/defaultActions.xml"
    da.write_text('<DefaultActions VersionID="7" BuildID="5.0.300.12345">\n</DefaultActions>\n')
    backup.backup_channel(m.store, "LIVE", game["LIVE"])           # the first 5.0 session
    p = m.patch_day("LIVE")
    assert p and p["from_version"] == "4.10" and p["to_version"] == "5.0" and p["n"] == 2
    assert p["catalogue_current"] is False                            # 7Net has no 5.0 list yet: nothing left out
    m.dismiss_patch_day("LIVE")
    assert m.patch_day("LIVE") is None


# ---------------------------------------------------------------- Gremlin, lock all, the cards

def test_gremlin_log_since_it_last_started():
    text = "\n".join([
        "2026-12-12 17:09:21       INFO Gremlin UI launching",
        "2026-12-12 17:10:00      ERROR Could not find vJoy matching guid {11111111-0000-0000-0000-000000000000}",
        "2026-12-14 18:27:30       INFO Gremlin UI launching",
        "2026-12-14 18:42:13      ERROR Could not find vJoy matching guid {8b1bb390-98d1-11ef-8002-444553540000}",
        "2026-12-14 18:42:13      ERROR Could not find vJoy matching guid {8B1BB390-98D1-11EF-8002-444553540000}",
    ])
    r = gremlin.read_log(text)
    assert r["since"] == "2026-12-14 18:27:30" and r["errors"] == 2
    assert r["vjoy_missing"] == ["{8B1BB390-98D1-11EF-8002-444553540000}"]


def test_lock_all_locks_each_stick_to_its_number(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    m.choices.set_lock(joysticks.stick_key(joysticks.game_sticks(m.profile("LIVE"))[0]), 1)
    assert m.lock_all("LIVE") == 4
    assert sorted(m.choices.locks.values()) == [1, 2, 3, 4, 5]


def test_cards_name_axes_the_games_way(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    _tonight(m, game)
    _gremlin(m)
    _live(m, {1: {"slider2": -0.76}, 4: {"y": 0.5}})
    m.live._event({"dev": "{I1}", "kind": "axis", "input": "slider2", "at": time.time()})
    m.live._event({"dev": "{I4}", "kind": "axis", "input": "y", "at": time.time()})
    st = {s["js"]: s for s in m.sticks("LIVE")["sticks"]}
    assert st[1]["pressed"] == "slider2" and st[1]["value"] == 12
    assert st[1]["does"] == ["Acceleration limiter"] or st[1]["does"][0].startswith("Acceleration")
    assert st[4]["wrong_axis"] == [{"input": "JS4 Y axis", "label": "Bombs - Reset HUD Range"}]
    assert "Throttle - Forward / Back" in st[2]["axes_bound"]
    assert st[3]["gremlin"]["vjoy_missing"] and st[3]["feeds"]
    # The editor listens for an axis only when DirectInput names it.
    t0 = time.time()
    m.live._event({"dev": "{I2}", "kind": "axis", "input": "y", "at": t0 + 0.01})
    assert m.pressed_input("LIVE", since=t0, kinds=["axis"])["input"] == "js2_y"
    m.live.via = "sdl"
    assert m.pressed_input("LIVE", since=t0, kinds=["axis"]) is None


def test_putback_diff_counts_defaults_as_the_game_does():
    lookup = {"v_a": {"defaults": {"js": "button3"}}, "v_b": {"defaults": {}}}.get
    now = {("m", "v_a", "js"): ("js1_button3", None, None), ("m", "v_b", "js"): ("js1_ ", None, None)}
    back: dict = {}
    # v_a: the rebind is the default; v_b: "unbound" where there is no default. Neither differs.
    assert putback.diff(now, back, None, lookup) == []


# ---------------------------------------------------------------- the talk buttons on DirectInput

class _FakeDev:
    def __init__(self, inst, name, vendor, product, buttons):
        self.instance, self.name, self.vendor, self.product, self.buttons = inst, name, vendor, product, buttons
        self.pressed: set[int] = set()
        self.xinput = False

    def read(self):
        return [None] * 8, [], [i + 1 in self.pressed for i in range(self.buttons)]


class _FakeReader:
    def __init__(self):
        self.devices = {"{A}": _FakeDev("{A}", "LEFT VPC Stick WarBRD", 0x3344, 0x80CC, 32),
                        "{B}": _FakeDev("{B}", "VPC MongoosT-50CM3", 0x3344, 0x0194, 128)}
        self.order = ["{A}", "{B}"]
        self.closed = False

    def scan(self):
        return self.order

    def pump(self):
        pass

    def close(self):
        self.closed = True


def test_talk_buttons_read_through_directinput_find_old_sdl_bindings(monkeypatch):
    from sevenhills_link import pttinput
    monkeypatch.setattr(dinput, "Reader", _FakeReader)
    d = pttinput._Dinput()
    d.r.devices["{B}"].pressed = {40}
    d.tick()
    # A binding learned with SDL in 0.34 (SDL's GUID carries vendor 0x3344, product 0x0194).
    sdl_key = "0300026144330000" + "9401" + "000000000000"
    assert d.resolve(sdl_key) == "di:{B}"
    assert d.button(sdl_key, 40) and not d.button(sdl_key, 42)
    assert d.masks() == {"di:{B}": 1 << 39}
    assert d.order("di:{A}") == 1 and d.order(sdl_key) == 2
    # A new binding keeps the USB ids, so SDL can find it again if DirectInput is turned off.
    ins = pttinput.Inputs.__new__(pttinput.Inputs)
    ins.sdl, ins._user32, ins._winmm, ins._dead_joys, ins._names = d, None, None, set(), {}
    b = pttinput.Learner(ins)._joy("di:{B}", 40)
    assert b["vid"] == 0x3344 and b["pid"] == 0x0194 and b["label"] == "Joy2 B40"
    assert ins.held({"kind": "joy", "id": "di:{B}", "button": 40, "vid": 0x3344, "pid": 0x0194})
