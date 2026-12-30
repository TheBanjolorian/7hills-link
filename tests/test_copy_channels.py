"""Copy between channels (0.61.0): several at once, the saved characters, LIVE with the word, and a new channel filled."""

import shutil

import pytest

from gamefix import fixture_bytes, game, home, make_channel  # noqa: F401
from sevenhills_link import detect
from sevenhills_link.game import gamefiles, ops, writer
from sevenhills_link.game.manager import GameSettings
from test_may_change import Prefs, folder

FACE = gamefiles.CHARACTERS_DIR + "/Åsa på bryggan.chf"
ALL = ["bindings", "settings", "profiles", "characters"]


@pytest.fixture
def m(home, game, monkeypatch):  # noqa: F811
    monkeypatch.setattr(detect, "running_game_folders", lambda: [])
    make_channel(game["root"], "HOTFIX", None)
    put(game["LIVE"], FACE, b"face from LIVE")
    return GameSettings(token=lambda: None, installs=lambda: detect.channels_in(game["root"]), prefs=Prefs(game_fill=False),
                        on_refused=lambda e: None, owner=lambda: None, telemetry_ok=lambda ch: True,
                        base="https://example.invalid", user_agent="test", api_module=None)


def put(ch, rel, data):
    (ch / rel).parent.mkdir(parents=True, exist_ok=True)
    (ch / rel).write_bytes(data)


def test_targets_say_what_is_there(m, game, monkeypatch):  # noqa: F811
    got = m.copy_targets("LIVE")
    assert [t["channel"] for t in got] == ["PTU", "HOTFIX"]
    assert got[0]["differ"] > 0 and not got[0]["new"]
    assert got[1]["new"] and got[1]["differ"] is None
    m.run_plan(m.plan_copy("LIVE", "PTU", ALL)["id"])
    assert m.copy_targets("LIVE")[0]["differ"] == 0
    assert [t["channel"] for t in m.copy_targets("PTU")] == ["HOTFIX", "LIVE"]      # LIVE last
    monkeypatch.setattr(m, "game_running", lambda ch: ch == "PTU")
    assert [t["running"] for t in m.copy_targets("LIVE")] == [True, False]


def test_several_in_one_go_leave_live_alone(m, game):  # noqa: F811
    before = folder(game["LIVE"])
    plans = [m.plan_copy("LIVE", ch, ALL) for ch in ("PTU", "HOTFIX")]
    assert not any(p["needs_word"] for p in plans)
    assert plans[0]["versions"] == ["4.10", "5.0"]
    for p in plans:
        m.run_plan(p["id"])
    for ch in ("PTU", "HOTFIX"):
        assert (game["root"] / ch / FACE).read_bytes() == b"face from LIVE"
        assert (game["root"] / ch / gamefiles.ACTIONMAPS).exists()
    assert folder(game["LIVE"]) == before


def test_a_saved_character_is_never_replaced(m, game):  # noqa: F811
    put(game["PTU"], FACE, b"face from PTU")
    m.run_plan(m.plan_copy("LIVE", "PTU", ALL)["id"])
    assert (game["PTU"] / FACE).read_bytes() == b"face from PTU"
    with pytest.raises(ops.OpError, match="has them already"):
        m.run_plan(m.plan_copy("LIVE", "PTU", ["characters"])["id"])


def test_characters_are_not_in_backups(m, game):  # noqa: F811
    assert FACE not in gamefiles.read_channel(game["LIVE"])
    b = m.backup("LIVE")["backup"]
    assert not any(gamefiles.group_of(r) == "characters" for r in m.store.files(b["id"]))
    assert "characters" not in m.status()["groups"] and "characters" in m.status()["copy_groups"]


@pytest.mark.parametrize("name", ["../x.chf", "a/b.chf", "a\\b.chf", "x.exe", "x.chf.exe", "c:x.chf", ".."])
def test_only_character_files_in_that_folder(name):
    assert not gamefiles.is_safe_rel(gamefiles.CHARACTERS_DIR + "/" + name)


def test_back_to_live_needs_the_word(m, game):  # noqa: F811
    before = folder(game["LIVE"])
    p = m.plan_copy("PTU", "LIVE", ["bindings"])
    for word in (None, "", "restore"):
        with pytest.raises(writer.Refused):
            m.run_plan(p["id"], word)
    assert folder(game["LIVE"]) == before
    r = m.run_plan(p["id"], "RESTORE")
    assert r["written"] == [gamefiles.ACTIONMAPS]
    assert m.store.files(r["before_restore"])[gamefiles.ACTIONMAPS] == fixture_bytes("live_actionmaps.xml")


def test_a_new_channel_is_filled_only_when_asked(m, game):  # noqa: F811
    live, ptu, hot = folder(game["LIVE"]), folder(game["PTU"]), game["root"] / "HOTFIX"
    assert m.fill_new() == [] and gamefiles.is_new(hot)
    m.prefs.set("game_fill", True)
    m.set_may_change(False)
    assert m.fill_new() == [] and gamefiles.is_new(hot)
    m.set_may_change(True)
    assert m.fill_new() == ["HOTFIX"]
    assert (hot / FACE).exists() and (hot / gamefiles.ATTRIBUTES).exists() and not (hot / "user.cfg").exists()
    assert folder(game["LIVE"]) == live and folder(game["PTU"]) == ptu
    assert m.fill_new() == []


def test_filling_waits_for_the_game_and_never_fills_live(m, game, monkeypatch):  # noqa: F811
    m.prefs.set("game_fill", True)
    monkeypatch.setattr(m, "game_running", lambda ch: True)
    assert m.fill_new() == [] and gamefiles.is_new(game["root"] / "HOTFIX")
    monkeypatch.setattr(m, "game_running", lambda ch: False)
    shutil.rmtree(game["LIVE"] / "user")
    assert m.fill_new() == [] and gamefiles.is_new(game["LIVE"])
