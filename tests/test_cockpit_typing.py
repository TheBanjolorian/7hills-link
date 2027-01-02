"""EdgeWindow.type_in: the keyboard goes to the text box that is written in, and back to the game (0.63.1)."""

from types import SimpleNamespace as NS

import pytest

from sevenhills_link import edgekit, edgewin


@pytest.fixture
def did(monkeypatch):
    said = []
    monkeypatch.setattr(edgekit, "no_activate_tree", lambda h, on=True: said.append(("noactivate", h, on)))
    monkeypatch.setattr(edgekit, "give_focus", lambda h: said.append(("focus", h)))
    monkeypatch.setattr(edgekit, "game_frame", lambda: {"hwnd": "game"})
    monkeypatch.setattr(edgekit, "has_focus", lambda h: True)
    return said


def window(game=(0, 0, 10, 10)):
    w = NS(typing="", _game=game, _hwnd=lambda key: "w-" + key)
    w.type_in = lambda key, on: edgewin.EdgeWindow.type_in(w, key, on)
    return w


def test_the_box_gets_the_keyboard_and_the_game_gets_it_back(did):
    w = window()
    w.type_in(edgewin.MAIN, True)
    assert w.typing == edgewin.MAIN and did == [("noactivate", "w-main", False), ("focus", "w-main")]
    did.clear()
    w.type_in(edgewin.MAIN, False)
    assert w.typing == "" and did == [("focus", "game"), ("noactivate", "w-main", True)]


def test_a_window_the_member_went_on_to_keeps_the_focus(did, monkeypatch):
    w = window()
    w.type_in(edgewin.MAIN, True)
    did.clear()
    monkeypatch.setattr(edgekit, "has_focus", lambda h: False)
    w.type_in(edgewin.MAIN, False)
    assert did == [("noactivate", "w-main", True)]


def test_without_the_game_nothing_is_moved(did):
    w = window(game=None)
    w.type_in(edgewin.MAIN, True)
    w.type_in(edgewin.MAIN, False)
    assert did == []


def test_another_window_cannot_end_it(did):
    w = window()
    w.type_in("fight", True)
    did.clear()
    w.type_in(edgewin.MAIN, False)
    assert w.typing == "fight" and did == []
