"""My bindings and New binding under Assist (0.50.0): the game's own file as a list and what one press would do
(game/bindlist.py), the way it is changed line by line, and the search (ui/bindfind.js).

The bindings are Costas's own LIVE file (five Virpil devices), on the desk from test_bindings_window.py."""

import copy
import json
import re
import subprocess

import pytest

from gamefix import game, home  # noqa: F401 - the fixtures
from sevenhills_link import app, bindwin
from sevenhills_link.game import bindlist, layout
from test_bindings_window import GEAR, LIST, NODE, ROLL, UI, desk, event, on, stick  # noqa: F401 - desk is a fixture

LAND = ("spaceship_movement", "v_autoland")
DOORS = ("spaceship_general", "v_toggle_all_doorlocks")
STRAFE = ("spaceship_movement", "v_strafe_left")


def longer(desk, **more) -> None:
    """The game's list with more actions in it, {action map: [action, ...]}, and the game's own N on the landing gear:
    the list these tests use is an older and shorter one."""
    c = copy.deepcopy(LIST)
    maps = {m["name"]: m for m in c["maps"]}
    next(a for a in maps[GEAR[0]]["actions"] if a["name"] == GEAR[1])["defaults"]["kb"] = "n"
    for name, actions in more.items():
        maps[name]["actions"] += [{"ui": True, "axis": False, "mode": "press", **a, "defaults": {"kb": "", "mo": "", "js": "", "gp": "", **a.get("defaults", {})}}
                                  for a in actions]
    desk.m.catalogue.load(c, "LIVE")


def rows(desk, **want) -> list[dict]:
    return [r for r in desk.api.bound("LIVE")["ok"]["rows"] if all(r[k] == v for k, v in want.items())]


def row(desk, line: tuple[str, str], prefix: str = "js") -> dict | None:
    return next(iter(rows(desk, map=line[0], action=line[1], prefix=prefix)), None)


# ------------------------------------------------------------------ My bindings

def test_everything_the_player_has_set_stands_there_once(desk):
    mine = rows(desk, src="mine")
    assert sorted(r["raw"] for r in mine) == sorted(b.input.lower() for b in desk.file().bindings if b.kind and not b.removed)
    r = row(desk, GEAR)
    assert (r["group"], r["label"], r["device"], r["input"], r["raw"], r["kind"], r["state"]) == \
        ("Flight - Movement", "Landing System (Toggle)", "js2", "button17", "js2_button17", "tap", "")
    # An axis has no press type.
    r = row(desk, ("spaceship_movement", "v_pitch"))
    assert (r["raw"], r["axis"], r["kind"]) == ("js4_y", True, "")


def test_the_games_groups_in_the_games_order(desk):
    b = desk.api.bound("LIVE")["ok"]
    place = [b["groups"].index(r["group"]) for r in b["rows"]]
    assert place == sorted(place) and b["groups"][-1] == layout.OWN
    assert b["groups"][:2] == ["Vehicles - Seats and Operator Modes", "Vehicles - Cockpit"]


def test_what_the_game_has_itself_until_it_is_changed(desk):
    keys = rows(desk, src="default", prefix="kb")
    assert keys and all(r["device"] == "keyboard" and r["raw"].startswith("kb1_") for r in keys)
    # The game's joystick defaults count on joystick 1 only, and not for what the player has set or taken off.
    sticks = rows(desk, src="default", prefix="js")
    touched = {(b.actionmap, b.action) for b in desk.file().bindings if (b.input or "").startswith("js")}
    assert sticks and {r["device"] for r in sticks} == {"js1"} and not any((r["map"], r["action"]) in touched for r in sticks)


def test_what_was_taken_off_says_what_can_be_put_back(desk):
    r = row(desk, STRAFE, "kb")
    assert (r["src"], r["raw"], r["label"]) == ("off", "kb1_a", "Strafe left (abs.)")
    # Taken off where the game has nothing of its own: there is nothing to put back, so there is no line.
    gone = {(b.actionmap, b.action, b.input[:2]) for b in desk.file().bindings if b.removed}
    assert ("vehicle_mfd", "v_mfd_interact_cycle_forwards_long", "js") in gone
    assert row(desk, ("vehicle_mfd", "v_mfd_interact_cycle_forwards_long")) is None


def test_links_own_buttons_and_a_button_with_two(desk):
    desk.put("game:abcd", 5, 60)
    own = {r["raw"]: (r["label"], r["key"]) for r in rows(desk, src="link")}
    assert own == {"js2_button7": ("Talk on active channel", "active:talk"), "js5_button42": ("Talk to the 7Net AI", "ai:talk"),
                   "js5_button60": ("Take off", "game:abcd")}
    # Autoland is held and the door locks answer at once, on the same button: holding it does both.
    assert {r["action"]: r["clash"] for r in rows(desk, raw="js1_button11")} == {"v_autoland": "hold", "v_toggle_all_doorlocks": "hold"}
    assert row(desk, GEAR)["clash"] == ""


def test_a_change_that_is_not_saved_is_marked_and_taken_back_line_by_line(desk):
    desk.api.change("LIVE", [on(*GEAR, "js2_button13")])
    desk.api.change("LIVE", [{"do": "off", "map": DOORS[0], "action": DOORS[1], "input": "js1_button11"}])
    desk.api.change("LIVE", [{"do": "game", "map": STRAFE[0], "action": STRAFE[1], "input": "kb1_a"}])
    r = row(desk, GEAR)
    assert (r["raw"], r["state"], r["was"]) == ("js2_button13", "new", "js2_button17")
    assert (row(desk, DOORS)["raw"], row(desk, DOORS)["state"]) == ("js1_button11", "gone")
    r = row(desk, STRAFE, "kb")
    assert (r["src"], r["state"], r["was_off"]) == ("default", "back", True)
    assert desk.api.undo_line("LIVE", *DOORS, "js") == {"ok": True}
    assert row(desk, DOORS)["state"] == "" and row(desk, GEAR)["state"] == "new"
    assert [c["label"] for c in desk.api.layout("LIVE")["ok"]["changes"]] == ["Landing gear", "Strafe left"]
    # Undo then takes the rest, one at a time.
    desk.api.undo("LIVE"), desk.api.undo("LIVE")
    assert desk.api.layout("LIVE")["ok"]["changes"] == [] and not [r for r in rows(desk) if r["state"]]


def test_a_key_is_set_taken_off_and_given_back_in_the_games_file(desk):
    file = lambda: {b.input for b in desk.file().bindings if (b.actionmap, b.action) == GEAR}  # noqa: E731
    longer(desk)
    desk.api.unlock(True)
    desk.api.change("LIVE", [on(*GEAR, "kb1_lalt+g")])
    assert desk.api.save("LIVE")["ok"]["written"] and file() == {"js2_button17", "kb1_lalt+g"}       # the joystick keeps its own
    r = row(desk, GEAR, "kb")
    assert (r["src"], r["device"], r["input"], r["with"], r["state"]) == ("mine", "keyboard", "lalt+g", [], "")
    desk.api.change("LIVE", [{"do": "off", "map": GEAR[0], "action": GEAR[1], "input": "kb1_lalt+g"}])
    desk.api.save("LIVE")
    assert file() == {"js2_button17", "kb1_ "} and row(desk, GEAR, "kb")["src"] == "off"
    # The game's own N again: the line goes away, so the game's default counts, also after a patch.
    assert row(desk, GEAR, "kb")["raw"] == "kb1_n"
    desk.api.change("LIVE", [{"do": "game", "map": GEAR[0], "action": GEAR[1], "input": "kb1_n"}])
    desk.api.save("LIVE")
    assert file() == {"js2_button17"} and row(desk, GEAR, "kb")["src"] == "default"


def test_without_a_file_or_a_list_there_is_still_an_answer(desk):
    assert [r["src"] for r in desk.api.bound("EPTU")["ok"]["rows"]] == ["link"] * 2
    desk.m.catalogue.data.clear(), desk.m.catalogue.index.clear(), desk.m.catalogue.pairs.clear()
    b = desk.api.bound("LIVE")["ok"]
    assert {r["group"] for r in b["rows"]} <= set(layout.AREAS) and [r["label"] for r in b["rows"] if r["raw"] == "js2_button17"] == ["Landing gear"]
    assert desk.api.choices("LIVE") == {"ok": {"groups": [], "rows": []}}


# ------------------------------------------------------------------ New binding: the list to pick from

def test_the_list_to_pick_from_is_the_games_own(desk):
    longer(desk)
    c = desk.api.choices("LIVE")["ok"]
    kinds = [k for r in c["rows"] for k in r["kinds"]]
    every = {(m["name"], a["name"]) for m in LIST["maps"] for a in m["actions"] if a["ui"] and layout.for_sticks(a["name"])}
    assert len(kinds) == len(every) and {(k["map"], k["action"]) for k in kinds} == every
    by = {(k["map"], k["action"]): (r, k) for r in c["rows"] for k in r["kinds"]}
    # 2 an axis and nothing else, 1 an axis or a button, 0 a button or a key.
    assert [by[k][1]["ax"] for k in (ROLL, STRAFE, GEAR)] == [2, 1, 0] and by[ROLL][1]["flight"] is True
    assert (by[GEAR][0]["name"], by[GEAR][1]["keys"], by[GEAR][1]["kind"]) == ("Landing System (Toggle)", "n", "tap")
    assert [k["t"] for k in by[("spaceship_missiles", "v_weapon_launch_missile")][0]["kinds"]] == ["Tap", "Hold"]
    assert {k["t"] for k in by[("spaceship_movement", "v_ifcs_speed_limiter_abs")][0]["kinds"]} == {"Absolute", "Relative"}


def test_one_thing_in_several_kinds_is_one_line(desk):
    twice = "Headlights\\n(Enable)"           # what the game calls both of them, line break and all
    longer(desk, spaceship_movement=[{"name": "v_deploy_landing_system", "label": "Landing System (Deploy)"},
                                     {"name": "v_retract_landing_system", "label": "Landing System (Retract)"}],
           lights_controller=[{"name": "v_lights_on", "label": twice}, {"name": "v_lights_off", "label": twice}],
           player=[{"name": "pc_wave_one", "label": "Wave"}, {"name": "pc_wave_two", "label": "Wave"}])
    at = {r["name"]: r for r in desk.api.choices("LIVE")["ok"]["rows"]}
    assert [(k["t"], k["action"]) for k in at["Landing System"]["kinds"]] == \
        [("Toggle", "v_toggle_landing_system"), ("Deploy", "v_deploy_landing_system"), ("Retract", "v_retract_landing_system")]
    assert [(k["t"], k["action"]) for k in at["Headlights"]["kinds"]] == [("Toggle", "v_lights"), ("Enable", "v_lights_on"), ("Disable", "v_lights_off")]
    # Two with one name and nothing to tell them apart: the action's own words do.
    assert [r["hint"] for r in desk.api.choices("LIVE")["ok"]["rows"] if r["name"] == "Wave"] == ["wave one", "wave two"]


def test_the_kinds_the_game_writes_in_a_name():
    for label, want in {"Landing System (Deploy)": ("Landing System", "Deploy"), "Throttle - Trim - Release (Long Press)": ("Throttle - Trim", "Release, long press"),
                        "Enable / Disable decoupled mode": ("Decoupled mode", "Enable / Disable"), "Pitch": ("Pitch", ""), "Look left / right": ("Look left / right", ""),
                        "Weapon Presets - Next": ("Weapon Presets - Next", ""), "Pitch Up / Down (Axis / HOTAS)": ("Pitch Up / Down (Axis / HOTAS)", "")}.items():
        assert bindlist.split_kind(label) == want, label
    assert bindlist.words_of("pc_qs_weapons_pit_primary") == "qs weapons pit primary" and bindlist.words_of("toggleHelmetState") == "toggle helmet state"


# ------------------------------------------------------------------ New binding: what is on the button, and what one press does

def look(desk, line: tuple[str, str], raw: str, kind: str | None = None) -> dict:
    return desk.api.look("LIVE", *line, raw, kind)["ok"]


def test_a_free_button_and_where_the_action_is_today(desk):
    r = look(desk, GEAR, "js2_button13")
    assert (r["on"], r["clash"], r["stop"], r["now"], r["kind"], r["was"]) == ([], "", "", "js2_button17", "tap", "tap")
    assert look(desk, GEAR, "js2_button17")["on"] == []                     # on it already: it is not in its own way


def test_what_one_press_would_do(desk):
    r = look(desk, GEAR, "js4_button31")
    assert ([(x["label"], x["src"], x["meets"]) for x in r["on"]], r["clash"]) == ([("Boost", "mine", "press")], "press")
    # A tap beside something that is held: the game keeps them apart. Said another way, it does not.
    r = look(desk, GEAR, "js1_button11")
    assert {x["label"]: x["meets"] for x in r["on"]} == {"Autoland": "", "Lock/unlock all doors": "press"}
    assert look(desk, LAND, "js2_button6")["clash"] == "hold"
    # One of Link's own is in the way too.
    assert [(x["label"], x["key"]) for x in look(desk, GEAR, "js2_button7")["on"]] == [("Talk on active channel", "active:talk")]


def test_an_axis_and_a_button_are_not_the_same(desk):
    assert look(desk, GEAR, "js4_x")["stop"] == "Landing gear takes no axis. Press a button or a key for it"
    assert look(desk, ROLL, "js2_button13")["stop"] == "Roll is an axis. Move the axis you want it on"
    assert look(desk, STRAFE, "js5_x")["stop"] == look(desk, STRAFE, "js2_button13")["stop"] == ""
    # And the engine says no as well, whatever the page does.
    assert "takes no axis" in desk.api.change("LIVE", [on(*GEAR, "js4_x")])["error"]


def test_the_same_key_on_foot_is_only_counted(desk):
    longer(desk, player=[{"name": "pc_crawl", "label": "Crawl", "defaults": {"kb": "n"}}])
    r = look(desk, DOORS, "kb1_n")
    assert r["more"] == 1 and [(x["label"], x["src"]) for x in r["on"]] == [("Landing gear", "default")]


# ------------------------------------------------------------------ waiting for one press

def test_the_first_press_of_the_right_kind_counts(desk):
    desk.m.live.events = [event(4, "x", 100.0), event(2, "button13", 101.0), event(2, "button14", 102.0)]
    press = lambda since, *kinds: desk.api.beat("LIVE", since, list(kinds))["press"]  # noqa: E731
    assert press(99.0, "button", "hat") == {"stick": "js2", "input": "button13", "at": 101.0}
    assert press(99.0, "axis") == {"stick": "js4", "input": "x", "at": 100.0}
    assert press(101.0, "button")["input"] == "button14" and press(102.0, "button") is None
    # A joystick the game has not seen has no number to bind to.
    desk.m.live.sticks.append(stick(6, "T.16000M", "044F:B10A", 16, ["x", "y"]))
    desk.m.live.events = [event(6, "button1", 103.0)]
    assert press(102.0, "button") == {"unknown": True, "at": 103.0}


def test_name_lock_and_backup_from_the_page(desk):
    key = desk.look()["js4"]["key"]
    assert desk.api.name(key, "Right hand") == {"ok": True} and desk.look()["js4"]["nick"] == "Right hand"
    before = desk.api.beat("LIVE", 0)["revision"]
    assert desk.api.lock(key, 4) == {"ok": True} and desk.look()["js4"]["lock"] == 4
    assert desk.api.beat("LIVE", 0)["revision"] != before                   # the other window sees it too
    desk.api.lock(key, None)
    assert desk.look()["js4"]["lock"] is None and "error" not in desk.api.lock_all("LIVE")
    assert [s["lock"] for s in desk.look().values()] == [1, 2, 3, 4, 5]
    assert desk.api.layout("LIVE")["ok"]["backup_at"] is None
    assert desk.api.backup_now() == {"ok": ["LIVE", "PTU"]} and desk.api.layout("LIVE")["ok"]["backup_at"]
    desk.m.running.add("LIVE")              # the game writes its files as it closes: until then there is nothing new in them
    assert desk.api.backup_now() == {"ok": ["PTU"]}


# ------------------------------------------------------------------ the frame under Assist asks through Link's main window

def test_the_frame_reaches_the_bridge_through_the_main_window(desk):
    js = app.JsApi(desk.core, False)
    assert js.bind("layout", '["LIVE"]')["ok"]["sticks"][1]["n"] == 13
    assert js.bind("change", json.dumps(["LIVE", [on(*GEAR, "js2_button13")], {}])) == {"ok": {"done": True}}
    assert js.bind("undo", '["LIVE"]') == {"ok": True} and js.bind("own")["ok"]
    assert "error" in js.bind("_change", "[]") and "error" in js.bind("nothing_like_it", "[]")
    # Nothing in the main window's own bridge is left from the editor that was there before.
    assert not [n for n in dir(app.JsApi) if n in ("game_add", "game_save", "game_check", "game_uses", "game_search", "game_find")]


# ------------------------------------------------------------------ the search (ui/bindfind.js), through node

SEARCH = r"""
const F = require(process.argv[2]), rows = JSON.parse(require('fs').readFileSync(process.argv[3], 'utf8')), out = {}
const list = rows.map(r => ({ r, find: F.make({ name: r.name, also: r.also, group: r.group, keys: r.keys.map(F.cap), on: r.on }) }))
for (const q of JSON.parse(process.argv[4])) out[q] = list.map(x => [F.score(x.find, F.split(q), q), x.r.name]).filter(x => x[0] > 0).sort((a, b) => b[0] - a[0]).map(x => x[1])
out.caps = ['lalt+n', 'n+lalt', 'np_add', 'mouse1', 'space', 'f9', 'mwheel_up'].map(F.cap)
out.keys = ['KeyG', 'Digit4', 'Numpad4', 'F12', 'F13', 'Space', 'AltLeft', 'Slash', 'ArrowUp', 'Insert'].map(F.keyOf)
out.mark = [F.mark('Landing System', F.split('gear')), F.mark('Flight Ready', F.split('ready')), F.mark('Boost', F.split('zoom'))]
console.log(JSON.stringify(out))
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_search_knows_what_players_say(tmp_path):
    def r(name, also="", group="Flight - Movement", keys=(), on=()):
        return {"name": name, "also": also, "group": group, "keys": list(keys), "on": list(on)}
    rows = [r("Landing System", "Toggle toggle landing system", keys=["n"], on=["JS2 b17"]), r("Autoland", "autoland", keys=["n"]),
            r("Request Landing", "atc request", keys=["lalt+n"]), r("Decoy - Launch", "countermeasure decoy", "Vehicles - Shields and Countermeasures", ["h"]),
            r("Noise - Launch", "countermeasure noise", "Vehicles - Shields and Countermeasures", ["j"]), r("Headlights", "Toggle v lights", "Lights", ["l"]),
            r("Cycle Master Mode", "master mode cycle", keys=["b"]), r("E.S.P. - Toggle", "ifcs esp", keys=[]), r("Increase Number of Armed Missiles", "", "Vehicles - Missiles", ["g"]),
            r("Lights On Foot", "flashlight", "On Foot - All", ["t"])]
    (tmp_path / "rows.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "search.js").write_text(SEARCH, encoding="utf-8")
    asked = ["gear", "flares", "chaff", "lights", "nav", "atc", "esp", "n", "left alt + n", "alt+n", "js2 b17", "land", "flight ready", "decoy launch", "xyzzy", "flight"]
    got = subprocess.run([NODE, str(tmp_path / "search.js"), str(UI / "bindfind.js"), str(tmp_path / "rows.json"), json.dumps(asked)],
                         capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr[-1500:]
    out = json.loads(got.stdout)
    first = {q: (out[q] or [None])[0] for q in asked}
    assert first["gear"] == "Landing System" and first["flares"] == "Decoy - Launch" and first["chaff"] == "Noise - Launch"
    assert first["nav"] == "Cycle Master Mode" and first["atc"] == "Request Landing" and first["esp"] == "E.S.P. - Toggle"
    assert set(out["lights"]) == {"Headlights", "Lights On Foot"}
    # A key finds what is on it, before what only begins with that letter. Keys held together are one thing.
    assert set(out["n"][:2]) == {"Landing System", "Autoland"} and "Noise - Launch" in out["n"]
    assert out["left alt + n"] == out["alt+n"] == ["Request Landing"]
    assert first["js2 b17"] == "Landing System" and out["xyzzy"] == []
    assert "Autoland" in out["land"] and "Landing System" in out["land"] and out["decoy launch"] == ["Decoy - Launch"]
    # "Flight" is in the name of a group: those come, but nothing that is named so is missed.
    assert "Headlights" not in out["flight"] and "Landing System" in out["flight"]
    assert out["caps"] == ["Left Alt + N", "Left Alt + N", "Num +", "Left mouse", "Space", "F9", "Wheel up"]
    # Only keys whose name is in the game's own list can be bound.
    assert out["keys"] == ["g", "4", "np_4", "f12", None, "space", None, None, "up", "insert"]
    assert out["mark"] == [["", "Landing", " System"], ["Flight ", "Ready", ""], ["Boost", "", ""]]


# ------------------------------------------------------------------ the page

def test_the_page_stands_under_assist_and_in_its_own_window():
    main, own = ((UI / f).read_text(encoding="utf-8") for f in ("index.html", "bindings.html"))
    assist = main[main.index('id="assistView"'):main.index('id="settingsView"')]
    assert assist.count('<iframe id="bindFrame"') == 1 and "'bindings.html'" in main and "contentWindow.shown(on, G.ch)" in main
    assert "HOST.pywebview.api.bind(name, JSON.stringify(a))" in own and "window.shown = (on, ch) =>" in own
    # What the frame asks the window around it for is there.
    for fn in set(re.findall(r"HOST\.(\w+)\(", own)):
        assert re.search(r"function %s\(" % fn, main), fn
    assert "openBindings" in re.findall(r"HOST\.(\w+)\(", own) and callable(app.JsApi.open_bindings)
    # The parts of Assist it can ask for: here and in the window (bindwin.BindApi.main).
    parts = set(re.findall(r"toMain\(\\?'(\w+)\\?'\)", own))
    assert parts == {"backup", "restore", "copy", "flight", "bind"} and all('"%s"' % p in bindwin.BindApi.main.__doc__ for p in parts)
    body = main[main.index("function openAssist(part) {"):main.index("async function openBindings()")]
    assert all("'%s'" % p in body for p in parts)
    assert (UI / "bindfind.js").exists() and '<script src="bindfind.js"></script>' in own
