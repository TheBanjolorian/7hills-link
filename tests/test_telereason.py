"""Why the game sends no telemetry (telereason.py, 0.42.0)."""

from pathlib import Path

from sevenhills_link import api, telereason
from sevenhills_link.telereason import ANSWER_GRACE_S, Facts, reason

NOW = 1_800_000_000.0


def f(**kw) -> Facts:
    base = dict(connected=False, game_running=True, cfg_ok=True, env_ok=True, passphrase=None, proto_error=False,
                game_started=NOW - 600, cfg_written=NOW - 86_400, game_env="true")
    base.update(kw)
    return Facts(**base)


def test_nothing_to_say_while_frames_arrive_or_the_game_is_closed():
    assert reason(f(connected=True), NOW) is None
    assert reason(f(game_running=False), NOW) is None


def test_switched_off():
    assert reason(f(cfg_ok=False), NOW) == "off"
    assert reason(f(env_ok=False), NOW) == "env"


def test_the_passphrase_comes_before_the_restart_guesses():
    assert reason(f(passphrase="needed", game_env="missing"), NOW) == "passphrase"
    assert reason(f(passphrase="rejected"), NOW) == "passphrase"


def test_user_cfg_changed_after_the_game_started():
    assert reason(f(cfg_written=NOW - 60), NOW) == "restart"
    assert reason(f(cfg_written=NOW - 600.5), NOW) != "restart"   # written in the same second: not later


def test_the_game_started_without_the_setting():
    # The RSI Launcher was running before Link set GRPC_CLIENT_SERVER_ENABLED: the game it starts lacks it.
    assert reason(f(game_env="missing"), NOW) == "launcher"
    assert reason(f(game_env="false"), NOW) == "launcher"


def test_unreadable_game_environment_waits_for_the_grace_time():
    assert reason(f(game_env=None, game_started=NOW - 20, stream_error="UNAVAILABLE"), NOW) == "starting"
    assert reason(f(game_env=None, game_started=NOW - ANSWER_GRACE_S - 1, stream_error="UNAVAILABLE"), NOW) == "launcher"


def test_a_server_that_answers_without_frames_is_a_game_still_loading():
    # The stream starts once the player is loaded in; a slow first load is not the launcher's fault.
    assert reason(f(game_env=None, game_started=NOW - 600, stream_error=None), NOW) == "starting"
    assert reason(f(game_env="true", game_started=NOW - 600, stream_error=None), NOW) == "starting"


def test_definitions_not_read():
    assert reason(f(proto_error=True), NOW) == "proto"


def test_watch_reads_the_process_list_at_most_every_few_seconds(monkeypatch):
    calls = []
    monkeypatch.setattr(telereason, "process_facts", lambda folder: calls.append(folder) or (NOW - 100, "true"))
    w = telereason.Watch()
    p = Path("C:/Games/StarCitizen/LIVE")
    assert w.process(p, NOW) == (NOW - 100, "true")
    w.process(p, NOW + 1)
    assert len(calls) == 1
    w.process(p, NOW + telereason.FACTS_EVERY_S + 1)
    assert len(calls) == 2


def test_the_reason_goes_with_frameless_uploads_only(monkeypatch):
    sent = []
    monkeypatch.setattr(api, "_call", lambda method, path, body, **kw: sent.append(body) or {})
    api.ingest("t", None, [], why="launcher")
    api.ingest("t", {"actor": {}}, [], why="launcher")
    api.ingest("t", None, [])
    assert sent[0]["tele"] == {"why": "launcher"}
    assert "tele" not in sent[1] and "tele" not in sent[2]
