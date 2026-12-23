import difflib

import pytest

from sevenhills_link import detect
from sevenhills_link.game import actionmaps, editor, gamefiles, guard, joysticks, layout, writer
from sevenhills_link.game.catalogue import Catalogue
from gamefix import fixture_bytes, game, home  # noqa: F401 - fixtures

AM = gamefiles.ACTIONMAPS

CATALOGUE = {
    "format": 1, "channel": "live", "version": "4.10.3-LIVE.1", "build": "4.10.201.48085",
    "modes": [{"name": "tap"}, {"name": "hold"}, {"name": "double_tap", "multiTap": 2}, {"name": "delayed_press_long"}],
    "maps": [
        {"name": "spaceship_movement", "label": "Flight - Movement", "category": "Flight",
         "actions": [{"name": "v_toggle_landing_system", "label": "Landing gear (toggle)", "mode": "tap", "ui": True,
                      "defaults": {"kb": "n", "js": "", "mo": "", "gp": ""}},
                     {"name": "v_autoland", "label": "Autoland", "mode": "hold", "ui": True,
                      "defaults": {"kb": "n", "js": "", "mo": "", "gp": ""}}]},
        {"name": "spaceship_general", "label": "Vehicles - General", "category": "Flight",
         "actions": [{"name": "v_toggle_all_doorlocks", "label": "Lock/unlock all doors", "ui": True,
                      "defaults": {"kb": "", "js": "", "mo": "", "gp": ""}},
                     {"name": "v_hidden_debug", "label": "", "ui": False, "defaults": {}}]},
    ],
}


def changed_lines(a: str, b: str) -> list[str]:
    return [l for l in difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm="", n=0)
            if l[:1] in "+-" and not l.startswith(("+++", "---"))]


def test_replace_one_rebind_changes_one_line():
    old = fixture_bytes("live_actionmaps.xml").decode()
    c = editor.Change("spaceship_general", "v_toggle_all_doorlocks", "js4_button14", "hold")
    new = editor.apply(old.encode(), [c]).decode()
    lines = changed_lines(old, new)
    assert lines == ['-    <rebind input="js1_button11"/>', '+    <rebind input="js4_button14" activationMode="hold"/>']


def test_add_rebind_new_action_and_new_map_keep_everything_else():
    old = fixture_bytes("live_actionmaps.xml").decode()
    changes = [
        editor.Change("spaceship_general", "v_toggle_all_doors", "kb1_lalt+o"),          # second device type
        editor.Change("spaceship_general", "v_new_action", "js5_button3", "double_tap", 2),  # new action
        editor.Change("mining", "v_toggle_mining_mode", "js2_button20"),                # new action map
    ]
    new = editor.apply(old.encode(), changes).decode()
    assert all(l.startswith("+") for l in changed_lines(old, new))   # only additions
    p = actionmaps.parse(new)
    got = {(b.actionmap, b.action, b.input, b.activation, b.multitap) for b in p.bindings}
    assert ("spaceship_general", "v_toggle_all_doors", "js1_button12", None, None) in got
    assert ("spaceship_general", "v_toggle_all_doors", "kb1_lalt+o", None, None) in got
    assert ("spaceship_general", "v_new_action", "js5_button3", "double_tap", 2) in got
    assert ("mining", "v_toggle_mining_mode", "js2_button20", None, None) in got
    assert len(p.bindings) == len(actionmaps.parse(old).bindings) + 3
    assert new.startswith(old[:old.find("<actionmap ")])        # header and devices byte for byte


def test_unbind_writes_the_games_empty_input():
    old = fixture_bytes("live_actionmaps.xml")
    new = editor.apply(old, [editor.Change("spaceship_general", "v_flightready", "js1_ ")])
    b = next(b for b in actionmaps.parse(new).bindings if b.action == "v_flightready")
    assert b.removed and b.input == "js1_ "


def test_check_refuses_collateral_damage():
    old = fixture_bytes("live_actionmaps.xml").decode()
    bad = old.replace('<rebind input="js1_button7"/>', '<rebind input="js1_button8"/>')
    with pytest.raises(editor.EditError):
        editor.check(old, bad, [editor.Change("spaceship_general", "v_toggle_all_doors", "js1_button12")])
    worse = old.replace('instance="5"', 'instance="9"')
    with pytest.raises(editor.EditError):
        editor.check(old, worse, [])


def test_validate_inputs_and_modes():
    editor.validate(editor.Change("a_b", "v_x", "js4_button14", "hold"), {"hold", "tap"})
    for bad in ("js4_button14\" evil=\"1", "xx1_a", "js_button1", "js4_button 1"):
        with pytest.raises(editor.EditError):
            editor.validate(editor.Change("a_b", "v_x", bad), None)
    with pytest.raises(editor.EditError):
        editor.validate(editor.Change("a_b", "v_x", "js4_button14", "made_up"), {"hold"})
    with pytest.raises(editor.EditError):
        editor.validate(editor.Change("a_b", "v_x", "js4_button14", "hold"), set())   # no catalogue: no modes


def test_writer_live_needs_permit_and_only_actionmaps(game):
    with pytest.raises(writer.Refused):
        writer.write_files(game["LIVE"], {AM: b"<ActionMaps/>"})
    with pytest.raises(writer.Refused):
        writer.unlock_live(False)
    permit = writer.unlock_live(True)
    with pytest.raises(writer.Refused):
        writer.write_files(game["LIVE"], {gamefiles.USER_CFG: b"x"}, permit=permit)
    data = b"<ActionMaps/>\n"
    # 0.34.2: actionmaps.xml needs a pass from the safety check for exactly these bytes.
    with pytest.raises(writer.Refused):
        writer.write_files(game["LIVE"], {AM: data}, permit=permit)
    gp = guard.approve(guard.assess(b"", data, lookup=None, mode="file"), [])
    with pytest.raises(writer.Refused):
        writer.write_files(game["LIVE"], {AM: data + b" "}, permit=permit, guard=gp)   # other bytes
    gp = guard.approve(guard.assess(b"", data, lookup=None, mode="file"), [])
    writer.write_files(game["LIVE"], {AM: data}, permit=permit, guard=gp)
    with pytest.raises(writer.Refused):
        writer.write_files(game["LIVE"], {AM: data}, permit=permit, guard=gp)      # used once
    permit.revoke()
    gp = guard.approve(guard.assess(b"", data, lookup=None, mode="file"), [])
    with pytest.raises(writer.Refused):
        writer.write_files(game["LIVE"], {AM: data}, permit=permit, guard=gp)


def test_reset_check():
    data = fixture_bytes("live_actionmaps.xml")
    n = len(actionmaps.parse(data).active)
    after = {"bindings": n, "before": "b1", "expect": [["spaceship_general", "v_flightready", "js1_button7"]]}
    assert editor.reset_check(after, {AM: data}) is None
    wiped = b'<ActionMaps>\n <ActionProfiles version="1">\n </ActionProfiles>\n</ActionMaps>\n'
    r = editor.reset_check(after, {AM: wiped})
    assert r and r["before"] == "b1"


def test_joystick_ids_and_swaps():
    assert joysticks.ids_from_guid("{80CC3344-0000-0000-0000-504944564944}") == (0x3344, 0x80CC)
    assert joysticks.ids_from_guid("{6F1D2B61-D5A0-11CF-BFC7-444553540000}") is None
    p = actionmaps.parse(fixture_bytes("live_actionmaps.xml"))
    sticks = joysticks.game_sticks(p)
    assert [s["js"] for s in sticks] == [1, 2, 3, 4, 5]
    assert sticks[1]["name"] == "LEFT VPC Stick WarBRD" and sticks[1]["product"] == 0x80CC
    assert sticks[2]["virtual"]
    # LEFT locked to 2 came up as 4, RIGHT locked to 4 came up as 2: one swap fixes both.
    cmds = joysticks.swap_commands({"L": 4, "R": 2, "T": 5}, {"L": 2, "R": 4, "T": 5})
    assert [c["command"] for c in cmds] == ["pp_resortdevices joystick 2 4"]
    # A three-way shuffle needs two swaps.
    cmds = joysticks.swap_commands({"A": 2, "B": 3, "C": 1}, {"A": 1, "B": 2, "C": 3})
    assert len(cmds) == 2
    live = [{"dev": 7, "name": "RIGHT VPC Stick WarBRD", "vendor": 0x3344, "product": 0x40CC},
            {"dev": 9, "name": "Unknown", "vendor": 1, "product": 2}]
    assert joysticks.match(live, sticks) == {7: 4}


def test_catalogue_labels_search_and_modes(tmp_path):
    cat = Catalogue("https://example.invalid", "test", root=tmp_path)
    cat.load(CATALOGUE, "LIVE")
    assert cat.label("LIVE", "v_autoland") == "Autoland"
    assert [a["name"] for a in cat.search("LIVE", "landing")] == ["v_toggle_landing_system"]
    assert "v_hidden_debug" not in [a["name"] for a in cat.search("LIVE", "")]
    assert cat.mode_names("LIVE") == {"tap", "hold", "double_tap", "delayed_press_long"}
    assert [a["name"] for a in cat.default_users("LIVE", "kb", "N")] == ["v_toggle_landing_system", "v_autoland"]
    with pytest.raises(ValueError):
        cat.load({"format": 2}, "PTU")


class _Prefs:
    def __init__(self, **v):
        self.v = {"game_backup": True, "game_cloud": False, **v}

    def get(self, k):
        return self.v.get(k)


def _manager(game, monkeypatch, running=()):
    from sevenhills_link import api
    from sevenhills_link.game.manager import GameSettings
    installs = detect.channels_in(game["root"])
    monkeypatch.setattr(detect, "running_game_folders", lambda: [game[c] for c in running])
    m = GameSettings(token=lambda: None, installs=lambda: installs, prefs=_Prefs(), on_refused=lambda e: None,
                     owner=lambda: None, telemetry_ok=lambda ch: True, base="https://example.invalid",
                     user_agent="test", api_module=api)
    m.catalogue.load(CATALOGUE, "LIVE")
    m.running = {c for c in running}
    return m


def on(actionmap: str, action: str, inp: str, kind: str | None = None) -> dict:
    return {"do": "on", "map": actionmap, "action": action, "input": inp} | ({"kind": kind} if kind else {})


def off(actionmap: str, action: str, js: int) -> dict:
    return {"do": "off", "map": actionmap, "action": action, "js": js}


def test_editor_save_ptu_writes_now_with_backup_first(home, game, monkeypatch):
    m = _manager(game, monkeypatch)
    m.catalogue.load(CATALOGUE, "PTU")
    assert layout.change(m, "PTU", [on("spaceship_movement", "v_toggle_landing_system", "js4_button14")]) == {"done": True}
    r = m.save("PTU")
    assert r["written"] and not r["waiting"]
    p = actionmaps.parse((game["PTU"] / AM).read_bytes())
    assert any(b.action == "v_toggle_landing_system" and b.input == "js4_button14" for b in p.bindings)
    assert m.store.latest("PTU")["kind"] == "before_restore"


def test_editor_live_locked_then_waits_for_game_to_close(home, game, monkeypatch):
    m = _manager(game, monkeypatch, running=("LIVE",))
    layout.change(m, "LIVE", [on("spaceship_general", "v_toggle_all_doorlocks", "js4_button14", "double")])
    with pytest.raises(writer.Refused):
        m.save("LIVE")
    m.unlock_live(True)
    before = (game["LIVE"] / AM).read_bytes()
    r = m.save("LIVE")
    assert r["waiting"] and (game["LIVE"] / AM).read_bytes() == before
    # The game closes: backup, then the waiting change is written.
    monkeypatch.setattr(detect, "running_game_folders", lambda: [])
    m.lock_live()          # locking again does not cancel what was already saved
    m.closed_at["LIVE"] = 1.0
    m.running = set()
    m._on_closed("LIVE")
    p = actionmaps.parse((game["LIVE"] / AM).read_bytes())
    b = next(b for b in p.bindings if b.action == "v_toggle_all_doorlocks")
    assert (b.input, b.activation) == ("js4_button14", "double_tap")
    assert m.pending.waiting("LIVE") == []
    assert m.pending.after["LIVE"]["before"]


def test_taking_the_place_of_two_is_three_changes(home, game, monkeypatch):
    m = _manager(game, monkeypatch)
    # In Costas's own file js1 button 11 already does two things (Autoland and the door locks).
    uses = m.uses("LIVE", "js1_button11")
    assert sorted(u["action"] for u in uses) == ["v_autoland", "v_toggle_all_doorlocks"]
    layout.change(m, "LIVE", [off(u["actionmap"], u["action"], 1) for u in uses] + [on("spaceship_movement", "v_toggle_landing_system", "js1_button11")])
    assert {(c.action, c.input) for c in m.pending.draft["LIVE"]} == {("v_toggle_all_doorlocks", "js1_ "), ("v_autoland", "js1_ "),
                                                                       ("v_toggle_landing_system", "js1_button11")}


def test_import_7bind_once(home, game, monkeypatch):
    from sevenhills_link.game import backup
    from sevenhills_link.game.store import Store
    src = Store(root=home / "7Bind" / "backups")
    r = backup.backup_channel(src, "LIVE", game["LIVE"])
    src.update(r["backup"]["id"], cloud={"id": r["backup"]["id"], "at": 1})
    m = _manager(game, monkeypatch)
    assert m.import_7bind() == 1
    assert m.store.get(r["backup"]["id"])["cloud"]
    assert m.store.pending_upload() == []
    assert m.import_7bind() == 0
