"""The safety layer (0.34.2): the check every write of bindings goes through, the write log,
Undo, Put back, the watch, the stick order from Game.log and 7Hills Link's own buttons.

The first tests replay what happened on Costas's PC on 2026-12-15: the editor put
"Bombs - Reset HUD Range" on the right stick's Y axis with Replace, and Pitch lost its stick."""

import pytest

from sevenhills_link.game import actionmaps, backup, devwatch, editor, gamefiles, guard, joysticks, writer
from gamefix import fixture_bytes, game, home  # noqa: F401 - fixtures
from test_game_editor import _manager

AM = gamefiles.ACTIONMAPS
MOVE = "spaceship_movement"
MISSILES = "spaceship_missiles"
RESET = "v_weapon_bombing_hud_range_reset"
NODEF = {"kb": "", "js": "", "mo": "", "gp": ""}

CAT = {
    "format": 1, "channel": "live", "version": "4.10.3-LIVE.1", "build": "4.10.201.48085",
    "modes": [{"name": "tap"}, {"name": "hold"}],
    "maps": [
        {"name": MOVE, "label": "Flight - Movement", "category": "Flight", "actions": [
            {"name": "v_pitch", "label": "Pitch", "axis": True, "ui": True,
             "defaults": {"kb": "", "js": "y", "mo": "maxis_y", "gp": ""}},
            {"name": "v_strafe_longitudinal", "label": "Throttle - Forward / Back", "axis": True, "ui": True, "defaults": NODEF},
            {"name": "v_strafe_forward", "label": "Throttle - Increase", "axis": True, "ui": True,
             "defaults": {"kb": "w", "js": "", "mo": "", "gp": ""}},
            {"name": "v_space_brake", "label": "Spacebrake", "axis": False, "ui": True,
             "defaults": {"kb": "x", "js": "", "mo": "", "gp": ""}}]},
        {"name": MISSILES, "label": "Vehicles - Missiles", "category": "Flight", "actions": [
            {"name": RESET, "label": "Bombs - Reset HUD Range", "axis": False, "ui": True, "defaults": NODEF}]},
        {"name": "spaceship_targeting_advanced", "label": "Vehicles - Target Cycling", "category": "Flight", "actions": [
            {"name": "v_target_cycle_subitem_reset", "label": "Cycle Lock - Sub-Target - Reset to Main Target",
             "axis": False, "ui": True, "defaults": NODEF}]},
    ],
}


def _m(game, monkeypatch, *channels):
    m = _manager(game, monkeypatch)
    for ch in channels or ("LIVE",):
        m.catalogue.load(CAT, ch)
    return m


def _rb(path):
    return guard.rebinds(actionmaps.parse(path.read_bytes()))


def test_tonights_change_is_stopped_by_the_check():
    old = fixture_bytes("live_actionmaps.xml")
    cat = {a["name"]: a for m in CAT["maps"] for a in m["actions"]}
    changes = [editor.Change(MISSILES, RESET, "js4_y"),
               editor.Change(MOVE, "v_pitch", "js4_ ", note="removed")]
    new = editor.apply(old, changes)          # the editor alone let this through
    rep = guard.assess(old, new, lookup=cat.get, label_of=lambda am, a: cat.get(a, {}).get("label"), changes=changes)
    assert [i.text for i in rep.stops] == ["Bombs - Reset HUD Range takes no axis"]
    assert [i.key for i in rep.confirms] == ["fc:spaceship_movement:v_pitch:js"]
    assert rep.confirms[0].text == "Pitch loses JS4 Y axis and has no stick left"
    assert rep.confirms[0].word == "PITCH"
    with pytest.raises(writer.Refused):
        guard.approve(rep, [guard.ALL])        # a stop is never confirmed away


def test_the_editor_refuses_an_axis_on_a_button_action(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    pv = m.preview("LIVE", MISSILES, RESET, "js4_y", replace=True)
    assert pv["stops"] and "takes no axis" in pv["stops"][0]["text"]
    with pytest.raises(editor.EditError, match="takes no axis"):
        m.add_change("LIVE", MISSILES, RESET, "js4_y", replace=True)
    assert not m.pending.draft.get("LIVE")


def test_a_flight_control_needs_its_own_yes(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    # Pitch onto the left stick's Y axis: Replace would take it from Throttle - Forward / Back.
    pv = m.preview("LIVE", MOVE, "v_pitch", "js2_y", replace=True)
    keys = [i["key"] for i in pv["confirms"]]
    assert keys == ["fc:spaceship_movement:v_strafe_longitudinal:js"]
    assert pv["confirms"][0]["word"] == "THROTTLE"
    assert "Pitch moves from JS4 Y axis to JS2 Y axis" in pv["infos"]
    with pytest.raises(editor.EditError, match="Needs your yes"):
        m.add_change("LIVE", MOVE, "v_pitch", "js2_y", replace=True)
    st = m.add_change("LIVE", MOVE, "v_pitch", "js2_y", replace=True, acks=keys)
    assert {(c["action"], c["input"]) for c in st["draft"]} == {("v_pitch", "js2_y"), ("v_strafe_longitudinal", "js2_ ")}
    chk = m.check("LIVE")
    assert chk["stops"] == 0 and chk["missing"] == []


def test_save_checks_again_and_many_removals_need_a_yes(home, game, monkeypatch):
    m = _m(game, monkeypatch, "LIVE", "PTU")
    for inp in ("js1_button7", "js1_button11", "js1_button12", "js1_button10"):
        for u in m.uses("PTU", inp, link=False):
            m.unbind("PTU", u["actionmap"], u["action"], "js1")
    chk = m.check("PTU")
    if len([r for r in chk["rows"] if r["before"] and not r["after"]]) > guard.MANY:
        assert any(i["key"] == "many" for i in chk["missing"])
        with pytest.raises(editor.EditError, match="Needs your yes"):
            m.save("PTU")
        r = m.save("PTU", acks=["many"])
        assert r["written"]


def test_remove_change_gives_the_default_back_and_nothing_else():
    old = fixture_bytes("live_actionmaps.xml").decode()
    c = editor.Change(MOVE, "v_space_brake", "js2_button12", remove=True)
    new = editor.apply(old.encode(), [c]).decode()
    a, b = guard.rebinds(actionmaps.parse(old)), guard.rebinds(actionmaps.parse(new))
    assert (MOVE, "v_space_brake", "js") in a and (MOVE, "v_space_brake", "js") not in b
    assert {k: v for k, v in a.items() if k != (MOVE, "v_space_brake", "js")} == b
    assert new.startswith(old[:old.find("<actionmap ")])
    # Taking away what is not there changes nothing.
    assert editor.apply(new.encode(), [c]).decode() == new


def test_every_write_is_logged_and_undo_puts_it_back(home, game, monkeypatch):
    m = _m(game, monkeypatch, "LIVE", "PTU")
    before = _rb(game["PTU"] / AM)
    m.add_change("PTU", MOVE, "v_space_brake", "js4_button30")
    m.add_change("PTU", MISSILES, RESET, "js4_button21")
    assert m.save("PTU")["written"]
    lw = m.last_write("PTU")
    assert lw["kind"] == "editor" and lw["n"] == 2
    assert {x["action"]: x["after_label"] for x in lw["lines"]} == {"v_space_brake": "JS4 Button 30", RESET: "JS4 Button 21"}
    r = m.undo_write(lw["id"])
    assert r["written"]
    assert _rb(game["PTU"] / AM) == before
    assert m.last_write("PTU")["kind"] == "undo"


def test_watch_finds_the_lost_pitch_and_put_back_fixes_it(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    orig = (game["LIVE"] / AM).read_bytes()
    good = backup.backup_channel(m.store, "LIVE", game["LIVE"])["backup"]
    # What the editor wrote that night, without the check.
    bad = editor.apply(orig, [editor.Change(MISSILES, RESET, "js4_y"), editor.Change(MOVE, "v_pitch", "js4_ ")])
    (game["LIVE"] / AM).write_bytes(bad)
    w = m.flight_watch("LIVE")
    assert [(x["action"], x["was"], x["backup"]) for x in w] == [("v_pitch", "js4_y", good["id"])]
    assert w[0]["label"] == "Pitch" and w[0]["was_label"] == "JS4 Y axis"
    assert m.edge_warnings()[0]["text"] == "Pitch is on no stick"
    r = m.put_back("LIVE", MOVE, "v_pitch", "js", w[0]["backup"])
    assert r["written"]
    rb = _rb(game["LIVE"] / AM)
    assert rb[(MOVE, "v_pitch", "js")][0] == "js4_y"
    assert (MISSILES, RESET, "js") not in rb             # the Y axis is free again
    assert m.flight_watch("LIVE") == []
    assert m.last_write("LIVE")["kind"] == "putback"


def test_watch_can_be_told_it_is_on_purpose(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    orig = (game["LIVE"] / AM).read_bytes()
    backup.backup_channel(m.store, "LIVE", game["LIVE"])
    (game["LIVE"] / AM).write_bytes(editor.apply(orig, [editor.Change(MOVE, "v_pitch", "js4_ ")]))
    w = m.flight_watch("LIVE")
    m.dismiss_watch("LIVE", w[0]["key"])
    assert m.flight_watch("LIVE") == []


def test_restore_plan_lists_what_it_does_to_flight_controls(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    orig = (game["LIVE"] / AM).read_bytes()
    (game["LIVE"] / AM).write_bytes(editor.apply(orig, [editor.Change(MOVE, "v_pitch", "js4_ ")]))
    old = backup.backup_channel(m.store, "LIVE", game["LIVE"])["backup"]
    (game["LIVE"] / AM).write_bytes(orig)
    plan = m.plan_restore(old["id"], "LIVE", ["bindings"])
    assert any(g["text"] == "Pitch loses JS4 Y axis and has no stick left" for g in plan["guard"])
    m.run_plan(plan["id"], "RESTORE")
    assert m.last_write("LIVE")["kind"] == "restore"


def test_session_order_from_game_log(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    m.choices.locks = {"80CC3344-0000-0000-0000-504944564944": 2, "40CC3344-0000-0000-0000-504944564944": 4}
    m.set_log_channel("LIVE")
    for line in ["<2026-12-15T02:34:41.771Z> - Connected joystick0: VPC Panel #1  {02593344-0000-0000-0000-504944564944}",
                 "<2026-12-15T02:34:42.030Z> - Connected joystick1: RIGHT VPC Stick WarBRD  {40CC3344-0000-0000-0000-504944564944}",
                 "<2026-12-15T02:34:42.330Z> - Connected joystick3: LEFT VPC Stick WarBRD  {80CC3344-0000-0000-0000-504944564944}",
                 "<2026-12-15T02:34:45.818Z> Found 6 audio input devices'"]:
        m.feed_log_line(line)
    so = m.session_order("LIVE")
    assert [c["command"] for c in so["swaps"]] == ["pp_resortdevices joystick 2 4"]
    assert {(d["name"], d["js"], d["want"]) for d in so["wrong"]} == {("RIGHT VPC Stick WarBRD", 2, 4), ("LEFT VPC Stick WarBRD", 4, 2)}
    m.on_new_log()
    assert m.session_order("LIVE") is None


def test_lost_sticks():
    w = devwatch.LostSticks()
    left, right = (0x3344, 0x80CC), (0x3344, 0x40CC)
    assert w.feed({left, right}, 1.0) == ([], [])          # the game starts: this is what is there
    assert w.feed({right}, 2.0) == ([], [])                  # one look that misses it is no alarm
    assert w.feed({left, right}, 3.0) == ([], [])
    assert w.feed({right}, 4.0) == ([], [])
    assert w.feed({right}, 5.0) == ([left], [])              # two in a row: gone
    assert w.lost == {left: 5.0}
    assert w.feed({right}, 7.0) == ([], [])                  # told once
    assert w.feed({left, right}, 9.0) == ([], [left])
    assert w.feed(None, 11.0) == ([], [])                    # cannot be told: nothing happens


def test_link_buttons_against_the_game(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    assert joysticks.ids_from_sdl_guid("0300026144330000cc80000000000000") == (0x3344, 0x80CC)
    m._link_buttons = lambda: [{"key": "comms:mute", "name": "Mute comms", "guid": "0300026144330000cc80000000000000",
                                "button": 12, "device": "LEFT VPC Stick WarBRD"},
                               {"key": "command", "name": "Command net", "guid": "03004030443300009401000000000000",
                                "button": 40, "device": "VPC MongoosT-50CM3"}]
    lb = {x["key"]: x for x in m.link_buttons("LIVE")}
    assert lb["comms:mute"]["label_js"] == "JS2 B12" and lb["comms:mute"]["game"] == ["Spacebrake"]
    assert lb["command"]["label_js"] == "JS5 B40" and lb["command"]["game"] == []
    uses = m.uses("LIVE", "js5_button40")
    assert [u["label"] for u in uses] == ["7Hills Link · Command net"]


def test_cards_say_what_a_press_does(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    m.live.want = True
    m.live.sticks = [{"sdl": 3, "name": "LEFT VPC Stick WarBRD", "vendor": 0x3344, "product": 0x80CC}]
    m.live._event({"sdl": 3, "kind": "button", "input": "button12", "at": __import__("time").time()})
    st = {s["js"]: s for s in m.sticks("LIVE")["sticks"]}
    assert st[2]["pressed"] == "button12" and st[2]["does"] == ["Spacebrake"]
    m.live._event({"sdl": 3, "kind": "axis", "input": "y", "at": __import__("time").time()})
    st = {s["js"]: s for s in m.sticks("LIVE")["sticks"]}
    assert st[2]["pressed"] == "button12"                    # an axis that moves after it does not hide the press
    assert st[4]["plugged"] is False and len(st[4]["dead"]) == 8     # what goes nowhere while it is out
    # The editor's listening window: the first press after the moment it opened.
    t0 = __import__("time").time() - 1
    m.live._event({"sdl": 3, "kind": "axis", "input": "y", "at": t0 + 0.5})
    got = m.pressed_input("LIVE", since=t0, kinds=["button", "hat"])
    assert got["input"] == "js2_button12"


def test_put_back_while_the_game_runs_waits_and_is_logged_as_put_back(home, game, monkeypatch):
    m = _m(game, monkeypatch)
    orig = (game["LIVE"] / AM).read_bytes()
    good = backup.backup_channel(m.store, "LIVE", game["LIVE"])["backup"]
    (game["LIVE"] / AM).write_bytes(editor.apply(orig, [editor.Change(MOVE, "v_pitch", "js4_ ")]))
    m.running = {"LIVE"}
    monkeypatch.setattr(m, "game_running", lambda ch: str(ch).upper() in m.running)
    r = m.put_back("LIVE", MOVE, "v_pitch", "js", good["id"])
    assert r["waiting"] and not r["written"]
    assert (MOVE, "v_pitch", "js") not in _rb(game["LIVE"] / AM) or _rb(game["LIVE"] / AM)[(MOVE, "v_pitch", "js")][0] != "js4_y"
    m.running = set()
    m._write_waiting("LIVE")
    assert _rb(game["LIVE"] / AM)[(MOVE, "v_pitch", "js")][0] == "js4_y"
    assert m.last_write("LIVE")["kind"] == "putback"
