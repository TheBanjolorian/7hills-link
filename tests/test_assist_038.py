"""0.38.0: Assist (the helmet button), the air rules in a seat, the tracked contract's details
kept by the stream, and one switch per sound. The numbers are the ones measured on PTU 5.0 on
2026-12-18 (docs/TELEMETRY.md)."""

import json

from callout_frames import foot, ship
from sevenhills_link import assist, stream, voice
from sevenhills_link.callouts import Engine

from test_voice import make

VAC = 2.45e-06


class Prefs:
    def __init__(self, **kw):
        self.v = {"assist": True, "assist_helmet": True, **kw}

    def get(self, key):
        return self.v[key]


class Game:
    """A stand-in for the game stream: takes the action and answers."""

    def __init__(self, status="OK", can=True):
        self.sent, self.status, self.can = [], status, can

    def can_trigger(self):
        return self.can

    def trigger(self, action, hold_ms=0):
        self.sent.append(action)
        return {"ok": self.status == "OK", "status": self.status, "error": None if self.status == "OK" else "no"}


def run(a, steps, t=1000.0, dt=0.05):
    out = []
    for frame in steps:
        t += dt
        got = a.feed(frame, t)
        if got:
            out.append((round(t - 1000.0, 2), got))
    return out, t


def vacuum(oxygen, loco="EVA"):
    return foot(oxygen=oxygen, pressure=VAC, breathable=False, loco=loco)


def test_the_helmet_is_pressed_once_when_the_oxygen_goes(tmp_path):
    game, said = Game(), []
    a = assist.Assist(Prefs(), lambda: game, on_press=said.append, folder=tmp_path)
    # In the seat with air, the cabin opens (helmet on: oxygen stays), then the helmet comes off.
    steps = [ship(air=[100, 1.0, True])] * 20 + [ship(air=[100, VAC, False])] * 40 + [vacuum(100)] * 100 + [vacuum(0)] * 64 + [vacuum(100)] * 20
    pressed, _ = run(a, steps)
    assert pressed == [(8.05, "toggleEquipHelmet")] and game.sent == ["toggleEquipHelmet"]    # the first frame without oxygen, once
    assert len(said) == 1                                         # the callouts were told, for "Helmet on"
    entry = a.status()["log"][0]
    assert entry["result"] == "back" and entry["after_s"] == 3.2 and entry["where"] == "in EVA"
    assert entry["no_pressure"] is True and entry["unbreathable"] is True
    assert json.loads((tmp_path / "assist.json").read_text())["log"][0]["action"] == "helmet"


def test_never_a_second_press_while_the_oxygen_stays_gone(tmp_path):
    game = Game()
    a = assist.Assist(Prefs(), lambda: game, folder=tmp_path)
    pressed, t = run(a, [vacuum(100)] * 20 + [vacuum(0)] * 600)       # 30 s without oxygen
    assert len(pressed) == 1 and game.sent == ["toggleEquipHelmet"]
    assert a.status()["log"][0]["result"] == "still_gone"
    # Only after the oxygen has been back does the next event count.
    pressed, _ = run(a, [vacuum(100)] * 5 + [vacuum(0)] * 5, t=t)
    assert len(pressed) == 1 and len(game.sent) == 2


def test_helmet_on_in_vacuum_presses_nothing(tmp_path):
    game = Game()
    a = assist.Assist(Prefs(), lambda: game, folder=tmp_path)
    pressed, _ = run(a, [ship(air=[100, 1.0, True])] * 20 + [vacuum(100)] * 6000)    # five minutes outside, oxygen at 1
    assert pressed == [] and game.sent == []


def test_off_until_switched_on_and_no_late_press(tmp_path):
    game, prefs = Game(), Prefs(assist_helmet=False)
    a = assist.Assist(prefs, lambda: game, folder=tmp_path)
    assert a.wants_frames() is False
    pressed, t = run(a, [vacuum(100)] * 20 + [vacuum(0)] * 20)
    assert pressed == []
    prefs.v["assist_helmet"] = True                                # switched on in the middle of it
    pressed, _ = run(a, [vacuum(0)] * 40, t=t)
    assert pressed == [] and game.sent == []                       # the event was already on: no late press
    prefs.v["assist"] = False
    assert a.wants_frames() is False and a.status()["on"] is False


def test_a_respawn_presses_nothing(tmp_path):
    game = Game()
    a = assist.Assist(Prefs(), lambda: game, folder=tmp_path)
    empty = foot(oxygen=0, pressure=0.0, breathable=False, loco="UNSPECIFIED")
    loading = foot(oxygen=0, pressure=0.0, breathable=False)       # the player is back, the values are not
    pressed, _ = run(a, [foot(pressure=1.0)] * 20 + [empty] * 70 + [loading] * 26 + [foot(pressure=1.0)] * 40)
    assert pressed == [] and game.sent == []


def test_breathable_air_presses_nothing(tmp_path):
    game = Game()
    a = assist.Assist(Prefs(), lambda: game, folder=tmp_path)
    pressed, _ = run(a, [foot(pressure=1.0)] * 20 + [foot(oxygen=0, pressure=1.0, breathable=True)] * 40)
    assert pressed == []


def test_refused_by_the_game_is_logged_and_not_repeated(tmp_path):
    game = Game(status="FILTERED")
    a = assist.Assist(Prefs(), lambda: game, folder=tmp_path)
    pressed, _ = run(a, [vacuum(100)] * 20 + [vacuum(0)] * 300)
    assert len(game.sent) == 1
    e = a.status()["log"][0]
    assert e["result"] == "refused" and e["status"] == "FILTERED"


def test_no_game_actions_no_press(tmp_path):
    game = Game(can=False)
    a = assist.Assist(Prefs(), lambda: game, folder=tmp_path)
    pressed, _ = run(a, [vacuum(100)] * 20 + [vacuum(0)] * 40)
    assert pressed == [] and a.status()["can_press"] is False


# ------------------------------------------------------------------ the rules say it

AIR = {"pressure_lost": {"below_pct": 50}, "suffocating": {"repeat_s": 5}, "oxygen_restored": {}, "helmet_on": {},
       "oxygen_low": {"below_pct": 25}, "unbreathable": {"quiet_s": 60}}


def said(e, steps, t=1000.0, dt=0.2):
    out = []
    for frame in steps:
        t += dt
        out += [(round(t - 1000.0, 1), k) for k, _ in e.feed(frame, [], t)]
    return out, t


def test_pressure_lost_in_the_seat_then_suffocating_then_helmet_on():
    e = Engine()
    e.configure(AIR)
    got, t = said(e, [ship(air=[100, 1.0, True])] * 5 + [ship(air=[100, VAC, False])] * 5 + [vacuum(100)] * 5 + [vacuum(0)] * 3)
    assert got == [(1.2, "pressure_lost"), (3.2, "suffocating")]       # not "unbreathable" on top, not "oxygen low"
    e.note_helmet(t)                                                    # Link pressed the helmet button
    got, _ = said(e, [vacuum(0)] * 15 + [vacuum(100)] * 3, t=t)
    assert [k for _, k in got] == ["helmet_on"]                        # not "oxygen restored" as well


def test_oxygen_restored_without_a_press_and_seat_changes_keep_the_air():
    e = Engine()
    e.configure({k: v for k, v in AIR.items() if k != "helmet_on"})
    got, _ = said(e, [vacuum(100)] * 5 + [vacuum(0)] * 2 + [ship(air=[0, VAC, False])] * 2 + [ship(air=[100, 1.0, True])] * 2)
    assert [k for _, k in got] == ["suffocating", "oxygen_restored"]


def test_the_contract_details_are_kept_for_the_callouts_only():
    first = foot(contract=["c1", "Go", 0, None])
    later = foot()
    later["actor"]["state"]["tracked_contract"] = {"revision": 1}
    kept = stream.keep_contract(first, None)
    assert kept["details"]["contract_id"] == "c1"
    assert stream.keep_contract(later, kept) is kept
    seen = stream.with_contract(later, kept)
    assert seen["actor"]["state"]["tracked_contract"]["details"]["contract_id"] == "c1"
    assert "details" not in later["actor"]["state"]["tracked_contract"]          # the frame that is uploaded is untouched
    later["actor"]["state"]["tracked_contract"]["revision"] = 2                   # a new revision: the old details are not it
    assert stream.keep_contract(later, kept) is None and stream.with_contract(later, None) is later
    assert stream.keep_contract(foot(), kept) is None                             # no contract tracked any more


def test_one_switch_per_sound(tmp_path, monkeypatch):
    net, player, c = make(tmp_path, monkeypatch)
    net.sounds["unbreathable"] = net.sounds["oxygen_low"]
    net.listed.append("unbreathable")
    net.FAMILY = {**net.FAMILY, "unbreathable": "air"}
    c.sync(force=True)
    c.set(on=True)
    c.set(family="air", family_on=True)
    assert {"oxygen_low", "unbreathable"} <= set(c.engine.cfg)
    c.set(key="unbreathable", key_on=False)                        # one sound off, its family stays on
    assert "unbreathable" not in c.engine.cfg and "oxygen_low" in c.engine.cfg
    air = next(f for f in c.status()["families"] if f["key"] == "air")
    assert air["on"] is True and {s["key"]: s["on"] for s in air["sounds"]} == {"oxygen_low": True, "unbreathable": False}
    again = voice.Callouts(token=lambda: "7hl_x", folder=tmp_path / "co", player=player)      # kept over a restart
    assert again.key_choices == {"unbreathable": False}
    c.set(key="unbreathable", key_on=True)                         # back to what its family says: no choice of its own
    assert c.key_choices == {}
    c.set(key="oxygen_low", key_on=False)
    c.set(family="air", family_on=False)                           # the family's switch sets all of them
    c.set(family="air", family_on=True)
    assert c.key_choices == {} and {"oxygen_low", "unbreathable"} <= set(c.engine.cfg)
    c.set(family="air", family_on=False)
    c.set(key="oxygen_low", key_on=True)                           # one sound on in a family that is off
    assert "oxygen_low" in c.engine.cfg and "unbreathable" not in c.engine.cfg


def test_listen_plays_a_sound_whatever_the_switches_say(tmp_path, monkeypatch):
    """0.39.1: hear a callout before switching it on."""
    net, player, c = make(tmp_path, monkeypatch)
    c.sync(force=True)
    assert c.on is False and c.preview("oxygen_low") is True      # main switch off, family off
    assert player.said[-1][0].startswith("oxygen_low") or len(player.said) == 1
    assert c.preview("not_a_callout") is False
