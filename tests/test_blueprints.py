"""Blueprints from Game.log and logbackups (no network, no game)."""

import json

import pytest

from sevenhills_link import blueprints

LINE = '<{ts}> [Notice] <SHUDEvent_OnNotification> Added notification "Received Blueprint: [BP] {name}: " [3] to queue. New queue size: 1 [Team_CoreGameplayFeatures][Missions][Comms]\n'
OTHER = '<{ts}> [Notice] <Join PU> address[0.0.0.0] port[0] shard[pub_euw1b_1_320] [Team_GameServices]\n'


def log_text(start, *names):
    out = OTHER.format(ts=start)
    for i, n in enumerate(names):
        out += LINE.format(ts=start[:17] + f"{10 + i:02d}.000Z", name=n)
    return out


class Sent:
    def __init__(self):
        self.calls = []
        self.fail = None

    def __call__(self, live, sessions):
        if self.fail:
            raise self.fail
        self.calls.append((live, json.loads(json.dumps(sessions))))
        return {"added": sum(len(s["items"]) for s in sessions)}


@pytest.fixture
def game(tmp_path):
    live = tmp_path / "LIVE"
    (live / "logbackups").mkdir(parents=True)
    return live


def watcher(game, tmp_path, sent, linked=True):
    return blueprints.Watcher(send=sent, folder=lambda: game, ready=lambda: linked, state_path=tmp_path / "blueprints.json")


def run(w, start=1000.0, rounds=6, step=3.0):
    now = start
    for _ in range(rounds):
        w.tick(now)
        now += step
    return now


def names(call):
    return [i["raw"] for s in call[1] for i in s["items"]]


def test_parse_line():
    item = blueprints.parse_line(LINE.format(ts="2026-11-28T21:40:03.511Z", name="Arclight Pistol"))
    assert item["at"] == "2026-11-28T21:40:03.511Z"
    assert item["raw"].startswith("Received Blueprint: [BP] Arclight Pistol: \" [3] to queue")
    assert blueprints.parse_line(OTHER.format(ts="2026-11-28T21:40:03.511Z")) is None
    long = blueprints.parse_line("Received Blueprint: " + "x" * 1000)
    assert long["at"] is None and len(long["raw"]) == blueprints.MAX_RAW


def test_scan_file(game):
    p = game / "logbackups" / "Game Build(1) 21 Nov 26 (18 23 04).log"
    p.write_text(log_text("2026-11-21T18:23:04.398Z", "A", "B"), encoding="utf-8")
    started, items = blueprints.scan_file(p)
    assert started == "2026-11-21T18:23:04.398Z" and len(items) == 2


def test_off_does_nothing(game, tmp_path):
    (game / "Game.log").write_text(log_text("2026-11-28T19:00:00.000Z", "A"), encoding="utf-8")
    sent = Sent()
    w = watcher(game, tmp_path, sent)
    run(w)
    assert sent.calls == [] and w.status()["state"] == "off"


def test_switched_on_reads_everything_as_a_log_read(game, tmp_path):
    (game / "logbackups" / "old1.log").write_text(log_text("2026-11-20T10:00:00.000Z", "Old One"), encoding="utf-8")
    (game / "logbackups" / "old2.log").write_text(log_text("2026-11-21T10:00:00.000Z"), encoding="utf-8")   # no blueprints
    (game / "logbackups" / "notes.txt").write_text("Received Blueprint: Nope", encoding="utf-8")
    (game / "Game.log").write_text(log_text("2026-11-28T19:00:00.000Z", "Now One", "Now Two"), encoding="utf-8")
    sent = Sent()
    w = watcher(game, tmp_path, sent)
    w.set_enabled(True, fresh=True)
    run(w)
    assert [c[0] for c in sent.calls] == [False, False]
    current, old = sent.calls
    assert current[1][0]["started"] == "2026-11-28T19:00:00.000Z" and len(names(current)) == 2
    assert old[1][0]["started"] == "2026-11-20T10:00:00.000Z" and "Old One" in names(old)[0]
    assert w.status()["state"] == "watching"
    read = json.loads((tmp_path / "blueprints.json").read_text())["read"]
    assert set(read) == {"old1.log", "old2.log"}


def test_new_lines_are_live_and_grouped(game, tmp_path):
    log = game / "Game.log"
    log.write_text(log_text("2026-11-28T19:00:00.000Z"), encoding="utf-8")
    sent = Sent()
    w = watcher(game, tmp_path, sent)
    w.set_enabled(True, fresh=True)
    now = run(w)
    assert sent.calls == []
    with open(log, "a", encoding="utf-8") as f:
        f.write(LINE.format(ts="2026-11-28T21:40:03.000Z", name="First"))
    w.tick(now)
    with open(log, "a", encoding="utf-8") as f:
        f.write(LINE.format(ts="2026-11-28T21:40:05.000Z", name="Second"))
    w.tick(now + 2)
    assert sent.calls == []                       # still inside the wait
    w.tick(now + blueprints.LIVE_WAIT + 0.1)
    assert len(sent.calls) == 1 and sent.calls[0][0] is True and len(names(sent.calls[0])) == 2
    assert sent.calls[0][1][0]["started"] == "2026-11-28T19:00:00.000Z"


def test_start_with_switch_on_reads_only_new_backups(game, tmp_path):
    (game / "logbackups" / "old1.log").write_text(log_text("2026-11-20T10:00:00.000Z", "Old One"), encoding="utf-8")
    (game / "Game.log").write_text(log_text("2026-11-28T19:00:00.000Z"), encoding="utf-8")
    sent = Sent()
    w = watcher(game, tmp_path, sent)
    w.set_enabled(True, fresh=True)
    run(w)
    assert len(sent.calls) == 1

    # Link is started again later: one more session has been played meanwhile.
    (game / "logbackups" / "old2.log").write_text(log_text("2026-11-22T10:00:00.000Z", "Missed"), encoding="utf-8")
    sent2 = Sent()
    w2 = watcher(game, tmp_path, sent2)
    w2.set_enabled(True)
    run(w2)
    assert len(sent2.calls) == 1 and sent2.calls[0][0] is False and "Missed" in names(sent2.calls[0])[0]

    # Read all old logs: both files again.
    w2.read_all()
    run(w2, start=5000.0)
    assert len(sent2.calls) == 2 and len(sent2.calls[1][1]) == 2


def test_new_game_start_is_followed(game, tmp_path):
    log = game / "Game.log"
    log.write_text(log_text("2026-11-28T19:00:00.000Z", "Earlier"), encoding="utf-8")
    sent = Sent()
    w = watcher(game, tmp_path, sent)
    w.set_enabled(True)
    now = run(w)
    assert len(sent.calls) == 1 and sent.calls[0][0] is False
    # The game starts again: the old log moves to logbackups, a new Game.log begins.
    log.rename(game / "logbackups" / "moved.log")
    log.write_text(log_text("2026-11-28T23:00:00.000Z", "Fresh"), encoding="utf-8")
    now = run(w, start=now, rounds=6)
    live = [c for c in sent.calls if c[0]]
    assert len(live) == 1 and live[0][1][0]["started"] == "2026-11-28T23:00:00.000Z" and "Fresh" in names(live[0])[0]
    # The moved file is read as a log read (7Net skips what it already has).
    assert any(not c[0] and "Earlier" in names(c)[0] for c in sent.calls[1:])


def test_failed_upload_is_kept_and_sent_later(game, tmp_path):
    (game / "logbackups" / "old1.log").write_text(log_text("2026-11-20T10:00:00.000Z", "Old One"), encoding="utf-8")
    sent = Sent()
    sent.fail = RuntimeError("offline")
    errors = []
    w = blueprints.Watcher(send=sent, folder=lambda: game, ready=lambda: True, state_path=tmp_path / "blueprints.json", on_error=errors.append)
    w.set_enabled(True, fresh=True)
    now = run(w, rounds=3)
    assert sent.calls == [] and w.status()["state"] == "error" and len(errors) == 1   # one try, then a pause
    assert not (tmp_path / "blueprints.json").exists() or "old1.log" not in (tmp_path / "blueprints.json").read_text()
    sent.fail = None
    run(w, start=now + blueprints.RETRY_AFTER)
    assert len(sent.calls) == 1 and w.status()["state"] == "watching"


def test_not_linked_and_no_live(game, tmp_path):
    sent = Sent()
    w = watcher(game, tmp_path, sent, linked=False)
    w.set_enabled(True, fresh=True)
    run(w)
    assert w.status()["state"] == "not_linked" and sent.calls == []
    w2 = blueprints.Watcher(send=sent, folder=lambda: None, ready=lambda: True, state_path=tmp_path / "b2.json")
    w2.set_enabled(True)
    run(w2)
    assert w2.status()["state"] == "no_live"


def test_switching_off_stops_and_forgets_what_waited(game, tmp_path):
    log = game / "Game.log"
    log.write_text(log_text("2026-11-28T19:00:00.000Z"), encoding="utf-8")
    sent = Sent()
    w = watcher(game, tmp_path, sent)
    w.set_enabled(True)
    now = run(w)
    with open(log, "a", encoding="utf-8") as f:
        f.write(LINE.format(ts="2026-11-28T21:40:03.000Z", name="First"))
    w.tick(now)
    w.set_enabled(False)
    run(w, start=now + 10)
    assert sent.calls == [] and w.status()["state"] == "off"
