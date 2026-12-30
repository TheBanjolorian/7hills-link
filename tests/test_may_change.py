"""Assist › Backup, "Let Link change my bindings" (0.61.0): off, no way leads to the game's bindings file."""

import hashlib

import pytest

from gamefix import game, home  # noqa: F401
from sevenhills_link import detect
from sevenhills_link.game import actionmaps, gamefiles, guard, layout, ops
from sevenhills_link.game.editor import Change
from sevenhills_link.game.manager import GameSettings


class Prefs:
    def __init__(self, **v):
        self.v = {"game_backup": True, "game_cloud": False, "game_change": True, **v}

    def get(self, k):
        return self.v.get(k)

    def set(self, k, v):
        self.v[k] = v


@pytest.fixture
def m(home, game, monkeypatch):  # noqa: F811
    monkeypatch.setattr(detect, "running_game_folders", lambda: [])
    installs = detect.channels_in(game["root"])
    return GameSettings(token=lambda: None, installs=lambda: installs, prefs=Prefs(), on_refused=lambda e: None, owner=lambda: None,
                        telemetry_ok=lambda ch: True, base="https://example.invalid", user_agent="test", api_module=None)


def folder(root) -> dict:
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


def session(m, monkeypatch, live) -> None:
    """The game starts, closes, and its files have settled."""
    for running in ([live], []):
        monkeypatch.setattr(detect, "recent_game_folders", lambda r=running: r)
        m._watch()
    m._due = dict.fromkeys(m._due, 0)
    m._watch()


def a_change(m, inp="js1_button31") -> Change:
    b = next(b for b in m.profile("LIVE").active if b.kind == "joystick" and "button" in b.input)
    return Change(b.actionmap, b.action, inp, acks=[guard.ALL])


@pytest.mark.parametrize("on", [True, False])
def test_a_session_with_nothing_saved_leaves_the_game_folder_alone(m, game, monkeypatch, on):  # noqa: F811
    m.set_may_change(on)
    before = folder(game["root"])
    for _ in range(3):
        session(m, monkeypatch, game["LIVE"])
    assert m.closed_at["LIVE"] and m.store.list("LIVE")          # it did see the game close, and took its backup
    assert folder(game["root"]) == before


def test_a_saved_change_is_written_once(m, game, monkeypatch):  # noqa: F811
    f = game["LIVE"] / gamefiles.ACTIONMAPS
    was = f.read_bytes()
    m.pending.add_waiting("LIVE", [a_change(m)])
    session(m, monkeypatch, game["LIVE"])
    assert f.read_bytes() != was
    f.write_bytes(was)                                          # the player, or another program, has it another way
    at = f.stat().st_mtime_ns
    session(m, monkeypatch, game["LIVE"])
    assert f.read_bytes() == was and f.stat().st_mtime_ns == at


def test_off_what_waits_is_not_written_and_not_lost(m, game, monkeypatch):  # noqa: F811
    before = folder(game["root"])
    m.pending.add_waiting("LIVE", [a_change(m)])
    m.set_may_change(False)
    session(m, monkeypatch, game["LIVE"])
    m.set_may_change(True)
    session(m, monkeypatch, game["LIVE"])
    assert folder(game["root"]) == before
    assert not m.pending.waiting("LIVE") and len(m.pending.draft["LIVE"]) == 1


def test_off_every_way_to_the_file_says_no(m, game):  # noqa: F811
    c = a_change(m)
    m.apply_now("LIVE", [c], "putback")
    write, backup = m.last_write("LIVE")["id"], m.store.list("LIVE")[0]["id"]
    m.unlock_live(True)
    plan = m.plan_restore(backup, "LIVE", ["bindings"])["id"]
    m.set_may_change(False)
    before = folder(game["root"])
    assert not m.live_unlocked()
    for fn in (lambda: m.save("LIVE"), lambda: m.undo_write(write), lambda: m.put_back("LIVE", c.actionmap, c.action, "js", backup),
               lambda: m.apply_now("LIVE", [c], "undo"), lambda: m.plan_copy("LIVE", "PTU", ["bindings"]),
               lambda: m.plan_restore(backup, "LIVE", ["bindings"]), lambda: m.run_plan(plan, "RESTORE"),
               lambda: layout.change(m, "LIVE", [{"do": "off", "map": c.actionmap, "action": c.action, "js": 1}])):
        with pytest.raises(ops.OpError, match="does not change your bindings"):
            fn()
    assert folder(game["root"]) == before


def test_off_link_asks_nothing_about_them(m, game):  # noqa: F811
    m.backup("LIVE")
    good = m.store.list("LIVE")[0]["id"]
    m.set_known_good("LIVE", good)
    f = game["LIVE"] / gamefiles.ACTIONMAPS
    axes = [b for b in actionmaps.parse(f.read_bytes()).active if (b.actionmap, b.action) in guard.FLIGHT]
    m.apply_now("LIVE", [Change(b.actionmap, b.action, "js1_ ", acks=[guard.ALL]) for b in axes[:1]], "editor")
    m.pending.after["LIVE"] = {"checked": True, "write": m.last_write("LIVE")["id"]}
    assert m.flight_watch("LIVE") and m.keep_card("LIVE") and m.known_good("LIVE")
    said, m._notify = [], lambda *a: said.append(a)
    m.set_may_change(False)
    s = m.status()
    assert s["prefs"]["change"] is False
    assert not (s["watch"] or s["keep"] or s["known_good"] or s["patch_day"] or s["editor"]["reset"] or said)
    assert layout.layout(m, "LIVE")["may_change"] is False and layout.layout(m, "LIVE")["sticks"]


def test_the_page_hears_of_the_switch(m):
    was = layout.revision(m, "LIVE")
    m.set_may_change(False)
    assert layout.revision(m, "LIVE") != was
