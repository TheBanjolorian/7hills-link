"""Bindings a patch has left behind (game/moved.py): what is said about them, moving them, binding again, and what an
older backup puts back.

The bindings are Costas's own LIVE file from 4.10, on the desk from test_bindings_window.py. 5.0 moved the door commands from
the cockpit and the ground vehicle to the seats, and the ones for remote turrets from one turret section to the other."""

import copy
from pathlib import Path

import pytest

from gamefix import game, home  # noqa: F401 - the fixtures
from sevenhills_link.game import backup, editor, export, gamefiles, guard, moved
from test_bindings_window import LIST, desk, on, page  # noqa: F401 - desk is a fixture
from test_bindlist import row, rows

LOCKS, DOORS = ("spaceship_general", "v_toggle_all_doorlocks"), ("spaceship_general", "v_toggle_all_doors")
SEAT_LOCKS, SEAT_DOORS = ("seat_general", LOCKS[1]), ("seat_general", DOORS[1])
BUILD = "5.0.205.51942"
SAYS = "Moved, does nothing in 5.0"


def game_is(desk, build: str) -> None:
    (desk.game["LIVE"] / "user/client/0/Profiles/defaultActions.xml").write_text(f'<DefaultActions VersionID="7" BuildID="{build}">\n</DefaultActions>\n')


def new_list(desk) -> None:
    """The game's own list as 5.0 has it."""
    c = copy.deepcopy(LIST)
    maps = {m["name"]: m for m in c["maps"]}
    gone = [a for a in maps["spaceship_general"]["actions"] if a["name"] in (LOCKS[1], DOORS[1])]
    maps["spaceship_general"]["actions"] = [a for a in maps["spaceship_general"]["actions"] if a not in gone]
    ports = {"name": "v_toggle_all_portlocks", "label": "Port Lock Toggle All", "ui": True, "axis": False, "mode": "tap",
             "defaults": {"kb": "ralt+k", "mo": "", "js": "", "gp": ""}}
    maps["seat_general"]["actions"] += [*gone, ports]
    c.update(version="5.0.0-LIVE.13486822", build=BUILD)
    desk.m.catalogue.load(c, "LIVE")


def patch(desk) -> None:
    game_is(desk, BUILD), new_list(desk)


def write(desk, *changes) -> None:
    """Lines that are in the game's file already."""
    f = desk.game["LIVE"] / gamefiles.ACTIONMAPS
    f.write_bytes(editor.apply(f.read_bytes(), [editor.Change(*c) for c in changes]))


def move(line: tuple[str, str], raw: str) -> dict:
    return {"do": "move", "map": line[0], "action": line[1], "input": raw}


def lines(desk, action: str) -> list[tuple]:
    return [(b.actionmap, b.input, b.activation) for b in desk.file().bindings if b.action == action]


def changes(desk) -> list[tuple]:
    return [(c["label"], c["before_text"], c["after_text"], c["moved"]) for c in desk.api.layout("LIVE")["ok"]["changes"]]


# ------------------------------------------------------------------ where the game has an action

def test_what_has_moved_and_what_is_gone():
    pairs = {("seat", "doors"): 1, ("ship", "lights"): 1, ("ship", "map"): 1, ("foot", "map"): 1}
    p = moved.Places(pairs, "5.0", "5.0")
    assert p.sure and not p.other
    assert [p.old(*k) for k in (("ship", "doors"), ("ship", "lights"), ("ship", "never"))] == ["moved", "", "gone"]
    # In two other sections: none of them is where this one went.
    assert p.old("car", "map") == "gone" and p.home("car", "map") == "car" and p.home("ship", "doors") == "seat"
    assert p.words("ship", "doors") == SAYS and p.words("car", "map") == "Not in 5.0, does nothing" and p.words("ship", "lights") == ""
    rb = {("ship", "doors", "js"): ("js1_button1", None, None), ("car", "doors", "js"): ("js1_button2", None, None), ("ship", "lights", "js"): ("js1_button3", None, None)}
    assert p.today(rb) == {("seat", "doors", "js"): ("js1_button1", None, None), ("ship", "lights", "js"): ("js1_button3", None, None)}
    assert list(p.counting(rb)) == [("ship", "lights", "js")] and len(p.left(rb, ("seat", "doors", "js"))) == 2


@pytest.mark.parametrize("listed, game_, other", [("4.10", "5.0", True), ("5.0", "4.10", True), ("5.0", None, False), (None, "5.0", False)])
def test_nothing_is_said_when_the_list_is_not_from_the_same_version(listed, game_, other):
    p = moved.Places({("seat", "doors"): 1}, listed, game_)
    assert p.other is other and not p.sure and p.old("ship", "doors") == "" and p.home("ship", "doors") == "ship"


# ------------------------------------------------------------------ what is said

def test_a_line_5_0_has_left_behind_says_so_where_the_game_has_it_now(desk):
    assert not [r for r in rows(desk) if r["old"]] and row(desk, LOCKS)["clash"] == "hold"
    patch(desk)
    r = row(desk, LOCKS)
    assert (r["old"], r["home"], r["says"], r["raw"], r["kind"]) == ("moved", "seat_general", SAYS, "js1_button11", "")
    assert r["group"] == "Vehicles - Seats and Operator Modes" and r["label"] == "Lock/Unlock Doors (Toggle)"
    # It does nothing, so it is in nobody's way: Autoland is alone on that button now.
    assert r["clash"] == "" and row(desk, ("spaceship_movement", "v_autoland"))["clash"] == ""
    assert [x["old"] for x in rows(desk, src="mine")].count("moved") == 2
    b = desk.look()["js1"]["inputs"]["button11"]
    assert {x["short"]: (x["hint"], x["says"]) for x in b["items"]} == {"Autoland": ("hold", ""), "Lock/unlock all doors": ("moved", SAYS)}
    assert (b["clash"], b["note"], b["fix"]) == ("", "", None)


def test_a_newer_game_than_the_list_marks_nothing_and_says_that(desk):
    asked = desk.api.beat("LIVE", 0)["revision"]
    assert desk.api.layout("LIVE")["ok"]["list_other"] is None
    game_is(desk, BUILD)                    # the game is updated while Link runs, and 7Net has no new list yet
    assert desk.api.layout("LIVE")["ok"]["list_other"] == {"list": "4.10", "game": "5.0"}
    assert desk.api.beat("LIVE", 0)["revision"] != asked and not [r for r in rows(desk) if r["old"]]
    new_list(desk)
    assert desk.api.layout("LIVE")["ok"]["list_other"] is None and row(desk, LOCKS)["old"] == "moved"
    # Another build of the same version is no other version.
    game_is(desk, "5.0.206.60000")
    assert desk.api.layout("LIVE")["ok"]["list_other"] is None and row(desk, LOCKS)["old"] == "moved"


def test_what_the_game_has_dropped_can_only_be_taken_away(desk):
    write(desk, ("spaceship_docking", "v_old_thing", "js5_button44"))
    patch(desk)
    r = row(desk, ("spaceship_docking", "v_old_thing"))
    assert (r["old"], r["says"], r["group"]) == ("gone", "Not in 5.0, does nothing", "Flight - Docking")
    for step in (move(("spaceship_docking", "v_old_thing"), "js5_button44"), on("spaceship_docking", "v_old_thing", "js5_button45")):
        assert desk.api.change("LIVE", [step]) == {"error": "Star Citizen 5.0 does not have that action any more"}
    desk.api.change("LIVE", [{"do": "off", "map": "spaceship_docking", "action": "v_old_thing", "input": "js5_button44"}])
    desk.api.unlock(True), desk.api.save("LIVE")
    assert lines(desk, "v_old_thing") == []         # the line itself goes: there is no button left to call free


def test_one_of_links_own_on_that_button_is_alone_there(desk):
    desk.put("ai:talk", 1, 12)
    said = lambda: [x["game"] for x in desk.m.link_buttons("LIVE") if x["key"] == "ai:talk"]  # noqa: E731
    assert said() == [["Open/Close Doors (Toggle)"]]
    patch(desk)
    assert said() == [[]]
    # Press a button and see what it does, also in Cockpit.
    assert [u["label"] for u in desk.m.uses("LIVE", "js1_button12", link=False)] == ["Open/Close Doors (Toggle) (moved, does nothing in 5.0)"]


# ------------------------------------------------------------------ moving it

def test_move_it_is_one_change_from_the_old_place_to_the_new(desk):
    patch(desk)
    assert desk.api.change("LIVE", [move(DOORS, "js1_button12")]) == {"ok": {"done": True}}
    assert changes(desk) == [("Open/close all doors", "JS1 Button 12", "JS1 Button 12", True)]
    r = row(desk, SEAT_DOORS)
    assert (r["raw"], r["state"], r["moved"], r["was"], r["old"]) == ("js1_button12", "new", True, "", "") and row(desk, DOORS) is None
    assert desk.api.check("LIVE")["ok"]["missing"] == []
    # One line to the member, so Undo on it takes back both halves.
    assert desk.api.undo_line("LIVE", *SEAT_DOORS, "js") == {"ok": True}
    assert changes(desk) == [] and row(desk, DOORS)["old"] == "moved" and row(desk, SEAT_DOORS) is None
    desk.api.change("LIVE", [move(DOORS, "js1_button12")]), desk.api.change("LIVE", [move(LOCKS, "js1_button11")])
    desk.api._before.clear()                # as after a restart of Link
    desk.api.undo("LIVE")
    assert [c[0] for c in changes(desk)] == ["Open/close all doors"]
    desk.api.unlock(True)
    assert desk.api.save("LIVE")["ok"]["written"] is True
    assert lines(desk, DOORS[1]) == [("seat_general", "js1_button12", None)] and lines(desk, LOCKS[1]) == [("spaceship_general", "js1_button11", None)]
    w = desk.m.last_write("LIVE")
    assert w["n"] == 1 and [(x["before_label"], x["after_label"]) for x in w["lines"]] == [("JS1 Button 12, old place", "JS1 Button 12")]
    assert "1 binding change(s)" in desk.m.events[0]["text"]
    key = "|".join((*SEAT_DOORS, "js"))
    desk.m.undo_write(w["id"], [key])
    assert lines(desk, DOORS[1]) == [("spaceship_general", "js1_button12", None)]


def test_the_press_type_the_player_chose_goes_along(desk):
    write(desk, (*DOORS, "js1_button12", "double_tap"), (*LOCKS, "js1_button11", "a_type_5_0_dropped"))
    patch(desk)
    desk.api.change("LIVE", [move(DOORS, "js1_button12"), move(LOCKS, "js1_button11")])
    desk.api.unlock(True), desk.api.save("LIVE")
    assert lines(desk, DOORS[1]) == [("seat_general", "js1_button12", "double_tap")]
    assert lines(desk, LOCKS[1]) == [("seat_general", "js1_button11", None)]        # the action's own counts, as for anything else


def test_a_ship_and_a_ground_vehicle_are_one_line(desk):
    write(desk, ("vehicle_general", DOORS[1], "js1_button12"), ("vehicle_general", LOCKS[1], "js4_button19"))
    patch(desk)
    # The same button in both: said once. Two buttons: one of them can stay, and that is the member's to choose.
    assert [r["map"] for r in rows(desk, action=DOORS[1])] == ["spaceship_general"]
    assert sorted(r["raw"] for r in rows(desk, action=LOCKS[1])) == ["js1_button11", "js4_button19"]
    assert len(desk.look()["js1"]["inputs"]["button12"]["items"]) == 1
    desk.api.change("LIVE", [{"do": "off", "map": DOORS[0], "action": DOORS[1], "input": "js1_button12"}])
    desk.api.change("LIVE", [move(("vehicle_general", LOCKS[1]), "js4_button19")])
    assert changes(desk) == [("Lock/unlock all doors", "JS4 Button 19", "JS4 Button 19", True), ("Open/close all doors", "JS1 Button 12", "none", False)]
    assert row(desk, DOORS)["state"] == "gone" and [r["raw"] for r in rows(desk, action=LOCKS[1])] == ["js4_button19"]
    desk.api.unlock(True), desk.api.save("LIVE")
    assert lines(desk, DOORS[1]) == [] and lines(desk, LOCKS[1]) == [("seat_general", "js4_button19", None)]
    assert desk.m.last_write("LIVE")["n"] == 2


def test_a_key_that_was_taken_off_is_taken_off_where_the_game_has_it_now(desk):
    write(desk, ("spaceship_general", "v_toggle_all_portlocks", "kb1_ "))
    patch(desk)
    old, own = row(desk, ("spaceship_general", "v_toggle_all_portlocks"), "kb"), row(desk, ("seat_general", "v_toggle_all_portlocks"), "kb")
    assert (old["src"], old["old"], old["raw"], own["src"]) == ("off", "moved", "kb1_ralt+k", "default")      # the game's own key answers again
    desk.api.change("LIVE", [move((old["map"], old["action"]), old["raw"])])
    assert changes(desk) == [("Port Lock Toggle All", "Key R-Alt + K", "none", False)]
    desk.api.unlock(True), desk.api.save("LIVE")
    assert lines(desk, "v_toggle_all_portlocks") == [("seat_general", "kb1_ ", None)]
    assert [(r["src"], r["old"]) for r in rows(desk, action="v_toggle_all_portlocks")] == [("off", "")]


def test_moving_many_is_not_removing_many(desk):
    names = [f"v_thing_{i}" for i in range(6)]
    write(desk, *(("spaceship_general", n, f"js5_button{60 + i}") for i, n in enumerate(names)))
    patch(desk)
    c = copy.deepcopy(desk.m.catalogue.data["LIVE"])
    next(m for m in c["maps"] if m["name"] == "seat_general")["actions"] += [
        {"name": n, "label": n, "ui": True, "axis": False, "mode": "press", "defaults": {}} for n in names]
    desk.m.catalogue.load(c, "LIVE")
    desk.api.change("LIVE", [move(("spaceship_general", n), f"js5_button{60 + i}") for i, n in enumerate(names)])
    r = desk.api.check("LIVE")["ok"]
    assert r["issues"] == [] and r["missing"] == [] and len(changes(desk)) == 6


def test_a_flight_control_in_its_old_place_has_nothing_to_lose():
    file = '<ActionMaps>\n <ActionProfiles version="1" optionsVersion="2" rebindVersion="2" profileName="default">\n' \
        '  <actionmap name="spaceship_movement">\n   <action name="v_pitch">\n    <rebind input="js4_y"/>\n   </action>\n  </actionmap>\n </ActionProfiles>\n</ActionMaps>\n'
    gone = editor.Change("spaceship_movement", "v_pitch", "js1_ ", remove=True)
    new = editor.apply(file.encode(), [gone])
    assert [i.word for i in guard.assess(file.encode(), new, lookup=None, changes=[gone]).confirms] == ["PITCH"]
    assert guard.assess(file.encode(), new, lookup=None, changes=[gone], idle=lambda am, act: "moved").confirms == []


# ------------------------------------------------------------------ binding it again

def test_bound_again_the_old_line_goes(desk):
    patch(desk)
    desk.api.change("LIVE", [on(*SEAT_DOORS, "js2_button13")])
    assert changes(desk) == [("Open/close all doors", "JS1 Button 12", "JS2 Button 13", True)]
    r = row(desk, SEAT_DOORS)
    assert (r["raw"], r["state"], r["was"], r["moved"]) == ("js2_button13", "new", "js1_button12", False) and row(desk, DOORS) is None
    # Another button before it is saved: still one line, and Undo goes back a step at a time.
    desk.api.change("LIVE", [on(*SEAT_DOORS, "js2_button14")])
    assert changes(desk) == [("Open/close all doors", "JS1 Button 12", "JS2 Button 14", True)]
    desk.api.undo("LIVE")
    assert changes(desk) == [("Open/close all doors", "JS1 Button 12", "JS2 Button 13", True)]
    desk.api.unlock(True), desk.api.save("LIVE")
    assert lines(desk, DOORS[1]) == [("seat_general", "js2_button13", None)]


def test_bound_in_the_games_own_menu_the_old_line_is_not_shown(desk):
    write(desk, (*SEAT_DOORS, "js2_button13"))
    patch(desk)
    assert [(r["map"], r["raw"]) for r in rows(desk, action=DOORS[1])] == [("seat_general", "js2_button13")]
    assert "button12" not in desk.look()["js1"]["inputs"]
    # And it goes along with the next change to that action.
    desk.api.change("LIVE", [{"do": "off", "map": SEAT_DOORS[0], "action": SEAT_DOORS[1], "input": "js2_button13"}])
    desk.api.unlock(True), desk.api.save("LIVE")
    assert lines(desk, DOORS[1]) == [("seat_general", "js2_ ", None)] and rows(desk, action=DOORS[1], prefix="js") == []


def test_before_it_is_added_the_old_one_is_not_in_the_way(desk):
    patch(desk)
    r = desk.api.look("LIVE", *SEAT_DOORS, "js1_button12")["ok"]
    assert (r["on"], r["now"], r["clash"]) == ([], "", "")
    r = desk.api.look("LIVE", "spaceship_movement", "v_toggle_landing_system", "js1_button11")["ok"]
    assert [x["label"] for x in r["on"]] == ["Autoland"]


# ------------------------------------------------------------------ an older backup

def test_put_back_from_before_the_patch_goes_where_the_game_has_it_now(desk):
    before = backup.backup_channel(desk.m.store, "LIVE", desk.game["LIVE"])["backup"]
    desk.m.set_known_good("LIVE", before["id"])
    assert desk.m.known_good("LIVE")["n"] == 0
    # 5.0 writes the file again without what it does not know any more.
    write(desk, (*DOORS, "js1_ ", None, None, "", "", "a", True), (*LOCKS, "js1_ ", None, None, "", "", "b", True))
    patch(desk)
    backup.backup_channel(desk.m.store, "LIVE", desk.game["LIVE"])
    day = desk.m.patch_day("LIVE")
    assert (day["n"], day["from_version"], day["to_version"], day["catalogue_current"]) == (2, "4.10", "5.0", True)
    d = {r["key"]: r for r in desk.m.backup_diff("LIVE", before["id"])["rows"]}
    assert set(d) == {"|".join((*SEAT_DOORS, "js")), "|".join((*SEAT_LOCKS, "js"))}
    assert {(r["status"], r["exists"], r["now_label"]) for r in d.values()} == {("back", True, "none")}
    desk.m.put_back_lines("LIVE", before["id"], list(d))
    assert lines(desk, DOORS[1]) == [("seat_general", "js1_button12", None)] and lines(desk, LOCKS[1]) == [("seat_general", "js1_button11", None)]
    assert desk.m.backup_diff("LIVE", before["id"])["rows"] == [] and desk.m.known_good("LIVE")["n"] == 0


def test_put_back_also_takes_an_old_line_away(desk):
    before = backup.backup_channel(desk.m.store, "LIVE", desk.game["LIVE"])["backup"]
    patch(desk)                             # the old lines are still in the file: they count for nothing
    keys = [r["key"] for r in desk.m.backup_diff("LIVE", before["id"])["rows"]]
    assert sorted(keys) == sorted(["|".join((*SEAT_DOORS, "js")), "|".join((*SEAT_LOCKS, "js"))])
    desk.m.put_back_lines("LIVE", before["id"], ["|".join((*SEAT_DOORS, "js"))])
    assert lines(desk, DOORS[1]) == [("seat_general", "js1_button12", None)] and lines(desk, LOCKS[1]) == [("spaceship_general", "js1_button11", None)]
    w = desk.m.last_write("LIVE")
    assert (w["kind"], w["n"]) == ("putback", 1)


def test_with_an_old_list_a_backup_goes_back_as_it_was(desk):
    before = backup.backup_channel(desk.m.store, "LIVE", desk.game["LIVE"])["backup"]
    write(desk, (*DOORS, "js1_ ", None, None, "", "", "a", True))
    game_is(desk, BUILD)
    assert [r["key"] for r in desk.m.backup_diff("LIVE", before["id"])["rows"]] == ["|".join((*DOORS, "js"))]


def test_the_sheet_says_it_about_the_bindings_now_and_not_about_an_old_backup(desk, monkeypatch):
    monkeypatch.setattr(export, "open_path", lambda path: None)
    before = backup.backup_channel(desk.m.store, "LIVE", desk.game["LIVE"])["backup"]
    patch(desk)
    said = lambda out: [Path(out[f]).read_text(encoding="utf-8-sig").count("moved, does nothing in 5.0") for f in ("html", "csv")]  # noqa: E731
    assert said(desk.m.export_sheet(None, "LIVE")) == [2, 2]
    old = desk.m.export_sheet(before["id"])
    assert said(old) == [0, 0] and "Lock/Unlock Doors (Toggle) + " not in Path(old["html"]).read_text(encoding="utf-8")
    assert "js1_button11</b>: Autoland" in Path(old["html"]).read_text(encoding="utf-8")        # in 4.10 holding it did both


# ------------------------------------------------------------------ the page

def test_the_page_can_move_and_says_when_the_list_is_from_another_version():
    p = page()
    assert "['move', 'Move it']" in p and "do: 'move'" in p and "onclick=\"moveCard(" in p
    assert "Look for a newer list" in p and "L.list_other" in p and "['old', 'Does nothing'," in p
    # What Link says about a line is Link's own word everywhere, not one more way to put it.
    assert SAYS not in p and p.count("does nothing in") == 0
