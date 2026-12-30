"""Mouse buttons bound from Link (0.61.0): written the way the game writes them, in the place of what was there."""

import pytest

from gamefix import game, home  # noqa: F401
from sevenhills_link.game import guard, keycaps
from test_bindings_window import GEAR, desk, on  # noqa: F401
from test_bindlist import longer, look, row

SCAN = ("spaceship_movement", "v_mouse_thing")


def put(desk, line, raw):  # noqa: F811
    assert desk.api.change("LIVE", [on(*line, raw)])["ok"] == {"done": True}


def lines(desk, line) -> list[str]:  # noqa: F811
    from sevenhills_link.game import layout
    return sorted(b.input for b in layout.profiles(desk.m, "LIVE")[2].bindings if (b.actionmap, b.action) == line)


def test_a_mouse_button_takes_the_place_of_the_key(desk):  # noqa: F811
    longer(desk)                                    # the game's own N on the landing gear
    got = look(desk, GEAR, "mo1_mouse5")
    assert (got["raw"], got["now"], got["on"], got["stop"]) == ("kb1_mouse5", "kb1_n", [], "")
    put(desk, GEAR, "mo1_mouse5")
    assert "kb1_mouse5" in lines(desk, GEAR) and not any(x.startswith("mo") for x in lines(desk, GEAR))
    r = row(desk, GEAR, "kb")
    assert (r["raw"], r["device"], r["face"]["cap"], r["was"]) == ("kb1_mouse5", "mouse", "mouse5", "kb1_n")


def test_an_action_the_game_has_on_the_mouse_is_written_as_the_mouse(desk):  # noqa: F811
    longer(desk, spaceship_movement=[{"name": SCAN[1], "label": "Mouse thing", "defaults": {"mo": "mouse3"}}])
    put(desk, SCAN, "kb1_lalt+mouse4")
    assert lines(desk, SCAN) == ["mo1_lalt+mouse4"]
    assert look(desk, SCAN, "kb1_lalt+mouse4")["now"] == "mo1_lalt+mouse4"
    # From the player's own mouse button to a key: in its place, not beside it. A key is still a key in the lists.
    put(desk, SCAN, "kb1_k")
    assert lines(desk, SCAN) == ["mo1_k"] and row(desk, SCAN, "mo")["device"] == "keyboard"


def test_both_ways_of_writing_it_are_one_button(desk):  # noqa: F811
    longer(desk, spaceship_movement=[{"name": SCAN[1], "label": "Mouse thing", "defaults": {"mo": "mouse3"}}])
    put(desk, SCAN, "kb1_mouse5")
    got = look(desk, GEAR, "kb1_mouse5")
    assert got["raw"] == "kb1_mouse5" and [(x["raw"], x["meets"]) for x in got["on"]] == [("mo1_mouse5", "press")] and got["clash"]
    put(desk, GEAR, "kb1_mouse5")
    assert row(desk, GEAR, "kb")["clash"] == row(desk, SCAN, "mo")["clash"] == "press"


def test_what_a_press_does_is_found_either_way(desk):  # noqa: F811
    from sevenhills_link.game import actionmaps
    real = desk.m.profile("LIVE")
    real.bindings.append(actionmaps.Binding(*GEAR, "kb1_mouse4", "keyboard", 1, "mouse4", removed=False))
    desk.m.profile = lambda ch: real
    assert [u["action"] for u in desk.m.uses("LIVE", "mo1_mouse4") if u["source"] == "mine"] == [GEAR[1]]


def test_the_wheel_and_words(desk):  # noqa: F811
    put(desk, GEAR, "kb1_lctrl+mwheel_up")
    assert "kb1_lctrl+mwheel_up" in lines(desk, GEAR)
    assert guard.label_input("kb1_mouse5") == guard.label_input("mo1_mouse5") == "Mouse 5"
    assert guard.label_input("mo1_n") == "Key N" and guard.label_input("kb1_mwheel_up") == "Mouse Wheel up"


@pytest.mark.parametrize("raw,want", [("mo1_mouse4", "km_mouse4"), ("KB1_mouse4", "km_mouse4"), ("kb1_n+lalt", "km_lalt+n"), ("js2_button4", "js2_button4")])
def test_spot(raw, want):
    assert keycaps.spot(raw) == want
