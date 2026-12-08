"""The black box (blackbox.py): made-up telemetry frames and Game.log lines in, recordings out."""

import time
from datetime import datetime, timezone

from sevenhills_link import blackbox
from sevenhills_link.api import ApiError


def frame(shield=1.0, faces=None, hull=1.0, hit=False, misl=False, decoy=8, thr="NOMINAL", hp=1.0, rad=0.0, power=True,
          alt=3.4e38, ralt=None, pr=1.0):
    ann = {"hit": "ANNUNCIATOR_STATE_" + ("MINOR" if hit else "NOMINAL"), "misl": "ANNUNCIATOR_STATE_" + ("MAJOR" if misl else "NOMINAL"),
           "thr": "ANNUNCIATOR_STATE_" + thr}
    instruments = {"speed": 210.0, "altitude": alt, "boost": {"engaged": False, "critical": False}}
    if ralt is not None:
        instruments["radar_altitude"] = ralt
    return {
        "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_SEATED", "seat_name": "Pilot", "crew_role": "ACTOR_CREW_ROLE_PILOT"},
                  "vitals": {"health": {"current": hp * 100, "max": 100}, "pressure": pr}, "environment": {"ambient_radiation_rate": rad}},
        "vehicle": {"state": {
            "name": "RSI_Constellation_Andromeda_123", "class_name": "RSI_Constellation_Andromeda", "health": hull,
            "shields": {"level": shield, "faces": faces if faces is not None else [shield] * 4},
            "master_mode": {"mode": "VEHICLE_MASTER_MODE_SCM"}, "annunciators": ann,
            "power": {"powerplants": power, "engines": True},
            "flight": {"state": {"is_landed": False, "gear": "RETRACTED"}, "instruments": instruments},
        }},
        "weapons": {"weapons": [{"is_powered": True, "ready_to_fire": True}, {"is_powered": True, "ready_to_fire": False}],
                    "countermeasures": [{"type": "COUNTERMEASURE_TYPE_DECOY", "amount": decoy}, {"type": "COUNTERMEASURE_TYPE_NOISE", "amount": 6}]},
    }


class Sent:
    def __init__(self, fail=None):
        self.bodies, self.fail = [], fail

    def __call__(self, body):
        if self.fail:
            raise self.fail
        self.bodies.append(body)
        return {"ok": True}


def box(tmp_path, send=None, handle="TheBanjolorian"):
    b = blackbox.BlackBox(send=send or Sent(), ready=lambda: True, queue_dir=tmp_path / "q", handle=lambda: handle)
    return b


def drain(b):
    while b._out:
        b._deliver(b._out.popleft())


def run(b, seconds, start, make=lambda t: frame(), events_at=None):
    """Feed `seconds` of frames at 5 a second from `start`; events_at: {time: [events]}."""
    n = int(seconds * blackbox.HZ)
    for i in range(n):
        t = start + i / blackbox.HZ
        ev = (events_at or {}).get(round(t, 1), [])
        b.feed(make(t), ev, now=t)
    return start + n / blackbox.HZ


def test_sample_keeps_the_values_the_box_shows():
    s = blackbox.sample(frame(shield=0.5, hull=0.8, thr="MAJOR", decoy=4, rad=1.25))
    assert s["shield"] == 0.5 and s["hull"] == 0.8 and s["mode"] == "SCM"
    assert s["l_thr"] == 2 and s["l_hit"] == 0 and s["p_powerplants"] == 1
    assert s["decoy"] == 4 and s["noise"] == 6 and s["guns_on"] == 2 and s["guns_ready"] == 1
    assert s["seat"] == "Pilot" and s["hp"] == 1.0 and s["rad"] == 1.25
    assert s["alt"] is None and s["ralt"] is None          # in space the game sends FLT_MAX
    assert blackbox.sample(None) is None


def test_sample_keeps_altitude_and_radar_altitude_near_a_planet():
    s = blackbox.sample(frame(alt=1234.6, ralt=87.4))
    assert s["alt"] == 1235 and s["ralt"] == 87
    s = blackbox.sample(frame(alt=950.0, ralt=3.4e38))
    assert s["alt"] == 950 and s["ralt"] is None
    s = blackbox.sample(frame(alt=float("nan")))
    assert s["alt"] is None


def test_sample_keeps_the_pressure_where_the_member_is():
    assert blackbox.sample(frame())["pr"] == 1.0
    assert blackbox.sample(frame(pr=0.4567))["pr"] == 0.46          # a breached cabin
    assert blackbox.sample(frame(pr=None))["pr"] is None


def test_death_sends_two_minutes_with_markers(tmp_path):
    sent = Sent()
    b = box(tmp_path, sent)
    t0 = 1_000_000.0

    def shields(t):
        x = t - t0
        lvl = max(0.0, 1.0 - max(0.0, x - 150) / 20)      # falls from 150 s, empty at 170 s
        return frame(shield=lvl, faces=[lvl, 1.0, 1.0, 1.0], hit=150 <= x < 170)

    end = run(b, 180, t0, shields, {round(t0 + 175.0, 1): ["EVENT_TYPE_ACTOR_DEAD"]})
    run(b, 3, end, shields)
    drain(b)
    assert len(sent.bodies) == 1
    rec = blackbox.decode(sent.bodies[0]["data"])
    assert rec["trigger"] == "dead" and rec["vehicle_class"] == "RSI_Constellation_Andromeda" and rec["seat"] == "Pilot"
    span = (rec["t"][-1] - rec["t"][0]) / 1000
    assert 120 <= span <= 123
    keys = [k for _, k in rec["markers"]]
    assert "shields_half" in keys and "shields_down" in keys and "front_shield_down" in keys and "taking_hits" in keys
    assert any(e == "ACTOR_DEAD" for _, e in rec["events"])
    assert len(rec["c"]["shield"]) == len(rec["t"])


def test_one_incident_one_recording(tmp_path):
    """ACTOR_DEAD, then the corpse line about 30 s later: still one recording."""
    sent = Sent()
    b = box(tmp_path, sent)
    t0 = time.time() - 200
    b.feed_log_line("<2026-12-05T00:00:00.000Z> [Notice] <AttachmentReceived> Player[TheBanjolorian] Attachment[body_01_noMagicPocket_926147114481, body_01, 926147114481] Status[persistent] Port[Body_ItemPort] Elapsed[1]", now=t0)
    death = t0 + 150
    end = run(b, 155, t0, events_at={round(death, 1): ["EVENT_TYPE_ACTOR_DEAD"]})
    run(b, 40, end)
    iso = datetime.fromtimestamp(death + 30, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    b.feed_log_line(f"<{iso}> [Notice] <CSCActorCorpseUtils::PopulateItemPortForItemRecoveryEntitlement> Adding non kept item [CSCActorCorpseUtils] Item 'body_01_noMagicPocket_926147114481 - Class(body_01)'", now=death + 31)
    run(b, 5, death + 31)
    drain(b)
    assert len(sent.bodies) == 1


def test_corpse_line_alone_triggers_and_old_lines_do_not(tmp_path):
    sent = Sent()
    b = box(tmp_path, sent)
    now = time.time()
    b.feed_log_line("<2026-01-01T00:00:00.000Z> [Notice] <AttachmentReceived> Player[TheBanjolorian] Attachment[body_01_noMagicPocket_42000000001, body_01, 42000000001] Status[persistent] Port[Body_ItemPort] Elapsed[1]", now=now)
    run(b, 100, now - 100)
    old = "<2026-01-01T00:00:00.000Z> [Notice] <CSCActorCorpseUtils::X> Item 'body_01_noMagicPocket_42000000001 - Class(body_01)'"
    b.feed_log_line(old, now=now)
    run(b, 5, now)
    drain(b)
    assert sent.bodies == []
    iso = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    other = f"<{iso}> [Notice] <CSCActorCorpseUtils::X> Item 'body_01_noMagicPocket_77700000001 - Class(body_01)'"
    b.feed_log_line(other, now=now + 1)
    run(b, 3, now + 5)
    drain(b)
    assert sent.bodies == []                   # someone else's body
    mine = f"<{iso}> [Notice] <CSCActorCorpseUtils::X> Item 'body_01_noMagicPocket_42000000001 - Class(body_01)'"
    b.feed_log_line(mine, now=now + 8)
    run(b, 3, now + 8)
    drain(b)
    assert len(sent.bodies) == 1
    assert blackbox.decode(sent.bodies[0]["data"])["trigger"] == "dead"


def test_crash_line_is_a_lost_ship(tmp_path):
    sent = Sent()
    b = box(tmp_path, sent)
    now = time.time()
    run(b, 30, now - 30)
    iso = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    b.feed_log_line(f"<{iso}> [Notice] <FatalCollision> Fatal Collision occured for vehicle ANVL_Lightning_F8C_Exec_1 [Part: x, Pos: y, Zone: z, PlayerPilot: 1] after hitting entity: UNKNOWN", now=now)
    run(b, 3, now)
    drain(b)
    assert blackbox.decode(sent.bodies[0]["data"])["trigger"] == "ship_lost"


def test_save_button(tmp_path):
    sent = Sent()
    b = box(tmp_path, sent)
    assert b.save() is False                  # nothing recorded yet
    run(b, 10, time.time() - 10)
    assert b.save() is True
    drain(b)
    assert blackbox.decode(sent.bodies[0]["data"])["trigger"] == "manual"


def test_offline_queues_and_sends_later(tmp_path):
    down = Sent(fail=ApiError(0, "no network"))
    b = box(tmp_path, down)
    run(b, 10, time.time() - 10)
    b.save()
    drain(b)
    assert len(list((tmp_path / "q").glob("*.json"))) == 1
    up = Sent()
    b._send = up
    b._retry_queue()
    assert len(up.bodies) == 1 and not list((tmp_path / "q").glob("*.json"))


def test_refused_recording_is_not_queued(tmp_path):
    b = box(tmp_path, Sent(fail=ApiError(403, "Not for your rank", "not_for_rank")))
    run(b, 10, time.time() - 10)
    b.save()
    drain(b)
    assert not (tmp_path / "q").exists() or not list((tmp_path / "q").glob("*.json"))
    assert b.status()["last"]["ok"] is False


def test_off_records_nothing(tmp_path):
    sent = Sent()
    b = box(tmp_path, sent)
    b.set_enabled(False)
    run(b, 10, time.time() - 10, events_at=None)
    assert b.save() is False and b.status()["seconds"] == 0
