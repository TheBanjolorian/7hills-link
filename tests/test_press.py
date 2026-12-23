"""How a button is pressed and when one press sets off two actions (game/press.py), and the rule where Link
tells of it: the Game tab, the Edge screen, the bindings sheet and the CSV.

catalogue_live.json is 147 actions out of the game's own list, with their real names, press types and
joystick defaults; the bindings are Costas's own LIVE file."""

import json
import re
from types import SimpleNamespace

import pytest

from gamefix import FIX, game, home  # noqa: F401 - the fixtures
from sevenhills_link import api, detect
from sevenhills_link.game import actionmaps, export, gamefiles, press
from sevenhills_link.game.manager import GameSettings


@pytest.fixture
def manager(home, game, monkeypatch):  # noqa: F811
    installs = detect.channels_in(game["root"])
    monkeypatch.setattr(detect, "running_game_folders", lambda: [])
    prefs = SimpleNamespace(get=lambda k: {"game_backup": True, "game_cloud": False}.get(k))
    m = GameSettings(token=lambda: None, installs=lambda: installs, prefs=prefs, on_refused=lambda e: None, owner=lambda: "Test",
                     telemetry_ok=lambda ch: True, base="https://example.invalid", user_agent="test", api_module=api)
    m.catalogue.load(json.loads((FIX / "catalogue_live.json").read_text(encoding="utf-8")), "LIVE")
    return m


@pytest.mark.parametrize("mode, taps, axis, want", [
    ("tap", None, False, "tap"), ("tap_quicker", None, False, "tap"), ("press", None, False, "press"), ("press_quicker", None, False, "press"),
    ("delayed_press", None, False, "hold"), ("delayed_press_medium", None, False, "hold"), ("delayed_hold_long", None, False, "hold"),
    ("hold", None, False, "while"), ("hold_no_retrigger", None, False, "while"), ("all", None, False, "while"),
    ("double_tap", None, False, "double"), ("double_tap_nonblocking", None, False, "double"), ("press", 2, False, "double"),
    ("", None, False, "press"), (None, None, True, "while")])
def test_the_games_press_types_are_five_for_a_player(mode, taps, axis, want):
    assert press.kind(mode, taps, axis) == want


@pytest.mark.parametrize("a, b, want", [
    (("spaceship_movement", "tap"), ("spaceship_quantum", "hold"), ""),            # a tap and a hold on one button
    (("seat_general", "press"), ("spaceship_movement", "hold"), "hold"),           # at once, and the other a moment later
    (("seat_general", "hold"), ("spaceship_movement", "hold"), "hold"),
    (("seat_general", "tap"), ("spaceship_movement", "press"), "press"),
    (("spaceship_weapons", "while"), ("spaceship_missiles", "press"), ""),         # guns or missiles: one operator mode at a time
    (("spaceship_weapons", "while"), ("spaceship_defensive", "press"), "press"),   # countermeasures answer in every mode
    (("player", "press"), ("spaceship_movement", "press"), ""),                    # on foot, or in the seat
    (("turret_movement", "press"), ("spaceship_weapons", "press"), "press"),       # guns answer in a turret too
    (("turret_movement", "press"), ("spaceship_movement", "press"), ""),
    (("spectator", "press"), ("spaceship_movement", "press"), ""),                 # Link cannot know when that is open
    (("player_input_optical_tracking", "press"), ("player", "press"), "press"),
    (("", "while"), ("player", "press"), "press"),                                 # Link's own answer wherever you are
    (("seat_general", "press"), ("spaceship_movement", "double"), "")])
def test_when_one_press_does_two_things(a, b, want):
    assert press.meet(a, b) == press.meet(b, a) == press.clash([a, b]) == want


def test_only_the_real_clash_is_reported(manager):
    prof, kinds = manager.profile("LIVE"), manager.kinds("LIVE")
    assert [(c["input"], c["press"], c["actions"]) for c in actionmaps.conflicts(prof, kinds)] == [
        ("js1_button11", "hold", ["v_autoland", "v_toggle_all_doorlocks"])]
    # Without the game's list the old rule still stands: the same input and no press type of its own.
    assert len(actionmaps.conflicts(prof)) > 1
    assert manager.status()["conflicts"][0]["input"] == "js1_button11"
    assert [(c["input"], c["same_mode"]) for c in manager.clashes("LIVE")] == [("js1_button11", True)]


def test_the_sheet_and_the_csv_follow_the_same_rule(manager, game):  # noqa: F811
    files = {gamefiles.ACTIONMAPS: (game["LIVE"] / gamefiles.ACTIONMAPS).read_bytes()}
    rows = [r.split(",") for r in export.csv_text(files, manager.kinds("LIVE")).splitlines()]
    assert sorted(r[5] for r in rows[1:] if r[-1] == "yes") == ["v_autoland", "v_toggle_all_doorlocks"]
    said = lambda kind: re.findall(r"<li><b>(\w+)</b>", export.html_sheet(files, {"channel": "LIVE"}, None, kind))  # noqa: E731
    assert said(manager.kinds("LIVE")) == ["js1_button11"] and said(None) == ["js1_button11", "js2_button6", "js4_button4"]
