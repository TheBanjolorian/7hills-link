"""Assist › Bindings, "Bindings in Link" (0.61.0, there since 0.61.1): off, no way leads to the game's bindings file."""

import hashlib
import os
import re
import time
from pathlib import Path

import pytest

from gamefix import game, home  # noqa: F401
from sevenhills_link import detect
from sevenhills_link.game import actionmaps, editor, gamefiles, guard, layout, ops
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
        with pytest.raises(ops.OpError, match="Bindings are off in Link"):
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


def test_the_switch_stands_on_the_bindings_page_and_off_there_is_nothing_to_change_with():
    ui = Path(__file__).parent.parent / "src" / "sevenhills_link" / "ui"
    main, own = ((ui / f).read_text(encoding="utf-8") for f in ("index.html", "bindings.html"))
    assert main.count('id="gChange"') == 1 and main.index('id="asTell"') < main.index('id="gChange"') < main.index('id="asPaneBind"') < main.index('id="asPaneBackup"')
    assert "Let Link change" not in main + own
    # Every button that opens New binding or changes a line is hidden (class ed) when bindings are off.
    for m in re.finditer(r'<button type="button" class="([^>]*?)onclick="(openNew|changeCard|moveCard|useFix|addKey)\(', own):
        before = own[max(0, m.start() - 20):m.start()]
        assert " ed" in m.group(1) or 'class="ed">' in before, m.group(0)
    assert "body.off .ed { display: none !important; }" in own and "function openNew(o = {}) {\n    if (!L.may_change) return" in own


# ---------------------------------------------------------------- bindings that changed, and not from Link (changed.py)

def rows(m) -> dict:
    return {r["key"]: (r["backup"], r["now"]) for r in (m.changed("LIVE") or {"rows": []})["rows"]}


def outside(game, *changes) -> bytes:  # noqa: F811
    """The game, or another program, changes the file."""
    f = game["LIVE"] / gamefiles.ACTIONMAPS
    new = editor.apply(f.read_bytes(), list(changes))
    f.write_bytes(new)
    os.utime(f, ns=(time.time_ns(), time.time_ns() + 1_000_000))
    return new


def two(m) -> list:
    return [b for b in m.profile("LIVE").active if b.kind == "joystick" and "button" in b.input][:2]


def to(b, inp) -> Change:
    return Change(b.actionmap, b.action, inp, b.activation, b.multitap, acks=[guard.ALL])


def key(b) -> str:
    return f"{b.actionmap}|{b.action}|js"


def test_the_first_look_and_a_file_written_again_are_no_news(m, game):  # noqa: F811
    assert m.changed("LIVE") is None
    outside(game)
    assert m.changed("LIVE") is None


def test_a_change_from_outside_is_told_until_it_is_kept(m, game, monkeypatch):  # noqa: F811
    a, b = two(m)
    m.changed("LIVE")
    outside(game, to(a, "js1_button31"), to(b, "js1_ "))
    assert rows(m) == {key(a): (a.input, "js1_button31"), key(b): (b.input, None)}
    assert m.status()["changed"]["n"] == 2
    again = GameSettings(token=lambda: None, installs=m._installs, prefs=Prefs(), on_refused=lambda e: None, owner=lambda: None,
                         telemetry_ok=lambda ch: True, base="https://example.invalid", user_agent="test", api_module=None)
    assert len(rows(again)) == 2                                # also after Link was restarted
    m.running = {"LIVE"}
    assert m.changed("LIVE") is None                            # the game writes the file when it closes
    m.running = set()
    m.keep_changed("LIVE")
    session(m, monkeypatch, game["LIVE"])
    assert m.changed("LIVE") is None


def test_put_back_the_ticked_and_keep_the_rest(m, game):  # noqa: F811
    a, b = two(m)
    m.changed("LIVE")
    outside(game, to(a, "js1_button31"), to(b, "js1_button32"))
    assert m.put_back_changed("LIVE", [key(a)])["written"]
    now = guard.rebinds(m.profile("LIVE"))
    assert now[(a.actionmap, a.action, "js")][0] == a.input and now[(b.actionmap, b.action, "js")][0] == "js1_button32"
    assert m.changed("LIVE") is None
    assert m.store.latest("LIVE")["kind"] == "before_restore"


def test_what_link_wrote_is_no_news_but_the_rest_still_is(m, game):  # noqa: F811
    a, b = two(m)
    m.changed("LIVE")
    outside(game, to(a, "js1_button31"))
    m.apply_now("LIVE", [to(b, "js1_button32")], "editor")
    assert list(rows(m)) == [key(a)]


def test_off_it_is_quiet_and_on_again_it_starts_from_there(m, game):  # noqa: F811
    a, _ = two(m)
    m.changed("LIVE")
    m.set_may_change(False)
    outside(game, to(a, "js1_button31"))
    assert m.changed("LIVE") is None
    with pytest.raises(ops.OpError):
        m.put_back_changed("LIVE", [key(a)])
    assert [x["result"] for x in m.backup_now() if x["channel"] == "LIVE"] == ["saved"]        # a backup can always be taken
    m.set_may_change(True)
    assert m.changed("LIVE") is None


def test_kept_the_watch_does_not_ask_the_same_again(m, game):  # noqa: F811
    m.backup("LIVE")
    m.changed("LIVE")
    axis = next(b for b in m.profile("LIVE").active if (b.actionmap, b.action) in guard.FLIGHT)
    outside(game, to(axis, "js1_ "))
    assert [w["key"] for w in m.flight_watch("LIVE")] == [key(axis)] == list(rows(m))
    m.keep_changed("LIVE")
    assert not m.flight_watch("LIVE") and not m.changed("LIVE")


def test_a_patch_is_asked_about_once(m, game):  # noqa: F811
    a, b = two(m)
    m.backup("LIVE")
    m.changed("LIVE")
    outside(game, to(a, "js1_ "), to(b, "js1_button32"))
    d = game["LIVE"] / gamefiles.DEFAULT_ACTIONS
    d.write_text(d.read_text().replace("4.10.201.48085", "5.0.202.10025"))
    m.backup("LIVE")
    assert m.patch_day("LIVE") and m.changed("LIVE") is None
    m.dismiss_patch_day("LIVE")
    assert m.patch_day("LIVE") is None and m.changed("LIVE") is None
