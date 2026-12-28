"""The joysticks under Assist and in the bindings window: what is on every button (game/layout.py), changing it,
7Hills Link's own buttons, the window (bindwin.py) and the page with the drawings (ui/bindings.html, ui/joysticks.js).
The lists on the same page: test_bindlist.py.

The bindings are Costas's own LIVE file (five Virpil devices); the game's list is the one in test_press.py."""

import json
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from gamefix import FIX, game, home  # noqa: F401 - the fixtures
from sevenhills_link import api, app, bindwin, detect, voicenet
from sevenhills_link.game import actionmaps, editor, gamefiles, joysticks
from sevenhills_link.game.manager import GameSettings

UI = Path(bindwin.__file__).parent / "ui"
LIST = json.loads((FIX / "catalogue_live.json").read_text(encoding="utf-8"))
ALPHA = ["x", "y", "z", "rotx", "roty", "slider1"]
STICKS = [("VPC Panel #1", "3344:0259", 41, ["slider1", "slider2"]), ("LEFT VPC Stick WarBRD", "3344:80CC", 31, ALPHA),
          ("vJoy Device", "1234:BEAD", 128, ["x", "y"]), ("RIGHT VPC Stick WarBRD", "3344:40CC", 31, ALPHA),
          ("VPC MongoosT-50CM3", "3344:0194", 81, ["x", "y", "rotx", "roty", "rotz"])]


def guid(usb: str) -> str:
    vendor, product = usb.split(":")
    return "{%s%s-0000-0000-0000-504944564944}" % (product, vendor)


def stick(n: int, name: str, usb: str, buttons: int, axes: list) -> dict:
    return {"dev": "{I%d}" % n, "name": name, "guid": guid(usb), "vendor": int(usb[:4], 16), "product": int(usb[5:], 16),
            "buttons": buttons, "axes": axes, "hats": 0, "via": "dinput"}


def event(n: int, inp: str, at: float) -> dict:
    return {"dev": "{I%d}" % n, "kind": "hat" if inp.startswith("hat") else "button" if inp.startswith("button") else "axis",
            "input": inp, "at": at}


@pytest.fixture
def desk(home, game, monkeypatch):  # noqa: F811
    """Costas's PC as far as the window is concerned: the game's files, his sticks plugged in, Link's own
    buttons on the left stick and the throttle, and the window's bridge."""
    installs = detect.channels_in(game["root"])
    monkeypatch.setattr(detect, "running_game_folders", lambda: [])
    voice = voicenet.VoiceNets(token=lambda: None, folder=home)
    monkeypatch.setattr(voice, "_send", lambda msg: None)
    voice.server = {"enabled": True}
    voice.nets = [{"id": "command:1", "type": "command", "label": "Command"}, {"id": "squadron:2", "type": "squadron", "label": "Squadron"},
                  {"id": "direct:9", "type": "direct", "label": "Direct"}]
    prefs = SimpleNamespace(get=lambda k: {"game_backup": True, "game_cloud": False}.get(k))
    m = GameSettings(token=lambda: None, installs=lambda: installs, prefs=prefs, on_refused=lambda e: None, owner=lambda: "Test",
                     telemetry_ok=lambda ch: True, base="https://example.invalid", user_agent="test", api_module=api,
                     link_buttons=voice.joy_buttons, link_keys=voice.key_buttons)
    for ch in ("LIVE", "PTU"):
        m.catalogue.load(LIST, ch)
    monkeypatch.setattr(m.live, "_ensure", lambda: None)
    m.live.via = "dinput"
    m.live.sticks = [stick(i + 1, *s) for i, s in enumerate(STICKS)]
    m.watch_sticks(True, bindwin.WHO)

    def put(key: str, n: int, button: int) -> None:
        s = m.live.sticks[n - 1]
        voice.p["bind"][key] = {"kind": "joy", "id": "di:" + s["dev"], "button": button, "label": f"Joy{n} B{button}",
                                "name": s["name"], "vid": s["vendor"], "pid": s["product"]}
    put("active:talk", 2, 7)
    put("ai:talk", 5, 42)
    core = SimpleNamespace(game=m, voice=voice, bindings=SimpleNamespace(items={"abcd": {"name": "Take off"}}))
    d = SimpleNamespace(m=m, voice=voice, core=core, api=bindwin.BindApi(core), game=game, put=put)
    d.look = lambda ch="LIVE": {s["id"]: s for s in d.api.layout(ch)["ok"]["sticks"]}
    d.on = lambda sid, inp, ch="LIVE": [x["short"] for x in d.look(ch)[sid]["inputs"].get(inp, {"items": []})["items"]
                                        if x["src"] != "default"]
    d.file = lambda ch="LIVE": actionmaps.parse((game[ch] / gamefiles.ACTIONMAPS).read_bytes())
    d.bound = lambda action, ch="LIVE": next((b.input for b in d.file(ch).bindings if b.action == action and b.kind == "joystick"), None)
    return d


def on(actionmap: str, action: str, inp: str, kind: str | None = None) -> dict:
    return {"do": "on", "map": actionmap, "action": action, "input": inp} | ({"kind": kind} if kind else {})


def off(actionmap: str, action: str, js: int) -> dict:
    return {"do": "off", "map": actionmap, "action": action, "js": js}


GEAR = ("spaceship_movement", "v_toggle_landing_system")
ROLL = ("spaceship_movement", "v_roll")


# ------------------------------------------------------------------ what is on every button

def test_every_joystick_with_what_is_on_it(desk):
    r = desk.api.layout("LIVE")["ok"]
    assert [(s["id"], s["n"]) for s in r["sticks"]] == [("js1", 14), ("js2", 13), ("js3", 2), ("js4", 24), ("js5", 9)]
    assert all(s["plugged"] is True for s in r["sticks"]) and r["reading"] is True and r["has_list"] is True
    s = {s["id"]: s for s in r["sticks"]}
    assert (s["js4"]["usb"], s["js4"]["buttons"], s["js4"]["virtual"], s["js3"]["virtual"]) == ("3344:40CC", 31, False, True)
    trigger = s["js4"]["inputs"]["button4"]
    assert [x["area"] for x in trigger["items"]] == ["Weapons", "Missiles", "Scanning"] and trigger["clash"] == ""
    assert trigger["note"] == "One button, three actions. What you are doing decides: guns, missiles or scanning."
    assert r["changes"] == r["waiting"] == [] and r["error"] is None and r["live_unlocked"] is False
    assert r["kinds"] == ["tap", "press", "hold", "while", "double"] and [c["channel"] for c in r["channels"]] == ["LIVE", "PTU"]


def test_a_clash_says_what_happens_and_the_way_out(desk):
    b = desk.look()["js1"]["inputs"]["button11"]
    assert b["clash"] == "hold" and b["note"] == "Holding it does both: Lock/unlock all doors as you press, Autoland a moment later."
    f = b["fix"]
    assert f == {"text": "Set Lock/unlock all doors to Tap", "map": "spaceship_general", "action": "v_toggle_all_doorlocks", "kind": "tap"}
    assert {x["short"]: x["hint"] for x in b["items"]} == {"Autoland": "hold", "Lock/unlock all doors": "press"}
    assert desk.api.change("LIVE", [on(f["map"], f["action"], "js1_button11", f["kind"])]) == {"ok": {"done": True}}
    b = desk.look()["js1"]["inputs"]["button11"]
    assert b["clash"] == "" and b["note"] == "A tap does one, holding it does the other. The game keeps them apart."


def test_a_tap_and_a_hold_on_one_button_is_no_clash(desk):
    b = desk.look()["js2"]["inputs"]["button6"]
    assert b["clash"] == "" and {x["short"]: x["hint"] for x in b["items"]} == {"Master mode": "tap", "Quantum drive engage": "hold"}


def test_the_games_defaults_count_on_joystick_one_only(desk):
    s = desk.look()
    src = lambda sid: {x["src"] for v in s[sid]["inputs"].values() for x in v["items"]}  # noqa: E731
    assert "default" in src("js1") and all("default" not in src(j) for j in ("js2", "js3", "js4", "js5"))
    every = [(x["map"], x["action"]) for v in s["js1"]["inputs"].values() for x in v["items"] if x["src"] == "default"]
    mine = {(b.actionmap, b.action) for b in desk.m.profile("LIVE").bindings if b.kind == "joystick"}
    assert every and not any(a in mine or a[1].endswith("_mouse") or a[1].startswith("gp_") for a in every)
    # Pitch is his own in the ship, and still the game's in a ground vehicle.
    assert ("spaceship_movement", "v_pitch") in mine and ("vehicle_driver", "v_pitch") in every


def test_links_own_buttons_stand_with_the_games(desk):
    s = desk.look()
    x = s["js2"]["inputs"]["button7"]["items"]
    assert [(i["src"], i["short"], i["area"], i["key"]) for i in x] == [("link", "Talk on active channel", "7Hills Link", "active:talk")]
    assert [i["short"] for i in s["js5"]["inputs"]["button42"]["items"] if i["src"] == "link"] == ["Talk to the 7Net AI"]
    # The member's own name for a binding under Assist, not its id.
    desk.put("game:abcd", 5, 60)
    assert desk.on("js5", "button60") == ["Take off"]


def test_two_buttons_held_together_stand_under_the_last_one(desk):
    p = desk.game["LIVE"] / gamefiles.ACTIONMAPS
    p.write_text(p.read_text(encoding="utf-8").replace('input="js2_button17"', 'input="js2_button3+button17"'), encoding="utf-8")
    x = desk.look()["js2"]["inputs"]["button17"]["items"][0]
    assert x["with"] == ["button3"] and x["short"] == "Landing gear"
    assert "button3" not in desk.look()["js2"]["inputs"]


def test_a_number_with_no_joystick_and_a_joystick_the_game_has_not_seen(desk):
    p = desk.game["LIVE"] / gamefiles.ACTIONMAPS
    p.write_text(p.read_text(encoding="utf-8").replace('input="js2_button17"', 'input="js7_button17"'), encoding="utf-8")
    desk.m.live.sticks.append(stick(6, "T.16000M", "044F:B10A", 16, ["x", "y", "rotz", "slider1"]))
    s = desk.look()
    assert s["js7"]["ghost"] is True and [x["short"] for x in s["js7"]["inputs"]["button17"]["items"]] == ["Landing gear"]
    new = s["dev:{I6}"]
    assert (new["js"], new["usb"], new["buttons"], new["n"], new["plugged"]) == (None, "044F:B10A", 16, 0, True)
    # Unplugged is told apart from "Link cannot read joysticks now".
    desk.m.live.sticks = desk.m.live.sticks[1:]
    assert desk.look()["js1"]["plugged"] is False
    desk.m.watch_sticks(False, bindwin.WHO)
    assert desk.look()["js1"]["plugged"] is None


def test_without_the_games_list_the_bindings_still_show(desk):
    desk.m.catalogue.data.clear(), desk.m.catalogue.index.clear(), desk.m.catalogue.pairs.clear()
    r = desk.api.layout("LIVE")["ok"]
    assert r["has_list"] is False and r["kinds"] == [] and r["sticks"][3]["n"] == 24
    # It does not guess at clashes then: it cannot know which of them is held and which is tapped.
    b = r["sticks"][0]["inputs"]["button11"]
    assert b["clash"] == "" and b["fix"] is None and "does not have the game's own list yet" in b["note"]
    assert desk.api.change("LIVE", [on(*GEAR, "js2_button13", "tap")])["error"]


def test_a_channel_that_is_not_installed_or_has_no_file(desk):
    assert desk.api.layout("EPTU")["ok"]["error"] and desk.api.layout("EPTU")["ok"]["sticks"][0]["js"] is None
    (desk.game["PTU"] / gamefiles.ACTIONMAPS).unlink()
    r = desk.api.layout("PTU")["ok"]
    assert r["saved_at"] is None and r["error"] is None and [s["js"] for s in r["sticks"]] == [None] * 5
    assert desk.api.change("PTU", [on(*GEAR, "js2_button13")])["error"].startswith("Star Citizen has not saved any bindings in PTU yet")


# ------------------------------------------------------------------ changing it

def test_an_action_moves_and_nothing_is_written_before_save(desk):
    before = (desk.game["LIVE"] / gamefiles.ACTIONMAPS).read_bytes()
    assert desk.api.change("LIVE", [on(*GEAR, "js2_button13")]) == {"ok": {"done": True}}
    s = desk.look()["js2"]["inputs"]
    assert "button17" not in s and [(x["short"], x["draft"]) for x in s["button13"]["items"]] == [("Landing gear", True)]
    r = desk.api.layout("LIVE")["ok"]
    assert [(c["label"], c["before"], c["after"]) for c in r["changes"]] == [("Landing gear", "js2_button17", "js2_button13")]
    assert (desk.game["LIVE"] / gamefiles.ACTIONMAPS).read_bytes() == before


def test_a_press_type_the_player_chose_moves_with_the_action(desk):
    doors = ("spaceship_general", "v_toggle_all_doorlocks")
    desk.api.change("LIVE", [on(*doors, "js1_button11", "double")])
    desk.api.change("LIVE", [on(*doors, "js2_button13")])
    x = desk.look()["js2"]["inputs"]["button13"]["items"][0]
    assert (x["short"], x["kind"], x["own_kind"]) == ("Lock/unlock all doors", "double", "press")
    # Back to the action's own: no press type of its own is written, so the game's counts, also after a patch.
    desk.api.change("LIVE", [on(*doors, "js2_button13", "press")])
    assert [(c.input, c.mode, c.multitap) for c in desk.m.pending.draft["LIVE"]] == [("js2_button13", None, None)]
    assert "Press" in desk.api.layout("LIVE")["ok"]["changes"][0]["after_press"]


def test_a_flight_control_asks_for_its_word(desk):
    ask = desk.api.change("LIVE", [off(*ROLL, 4)])["ok"]["ask"]
    assert ask["word"] == "ROLL" and "no stick left" in ask["text"]
    assert desk.on("js4", "z") == ["Roll"]                                  # nothing happened yet
    assert desk.api.change("LIVE", [off(*ROLL, 4)], {ask["key"]: "yaw"})["ok"].get("ask")
    assert desk.api.change("LIVE", [off(*ROLL, 4)], {ask["key"]: "roll"}) == {"ok": {"done": True}}
    assert desk.on("js4", "z") == []
    # The yes was given: Check and save does not ask for the same word again.
    ck = desk.api.check("LIVE")["ok"]
    assert ck["missing"] == [] and ck["stops"] == 0


def test_undo_goes_one_step_at_a_time_back_to_nothing(desk):
    desk.api.change("LIVE", [on(*GEAR, "js2_button13")])
    desk.api.change("LIVE", [on(*GEAR, "js2_button14")])
    desk.api.change("LIVE", [off("seat_general", "v_toggle_all_doorlocks", 1), on(*GEAR, "js1_button11")])
    assert [desk.api.undo("LIVE") for _ in range(1)] and desk.on("js2", "button14") == ["Landing gear"]
    desk.api.undo("LIVE")
    assert desk.on("js2", "button13") == ["Landing gear"]
    desk.api.undo("LIVE")
    assert desk.api.layout("LIVE")["ok"]["changes"] == [] and desk.on("js2", "button17") == ["Landing gear"]
    # A change made in the other window goes too, one at a time.
    desk.m.pending.add("LIVE", editor.Change(*GEAR, "js2_button13"))
    desk.api.undo("LIVE")
    assert desk.api.layout("LIVE")["ok"]["changes"] == []


def test_save_needs_live_unlocked_and_can_be_put_back(desk):
    desk.api.change("LIVE", [on(*GEAR, "js2_button13", "tap")])
    assert "error" in desk.api.save("LIVE", [])
    assert desk.bound("v_toggle_landing_system") == "js2_button17"
    assert "error" not in desk.api.unlock(True) and desk.api.layout("LIVE")["ok"]["live_unlocked"] is True
    r = desk.api.save("LIVE", [])["ok"]
    assert r["written"] and not r["waiting"] and desk.bound("v_toggle_landing_system") == "js2_button13"
    w = desk.api.layout("LIVE")["ok"]["last_write"]
    assert w["n"] == 1 and desk.api.undo_write(w["id"])["ok"]
    assert desk.bound("v_toggle_landing_system") == "js2_button17"


def test_while_the_game_runs_it_waits_and_can_be_taken_back(desk, monkeypatch):
    monkeypatch.setattr(desk.m, "game_running", lambda ch: True)
    desk.api.unlock(True)
    desk.api.change("LIVE", [on(*GEAR, "js2_button13")])
    r = desk.api.save("LIVE", [])["ok"]
    assert r["waiting"] and not r["written"] and desk.bound("v_toggle_landing_system") == "js2_button17"
    now = desk.api.layout("LIVE")["ok"]
    assert [c["after"] for c in now["waiting"]] == ["js2_button13"] and now["changes"] == []
    assert desk.on("js2", "button13") == ["Landing gear"]                   # shown as it will be
    desk.api.drop_waiting("LIVE")
    assert desk.api.layout("LIVE")["ok"]["waiting"] == [] and desk.on("js2", "button17") == ["Landing gear"]


# ------------------------------------------------------------------ 7Hills Link's own buttons

def test_own_buttons_are_set_at_once_and_undone(desk):
    names = {o["key"]: o["name"] for o in desk.api.own()["ok"]}
    assert names["active:talk"] == "Talk on active channel" and names["game:abcd"] == "Take off" and "direct:9" not in names
    assert desk.api.own_set("LIVE", "js5", 60, "game:abcd") == {"ok": {"done": True}}
    b = desk.voice.button_of("game:abcd")
    assert (b["kind"], b["id"], b["button"], b["vid"], b["pid"]) == ("joy", "di:{I5}", 60, 0x3344, 0x0194)
    assert desk.api.layout("LIVE")["ok"]["changes"] == []                   # nothing to save in the game's file
    assert desk.api.own_undo() == {"ok": True} and desk.voice.button_of("game:abcd") is None
    desk.api.own_off("active:talk")
    assert desk.on("js2", "button7") == []
    desk.api.own_undo()
    assert desk.on("js2", "button7") == ["Talk on active channel"]


def test_an_own_button_that_is_taken_asks_first(desk):
    r = desk.api.own_set("LIVE", "js2", 7, "ai:talk")["ok"]
    assert r == {"taken": "Talk on active channel", "key": "active:talk"} and desk.on("js2", "button7") == ["Talk on active channel"]
    assert desk.api.own_set("LIVE", "js2", 7, "ai:talk", True) == {"ok": {"done": True}}
    assert desk.on("js2", "button7") == ["Talk to the 7Net AI"] and desk.voice.button_of("active:talk") is None
    desk.api.own_undo()
    assert desk.on("js2", "button7") == ["Talk on active channel"] and desk.on("js5", "button42") == ["Talk to the 7Net AI"]
    # In the place of the one that is there: no question.
    assert desk.api.own_set("LIVE", "js2", 7, "ai:talk", False, "active:talk") == {"ok": {"done": True}}


def test_an_own_button_needs_the_joystick_itself(desk):
    desk.m.live.sticks = [s for s in desk.m.live.sticks if s["dev"] != "{I5}"]
    assert "Plug the joystick in" in desk.api.own_set("LIVE", "js5", 60, "game:abcd")["error"]
    desk.m.live.via = "winmm"           # no DirectInput: the voice engine could not find the stick again
    assert "error" in desk.api.own_set("LIVE", "js2", 13, "game:abcd")


# ------------------------------------------------------------------ hearing the sticks

def test_the_window_and_the_main_one_listen_without_stopping_each_other(desk):
    m = desk.m
    m.watch_sticks(True)
    m.watch_sticks(False, bindwin.WHO)
    assert m.live.want is True
    m.watch_sticks(False)
    assert m.live.want is False
    m.watch_sticks(True, bindwin.WHO)
    m.watch_sticks(False)
    assert m.live.want is True
    m.live.stop()
    assert m.live.want is False and not m.live.watchers


def test_beat_says_what_was_pressed_and_when_to_read_again(desk):
    first = desk.api.beat("LIVE", 0)
    assert first["press"] is None and first["revision"] == desk.api.layout("LIVE")["ok"]["revision"]
    desk.m.live.events = [event(2, "hat1_up", 99.0), event(4, "button12", 100.0), event(4, "x", 101.0)]
    assert desk.api.beat("LIVE", 0)["press"] == {"stick": "js4", "input": "button12", "at": 100.0}      # an axis is not followed
    assert desk.api.beat("LIVE", 100.0)["press"] is None
    assert desk.api.beat("LIVE", 0)["revision"] == first["revision"]
    desk.api.change("LIVE", [on(*GEAR, "js2_button13")])
    second = desk.api.beat("LIVE", 0)["revision"]
    assert second != first["revision"]
    desk.api.own_off("active:talk")
    assert desk.api.beat("LIVE", 0)["revision"] != second
    # Minimized: nothing is read, nothing is asked for.
    assert bindwin.BindApi(desk.core, SimpleNamespace(asleep=True)).beat("LIVE", 0) == {"asleep": True}


# ------------------------------------------------------------------ the axes, live (0.53.0)

def moved(desk, n: int, **axes) -> None:
    """What the thread that reads the joysticks does with one reading."""
    desk.m.live.axes["{I%d}" % n] = axes
    desk.m.live._reached({"{I%d}" % n: axes})


def test_an_axis_says_what_it_gives_and_how_far_it_has_been(desk):
    for x in (0.0, -1.0, 0.86, -0.12345):
        moved(desk, 2, x=x, y=0.0)
    assert desk.api.axes("{I2}") == {"now": {"x": -0.123, "y": 0.0}, "reach": {"x": [-1.0, 0.86], "y": [0.0, 0.0]}}
    assert desk.api.axes("{I4}") == desk.api.axes(None) == desk.api.axes("nothing") == {}
    # With the beat it comes for the joystick that is looked at, and only when it is asked for.
    assert desk.api.beat("LIVE", 0, None, "{I2}")["axes"]["now"]["x"] == -0.123 and "axes" not in desk.api.beat("LIVE", 0)
    asleep = bindwin.BindApi(desk.core, SimpleNamespace(asleep=True))
    assert asleep.axes("{I2}") == {} and asleep.beat("LIVE", 0, None, "{I2}") == {"asleep": True}


def test_how_far_begins_again_when_somebody_comes_to_look(desk):
    moved(desk, 2, x=1.0)
    desk.m.watch_sticks(True)                    # one more looks: nothing is forgotten
    assert desk.api.axes("{I2}")["reach"] == {"x": [1.0, 1.0]}
    for who in ((), (bindwin.WHO,)):
        desk.m.watch_sticks(False, *who)
    assert desk.api.axes("{I2}") == {}           # nobody looks: the reading is slow and says nothing
    desk.m.watch_sticks(True, bindwin.WHO)
    assert desk.api.axes("{I2}") == {"now": {"x": 1.0}, "reach": {}}


def test_axes_are_only_shown_when_they_have_the_games_names(desk):
    moved(desk, 2, x=.5)
    desk.m.live.via = "sdl"
    assert desk.api.axes("{I2}") == {}


def test_an_axis_brings_the_players_own_curve(desk):
    on_y = [x for x in desk.look()["js2"]["inputs"]["y"]["items"] if x["src"] == "mine"]
    assert [x["short"] for x in on_y] == ["Throttle"] and on_y[0]["inverted"] and on_y[0]["dead"] is None
    assert on_y[0]["curve"][0] == [0, 0] and on_y[0]["curve"][1] == [.1265, .073]
    assert [x["curve"] for x in desk.look()["js4"]["inputs"]["y"]["items"] if x["src"] == "mine"] == [None]
    assert all("curve" in x and "dead" in x for s in desk.look().values() for v in s["inputs"].values() for x in v["items"])


# ------------------------------------------------------------------ the order they are shown in

def test_the_order_they_are_shown_in_is_remembered_and_only_for_show(desk):
    path = desk.game["LIVE"] / gamefiles.ACTIONMAPS
    before, look, seen = path.read_bytes(), desk.api.layout("LIVE")["ok"], desk.api.layout("LIVE")["ok"]["revision"]
    keys = [s["key"] for s in look["sticks"]]
    assert look["order"] == []
    assert desk.api.order(keys[::-1] + [keys[0], 7, "", "x" * 201]) == {"ok": True}
    after = desk.api.layout("LIVE")["ok"]
    assert after["order"] == keys[::-1] and after["revision"] != seen          # the other page notices it with its beat
    assert [(s["js"], s["key"]) for s in after["sticks"]] == [(s["js"], s["key"]) for s in look["sticks"]]
    assert path.read_bytes() == before and not desk.m.pending.draft.get("LIVE")
    desk.api.name(keys[0], "Panel")
    assert joysticks.Choices(desk.m.choices.path).order == keys[::-1]
    desk.api.order(None)
    assert joysticks.Choices(desk.m.choices.path).order == [] and joysticks.Choices(desk.m.choices.path).nicks[keys[0]] == "Panel"
    assert [joysticks.clean_order(v) for v in (None, "ab", {"a": 1})] == [[], [], []]


# ------------------------------------------------------------------ how a stick is numbered

def test_how_a_joystick_is_numbered_is_remembered(desk):
    key = desk.look()["js4"]["key"]
    assert desk.api.numbers(key, {"as": "newer", "own": {"4": "5", "5": "4", "7": "7", "<b>": "1", "8": "x y"}}) == {"ok": True}
    assert desk.look()["js4"]["numbers"] == {"as": "newer", "own": {"4": "5", "5": "4"}}
    assert joysticks.Choices(desk.m.choices.path).numbers[key]["as"] == "newer"
    desk.api.name(key, "Right hand")
    assert joysticks.Choices(desk.m.choices.path).numbers[key]["own"] == {"4": "5", "5": "4"}
    desk.api.numbers(key, None)
    assert desk.look()["js4"]["numbers"] is None and joysticks.Choices(desk.m.choices.path).nicks[key] == "Right hand"
    assert [joysticks.clean_numbers(v) for v in (None, [], {"as": "other"})] == [None, None, None]
    assert joysticks.clean_numbers({"as": "plain", "own": 4}) == {"as": "plain", "own": {}}      # the member says: as drawn


# ------------------------------------------------------------------ the window

class Events:
    def __init__(self):
        self.fns = {}

    def __getattr__(self, name):
        return Hook(self.fns.setdefault(name, []))


class Hook:
    def __init__(self, fns):
        self.fns = fns

    def __iadd__(self, fn):
        self.fns.append(fn)
        return self


def fake_webview(monkeypatch, fail=None):
    made = []

    def create_window(title, **kw):
        if fail:
            raise RuntimeError(fail)
        w = SimpleNamespace(title=title, kw=kw, events=Events(), calls=[])
        for n in ("restore", "show", "destroy"):
            setattr(w, n, lambda n=n: w.calls.append(n))
        made.append(w)
        return w
    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace(create_window=create_window))
    return made


def test_the_window_opens_once_and_reads_the_sticks_only_while_it_is_seen(desk, monkeypatch):
    made = fake_webview(monkeypatch)
    desk.m.watch_sticks(False, bindwin.WHO)
    w = bindwin.BindingsWindow(desk.core, made.append)
    w.open()
    assert w.is_open and desk.m.live.want and made[0].title == bindwin.TITLE
    assert Path(made[0].kw["url"]).name == "bindings.html" and Path(made[0].kw["url"]).exists()
    w.open()
    assert len(made) == 1 and made[0].calls == ["restore", "show"]
    fire = lambda name: [fn() for fn in made[0].events.fns[name]]  # noqa: E731
    fire("minimized")
    assert not desk.m.live.want and made[0].kw["js_api"].beat("LIVE", 0) == {"asleep": True}
    fire("restored")
    assert desk.m.live.want
    made[0].kw["js_api"].main("restore")                        # what only Link's main window has
    assert made[-1] == "restore"
    fire("closed")
    assert not w.is_open and not desk.m.live.want
    w.open()
    w.close()
    assert made[-1].calls == ["destroy"] and not desk.m.live.want


def test_the_window_goes_back_to_where_it_was_left(desk, monkeypatch):
    fake_webview(monkeypatch)
    moved, screens = [], [{"rect": (0, 0, 1920, 1080), "work": (0, 0, 1920, 1040)}]
    monkeypatch.setattr(bindwin.edgekit, "monitors", lambda: screens)
    monkeypatch.setattr(bindwin.edgekit, "window_rect", lambda hwnd: (240, 80, 1680, 1000))
    monkeypatch.setattr(bindwin.edgekit, "move_window", lambda hwnd, rect: moved.append(rect))
    w = bindwin.BindingsWindow(desk.core)
    w._put(None)
    assert moved == []                                          # nothing kept: it stays where Windows put it
    w._put((100, 50, 1300, 850))
    assert moved == [(100, 50, 1300, 850)]
    w._put((4000, 50, 5200, 850))                               # that screen is gone
    assert len(moved) == 1
    # What is kept is read before the window is there, since a new window's own moves are kept too.
    w._window = object()
    w._keep()
    assert w._place() == (240, 80, 1680, 1000)


def test_a_window_that_does_not_open_says_why(desk, monkeypatch):
    fake_webview(monkeypatch, "no WebView2")
    w = bindwin.BindingsWindow(desk.core)
    js = app.JsApi(desk.core, SimpleNamespace())
    js._bindings = w
    assert js.open_bindings() == {"ok": False, "error": "no WebView2"}
    made = fake_webview(monkeypatch)
    assert js.open_bindings() == {"ok": True, "error": None} and made


def test_the_window_is_put_where_it_can_be_seen():
    work = (0, 0, 1920, 1040)
    assert bindwin.fit((100, 100, 1540, 1020), work) == (100, 100, 1540, 1020)
    assert bindwin.fit((1200, 400, 2640, 1320), work) == (480, 120, 1920, 1040)          # sticks out: moved in
    assert bindwin.fit((0, 0, 1440, 920), (0, 0, 1366, 728)) == (0, 0, 1366, 728)        # a small screen: made smaller
    screens = [{"rect": (0, 0, 1920, 1080), "work": work}, {"rect": (1920, 0, 4480, 1440), "work": (1920, 0, 4480, 1400)}]
    assert bindwin.home_screen((2000, 100, 3440, 1020), screens) == (1920, 0, 4480, 1400)
    assert bindwin.home_screen((-1300, 100, 140, 1020), screens) == work and bindwin.home_screen((0, 0, 1, 1), []) is None


def test_the_bridge_never_throws_and_hides_what_is_inside(desk):
    assert "error" in desk.api.change("LIVE", [{"do": "on"}]) and "error" in desk.api.change("LIVE", [])
    assert "error" in desk.api.change("LIVE", [on(*GEAR, "js2_button13", "sideways")])
    assert "error" in desk.api.undo_write("nothing") and desk.api.check("NOWHERE")["ok"]["rows"] == []
    assert all(n.startswith("_") for n in vars(desk.api))


# ------------------------------------------------------------------ the page

def page() -> str:
    return (UI / "bindings.html").read_text(encoding="utf-8")


def test_the_page_only_calls_what_the_bridge_has():
    js = page()
    asked = set(re.findall(r"\b(?:api|call)\('(\w+)'", js))
    have = {n for n in dir(bindwin.BindApi) if not n.startswith("_")}
    assert asked <= have, asked - have
    assert have - asked == set(), have - asked


def test_every_part_of_the_page_that_is_painted_is_there():
    html = page()
    ids = set(re.findall(r'\bid="([\w-]+)"', html))
    used = set(re.findall(r"(?:\$|show)\('([\w-]+)'", html))
    assert used <= ids | {"word", "askGo", "ckSave", "nick", "nPress", "nAdd"}, used - ids
    calls = set(re.findall(r'on(?:click|input|change)="(\w+)\(', html))
    assert all(re.search(r"function " + n + r"\(|const " + n + r" =", html) for n in calls), calls
    assert '<script src="joysticks.js"></script>' in html
    assert "7Net Link" not in html and "7Link" not in html
    # Nothing is loaded from the outside: the fonts are Link's own files, as in the main window (test_ui_offline.py).
    assert not re.findall(r'(?:src|href)="(https?://[^/"]+)', html) and 'href="fonts/fonts.css"' in html


# ------------------------------------------------------------------ the drawings (ui/joysticks.js), through node

NODE = shutil.which("node")
CHECK = r"""
const J = require(process.argv[2]), out = { problems: [] }, say = (...a) => out.problems.push(a.join(' '))
const GLYPHS = 'udrlpqabxy'
for (const id of Object.keys(J.USB)) if (!J.DEV[J.USB[id]]) say(id, 'has no drawing:', J.USB[id])
for (const k of Object.keys(J.DEV)) {
  const d = J.DEV[k], s = { usb: '', inputs: {}, axes: [], numbers: null }, l = J.layers(k)
  if (!(d.w > 100 && d.h > 100 && J.title(k) && (l.back + l.body + l.front).includes('<'))) say(k, 'is not a whole drawing')
  if (new Set(d.parts.map(p => p.name)).size !== d.parts.length) say(k, 'has two controls with one name')
  for (const p of d.parts) {
    const rows = p.rows.map(r => String(r[0]))
    if (p.rows.some(r => !GLYPHS.includes(r[1]))) say(k, p.name, 'has a sign the page cannot draw')
    if (p.lit.some(z => !/^M\d$/.test(z[0]) && !rows.includes(String(z[0])))) say(k, p.name, 'lights something it has no row for')
    if (rows.some(r => !p.lit.some(z => String(z[0]) === r))) say(k, p.name, 'has a row that never lights')
  }
  for (const as of ['plain', 'newer']) {
    const w = J.wiring(k, { ...s, numbers: { as, own: {} } }), seen = {}
    for (const [place, mode] of J.places(k)) {
      const i = w.of(place, mode)
      if (as === 'plain' && !i) say(k, 'place', place, 'has no input')
      if (i && !/^(button([1-9]|[1-9]\d|1[01]\d|12[0-8])|x|y|z|rot[xyz]|slider[12]|hat1_(up|down|left|right))$/.test(i)) say(k, place, 'is wired to', i)
      if (i && seen[i] && seen[i] !== place + '/' + mode) say(k, as, i, 'sits in two places:', seen[i], place)
      if (i) { seen[i] = place + '/' + mode; const at = w.at(i); if (!at || at.place !== place) say(k, as, i, 'is not found again') }
    }
  }
}
const alpha = { usb: '3344:40CC', virtual: false, inputs: {}, axes: [], numbers: null }
out.known = ['3344:40CC', '3344:80CC', '3344:0194', '3344:0259', '231D:0200', '044F:B10A', '044F:B687', '044F:0422'].map(usb => J.drawing({ usb }))
out.unknown = J.drawing({ usb: '16D0:12F7' }) || null
out.wrong = J.teach('alpha', alpha, '4', 0, 'button5')
out.same = J.teach('alpha', alpha, '4', 0, 'button4').how
const swapped = J.wiring('alpha', { ...alpha, numbers: out.wrong.numbers })
out.after = [swapped.of('4', 0), swapped.at('button4') && swapped.at('button4').place]
console.log(JSON.stringify(out))
"""


def drawn(tmp_path, script: str) -> dict:
    """What a script answers about the drawings."""
    f = tmp_path / "ask.js"
    f.write_text(script, encoding="utf-8")
    r = subprocess.run([NODE, str(f), str(UI / "joysticks.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_every_drawing_can_be_shown_and_every_button_on_it_found(tmp_path):
    out = drawn(tmp_path, CHECK)
    assert out["problems"] == []
    assert all(out["known"]) and len(set(out["known"])) == 8 and out["unknown"] is None
    assert out["same"] == "same" and out["wrong"]["how"] in ("swap", "all")
    assert out["after"][0] == "button5" and out["after"][1] != "4"


LEFT = r"""
const J = require(process.argv[2]), out = {}, stick = numbers => ({ usb: '', inputs: {}, axes: [], numbers })
const on = (key, input, numbers = null) => {
  const at = J.wiring(key, stick(numbers)).at(input)
  return at && J.DEV[key].parts.find(p => p.rows.some(r => String(r[0]) === at.place)).name
}
out.left = [on('alphaL', 'button6'), on('alphaL', 'button12')]
out.right = [on('alpha', 'button6'), on('alpha', 'button12')]
out.hats = [on('alphaL', 'button7'), on('alphaL', 'button13')]
out.hats_right = [on('alpha', 'button7'), on('alpha', 'button13')]
out.newer = ['alpha', 'alphaL'].map(k => [on(k, 'button6', { as: 'newer', own: {} }), on(k, 'button17', { as: 'newer', own: {} })])
// what Wrong button lights up? kept on a PC before this was put right
out.shown = [on('alphaL', 'button6', { as: 'plain', own: { 6: '12', 12: '6' } }), on('alphaL', 'button12', { as: 'plain', own: { 6: '12', 12: '6' } })]
out.others = J.places('alphaL').filter(([p, m]) => J.wiring('alphaL', stick(null)).of(p, m) !== J.wiring('alpha', stick(null)).of(p, m)).map(p => p[0]).sort()
console.log(JSON.stringify(out))
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_what_has_traded_numbers_on_a_left_alpha(tmp_path):
    # The red and the black button were seen on a real one 2026-12-23: 6 and 12 lit each other's place. The two hats on the
    # head and the wheel's two presses go by three maps that owners have made. The rest is numbered as on the right one.
    out = drawn(tmp_path, LEFT)
    assert out["left"] == ["Red button", "Push button"] and out["right"] == ["Push button", "Red button"]
    assert out["newer"] == [["Red button", "Push button"]] * 2          # Virpil's newer numbering has both hands alike
    assert out["shown"] == out["left"]                                  # who had shown Link already is not turned back
    assert out["others"] == ["10", "11", "12", "13", "14", "15", "16", "17", "21", "22", "6", "7", "8", "9"]
    assert out["hats"] == ["Top hat", "Centre hat"] and out["hats_right"] == ["Centre hat", "Top hat"]


SOLR = r"""
const J = require(process.argv[2]), out = {}, stick = (inputs = {}, numbers = null) => ({ usb: '', inputs, axes: [], numbers })
const mine = { items: [{ src: 'mine' }] }, std = { items: [{ src: 'default' }] }
const on = (key, s, input) => {
  const at = J.wiring(key, s).at(input), p = at && J.DEV[key].parts.find(p => p.rows.some(r => String(r[0]) === at.place))
  return p ? p.name + ', ' + p.rows.find(r => String(r[0]) === at.place)[2] : null
}
for (const key of ['solr', 'solrL']) {
  const ways = [30, 31, 32, 33, 34, 40, 41, 42, 43, 44].map(n => 'button' + n)
  out[key] = {
    title: J.title(key), word: J.word(key),
    hats: ways.map(i => on(key, stick(), i)), pov: ['up', 'right', 'down', 'left'].map(w => on(key, stick(), 'hat1_' + w)),
    // The PoV hat turned off in Thrustmaster's control panel, as the bindings show it.
    off: ways.map(i => on(key, stick(key === 'solr' ? { button42: mine } : { button32: mine }), i)),
    both: J.guess(key, stick({ button42: mine, button32: mine, hat1_up: mine })), std: J.guess(key, stick({ button42: std, button32: std })),
    side: Object.fromEntries(J.DEV[key].parts.map(p => [p.name, p.side])),
  }
}
out.taught = [J.teach('solr', stick(), 'PU', 0, 'button42'), J.teach('solrL', stick(), 'PU', 0, 'button32'), J.teach('solrL', stick(), 'PU', 0, 'button42')]
console.log(JSON.stringify(out))
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_sol_r_has_the_makers_numbers_in_either_hand(tmp_path):
    # From the maker's manual: the head and the base are the same for both hands, and one of the two hats is the PoV hat.
    out = drawn(tmp_path, SOLR)
    left = ["Left hat, press", "Left hat, left", "Left hat, up", "Left hat, right", "Left hat, down"]
    right = [x.replace("Left hat", "Right hat") for x in left]
    assert out["solr"]["hats"] == left + [right[0], None, None, None, None] and out["solrL"]["hats"] == [left[0], None, None, None, None] + right
    assert out["solr"]["pov"] == [right[2], right[3], right[4], right[1]] and out["solrL"]["pov"] == [left[2], left[3], left[4], left[1]]
    # With the PoV hat turned off its four ways are buttons, and everything else stays where it is.
    assert out["solr"]["off"] == out["solrL"]["off"] == left + right
    assert [out[k][w] for k in ("solr", "solrL") for w in ("both", "std")] == ["plain"] * 4
    assert (out["solr"]["title"], out["solrL"]["title"]) == ("Thrustmaster SOL-R, right hand", "Thrustmaster SOL-R, left hand")
    assert (out["solr"]["word"], out["solrL"]["word"]) == ("Right", "Left")
    # The triggers and the grip button change sides with the hand, the two buttons on the head do not.
    r, l = out["solr"]["side"], out["solrL"]["side"]
    assert [r[p] for p in ("Trigger", "Front trigger", "Grip button", "Left button", "Right button")] == [0, 0, 0, 0, 1]
    assert [l[p] for p in ("Trigger", "Front trigger", "Grip button", "Left button", "Right button")] == [1, 1, 1, 0, 1]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_one_way_of_the_hat_shown_to_link_moves_all_four(tmp_path):
    right, left, wrong = drawn(tmp_path, SOLR)["taught"]
    assert right["how"] == left["how"] == "all" and right["numbers"] == left["numbers"] == {"as": "newer", "own": {}}
    assert wrong["how"] == "swap"           # 42 is on the other hat of a left hand: only that one moves
    assert "The hat on ' + who + ' sends buttons" in page()


ORDER = r"""
const J = require(process.argv[2]), out = {}
const s = (js, usb, key) => ({ js, usb, key: key || usb }), n = l => l.map(x => x.js)
const R = '044F:0422', L = '044F:042A', T = '044F:B10A'
out.katonka = n(J.arrange([s(1, R), s(2, L)], []))
out.right_order = n(J.arrange([s(1, L), s(2, R)], null))
out.costas = n(J.arrange([s(1, '3344:0259'), s(2, '3344:80CC'), s(3, '1234:BEAD'), s(4, '3344:40CC'), s(5, '3344:0194')], []))
out.apart = n(J.arrange([s(1, R), s(2, '3344:0194'), s(3, '1234:BEAD'), s(4, L)], []))
const two = () => [s(1, T, 'T'), s(2, T, 'T')]
out.alike = [n(J.arrange(two(), [])), n(J.arrange(two(), ['T#2', 'T'])), J.arrange(two(), []).map(x => x.spot)]
out.chosen = n(J.arrange([s(1, R), s(2, L)], [R, L]))
out.new = n(J.arrange([s(1, 'A:1'), s(2, 'B:1'), s(3, 'C:1')], ['C:1', 'GONE', 'A:1']))
out.none = J.arrange([], ['x'])
console.log(JSON.stringify(out))
"""


DIALS = r"""
const J = require(process.argv[2]), out = { dials: {} }
for (const k of Object.keys(J.DEV)) {
  const hands = J.DEV[k].parts.filter(p => p.hand), still = J.layers(k).front, live = J.layers(k, true).front
  if (hands.length) out.dials[k] = [hands.map(p => p.hand.n), hands.every(p => still.includes(J.pointer(p.hand, p.hand.at)) && !live.includes(J.pointer(p.hand, p.hand.at)))]
  else if (still !== live) out.dials[k] = 'is not the same without a dial'
}
const h = { x: 100, y: 100, r: 20 }, end = d => d.split('L')[1].split(' ').map(Number)
out.ends = [0, .5, 1].map(t => end(J.pointer(h, t)))
out.sweeps = [0, .5, 1].map(t => J.sweep(h, t).length > 20 && !/NaN/.test(J.sweep(h, t)))
console.log(JSON.stringify(out))
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_dial_turns_with_its_axis(tmp_path):
    out = drawn(tmp_path, DIALS)
    # The page turns these itself, so the drawing comes without their pointers; on paper they stand still.
    assert out["dials"] and all(isinstance(v, list) and v[1] is True for v in out["dials"].values()), out["dials"]
    assert {k: v[0] for k, v in out["dials"].items()} == {"one": ["S1", "S2"], "twcs": ["S1"], "vmax": ["S2"]}
    (x0, y0), (x1, y1), (x2, y2) = out["ends"]
    assert x0 < 100 < x2 and y0 > 100 and y2 > 100 and abs(x1 - 100) < .1 and y1 < 100       # half past seven, noon, half past four
    assert out["sweeps"] == [True] * 3


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_left_hand_stands_on_the_left(tmp_path):
    out = drawn(tmp_path, ORDER)
    assert out["katonka"] == [2, 1] and out["right_order"] == [1, 2]
    assert out["costas"] == [1, 2, 3, 4, 5]                         # left before right already: nothing moves
    assert out["apart"] == [4, 2, 3, 1]                             # only the two hands trade places
    assert out["alike"] == [[1, 2], [2, 1], ["T", "T#2"]]           # the hand of these is not known, so the member moves them
    assert out["chosen"] == [1, 2]                                  # what the member chose goes before the hand
    assert out["new"] == [3, 2, 1]                                  # one the order does not name stays where it is
    assert out["none"] == []


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_script_in_the_page_reads(tmp_path):
    code = re.findall(r"<script>(.*?)</script>", page(), re.S)
    assert len(code) == 1
    f = tmp_path / "page.js"
    f.write_text(code[0], encoding="utf-8")
    r = subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
