"""Hear the whole ship (shipview.py, voice.Callouts.feed_ship): the ship 7Net hands over in the
`hear` part of the party view, read by the same rule engine as the member's own telemetry."""

import time

from sevenhills_link import shipview, voice
from test_voice import FakePlayer, Net, wav


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000+00:00"


def view(now, shields=1.0, misl="nominal", state="ok", source="party", reported_by="pilot", parked=False, age=1.0, mode="scm", ship=True):
    s = {
        "vehicle_id": "AEGS_Idris_1", "label": "Idris-M", "reported_by": reported_by, "parked": parked,
        "crew_seated": ["pilot"], "crew_aboard": ["me", "eng"], "updated_at": iso(now - age),
        "ship": {"class_name": "AEGS_Idris", "annunciators": {"misl": misl, "hit": "nominal"}, "gear": "retracted", "landed": False,
                 "health": 1.0, "shields": {"level": shields, "faces": [shields] * 4}, "master_mode": mode, "spooled": False,
                 "weapons": {"items": [{"name": "g", "powered": True, "ready": True}], "countermeasures": [{"type": "noise", "amount": 10}]}},
    }
    return {"me": "me", "party": {"name": "Alpha"} if source == "party" else None,
            "hear": {"state": state, "from": source, "group": "Alpha" if source == "party" else "Operation Dawn",
                     "ship": s if ship and state == "ok" else None, "players": [{"user_id": "pilot", "name": "Crimson"}]}}


def test_the_frame_is_what_the_engine_reads():
    now = time.time()
    f = shipview.ship_frame(view(now, misl="major_on"), now)
    vs = f["vehicle"]["state"]
    assert vs["class_name"] == "AEGS_Idris" and vs["annunciators"]["misl"] == "MAJOR_ON"
    assert vs["master_mode"]["mode"] == "SCM" and vs["shields"]["level"] == 1.0
    assert f["weapons"]["countermeasures"] == [{"type": "NOISE", "amount": 10}]
    assert shipview.own_seat_has_ship(f)


def test_no_frame_when_7net_gives_no_ship_or_it_is_old_or_mine():
    now = time.time()
    assert shipview.ship_frame(None, now) is None
    assert shipview.ship_frame({"party": {"name": "x"}}, now) is None                     # an older 7Net: no hear part
    for state in ("rank", "lead_off", "no_group", "no_ship"):
        assert shipview.ship_frame(view(now, state=state), now) is None
    assert shipview.ship_frame(view(now, age=30), now) is None                           # nobody has reported for a while
    assert shipview.ship_frame(view(now, parked=True), now) is None
    assert shipview.ship_frame(view(now, reported_by="me"), now) is None                 # my own data: my own engine says it


def test_what_the_window_says():
    now = time.time()
    d = shipview.describe(view(now), now)
    assert d["state"] == "ok" and d["ship"] == "Idris-M" and d["aboard"] == 3 and d["seat_of"] == "Crimson" and d["from"] == "party"
    assert shipview.describe(view(now, source="event"), now)["from"] == "event"
    assert shipview.describe(view(now, age=60), now)["state"] == "waiting"
    assert shipview.describe(view(now, state="lead_off"), now)["state"] == "lead_off"
    assert shipview.describe(view(now, state="rank"), now)["state"] == "rank"
    assert shipview.describe(None, now)["state"] == "no_group"


def make(tmp_path, monkeypatch):
    net = Net(monkeypatch)
    net.sounds.update({"shields_low": wav(freq=800), "pull_up": wav(freq=820), "gear_up": wav(freq=840)})
    net.listed += ["shields_low", "pull_up", "gear_up"]
    net.FAMILY = {**Net.FAMILY, "shields_low": "shields", "pull_up": "missile", "gear_up": "missile"}
    player = FakePlayer()
    c = voice.Callouts(token=lambda: "7hl_x", folder=tmp_path / "co", player=player)
    c.sync(force=True)
    c.set(on=True)
    c.set(family="shields", family_on=True)
    return player, c


def test_crew_hear_the_ship_but_not_the_pilots_flying(tmp_path, monkeypatch):
    player, c = make(tmp_path, monkeypatch)
    assert c.whole_ship is True                                   # on unless the member turns it off
    assert "pull_up" in c.engine.cfg and "gear_up" in c.engine.cfg
    assert "pull_up" not in c.ship_engine.cfg and "gear_up" not in c.ship_engine.cfg
    now = time.time()
    on_foot = {"actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_ON_FOOT"}}}
    assert c.feed_ship(view(now), on_foot, now) == []             # first look: nothing
    assert c.feed_ship(view(now + 1, misl="major_on"), on_foot, now + 1) == ["missile"]
    assert player.said[-1] == ("missile.wav", 100)
    said = c.feed_ship(view(now + 2, shields=0.0), on_foot, now + 2)
    assert "shields_down" in said and "missile_clear" not in said   # missile_clear is not published here
    assert c.status()["ship"]["state"] == "ok"


def test_event_ship_is_heard_the_same_way(tmp_path, monkeypatch):
    player, c = make(tmp_path, monkeypatch)
    now = time.time()
    c.feed_ship(view(now, source="event"), None, now)
    assert c.feed_ship(view(now + 1, source="event", shields=0.0), None, now + 1) == ["shields_down"]
    assert c.status()["ship"]["from"] == "event"


def test_silent_when_off_or_when_my_own_seat_gives_the_ship(tmp_path, monkeypatch):
    player, c = make(tmp_path, monkeypatch)
    now = time.time()
    seated = shipview.ship_frame(view(now), now)                  # stands in for my own game's frame
    c.feed_ship(view(now), seated, now)
    assert c.feed_ship(view(now + 1, misl="major_on"), seated, now + 1) == []
    assert c.status()["ship"]["state"] == "own"
    c.set(whole_ship=False)
    c.feed_ship(view(now + 2), None, now + 2)
    assert c.feed_ship(view(now + 3, misl="major_on"), None, now + 3) == []
    assert c.status()["ship"]["state"] == "off"
    c.set(whole_ship=True, on=False)
    assert c.feed_ship(view(now + 4, misl="major_on"), None, now + 4) == []


def test_the_lead_or_the_rank_says_no(tmp_path, monkeypatch):
    player, c = make(tmp_path, monkeypatch)
    now = time.time()
    c.feed_ship(view(now), None, now)
    assert c.feed_ship(view(now + 1, state="lead_off"), None, now + 1) == []
    assert c.status()["ship"]["state"] == "lead_off"
    assert c.feed_ship(view(now + 2, state="rank"), None, now + 2) == []
    assert c.status()["ship"]["state"] == "rank"


def test_ship_actions_take_an_engineer_from_a_seat_that_is_not_the_pilots():
    seat = lambda role, loco="SEATED": {"actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_" + loco, "crew_role": "ACTOR_CREW_ROLE_" + role}}}
    assert shipview.seat_needs_engineer(seat("PILOT")) is False
    assert shipview.seat_needs_engineer(seat("GUNNER")) is True
    assert shipview.seat_needs_engineer(seat("CREW")) is True
    assert shipview.seat_needs_engineer(seat("UNSPECIFIED")) is False      # the game gives no role: not held against them
    assert shipview.seat_needs_engineer(seat("CREW", "ON_FOOT")) is False
    assert shipview.seat_needs_engineer(None) is False


def test_an_engineers_ship_with_no_party_and_no_event(tmp_path, monkeypatch):
    player, c = make(tmp_path, monkeypatch)
    now = time.time()
    v = view(now, source="engineer")
    v["hear"]["from"], v["hear"]["group"] = "engineer", None
    c.feed_ship(v, None, now)
    v2 = view(now + 1, source="engineer", shields=0.0)
    v2["hear"]["from"] = "engineer"
    assert c.feed_ship(v2, None, now + 1) == ["shields_down"]
    assert c.status()["ship"]["from"] == "engineer"
