"""How long Link waits between two looks for an update (core.Updates.wait), and what the build publishes."""

from pathlib import Path

import pytest

from sevenhills_link import core, updater

BUILD = (Path(__file__).resolve().parents[1] / ".github/workflows/build.yml").read_text(encoding="utf-8")


@pytest.fixture
def updates(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "data_dir", lambda: tmp_path)
    return core.Updates(None)


def _fail(*_):
    raise updater.UpdateError("no answer")


def test_each_failure_in_a_row_waits_longer_up_to_a_day(updates, monkeypatch):
    monkeypatch.setattr(updater, "check", _fail)
    hours = []
    for _ in range(8):
        updates.check_now()
        hours.append(updates.wait() / 3600)
    assert hours == [1, 2, 4, 8, 16, 24, 24, 24]


def test_an_answer_goes_back_to_every_six_hours(updates, monkeypatch):
    monkeypatch.setattr(updater, "check", _fail)
    for _ in range(4):
        updates.check_now()
    monkeypatch.setattr(updater, "check", lambda: None)
    updates.check_now()
    assert updates.state == "up_to_date" and updates.wait() == 6 * 3600
    monkeypatch.setattr(updater, "check", _fail)
    updates.check_now()
    assert updates.wait() == 3600


def test_a_download_that_fails_counts_too(updates, monkeypatch):
    monkeypatch.setattr(updater, "check", lambda: {"version": "99.0.0"})
    monkeypatch.setattr(updater, "download", _fail)
    updates.check_now()
    updates.check_now()
    assert updates.state == "error" and updates.wait() == 2 * 3600


def test_tick_asks_only_when_the_wait_is_over(updates, monkeypatch):
    started = []

    class Thread:
        def __init__(self, target, **_):
            self.target = target

        def start(self):
            started.append(self.target)

    monkeypatch.setattr(updater, "can_install", lambda: True)
    monkeypatch.setattr(core.threading, "Thread", Thread)
    monkeypatch.setattr(core.Updates, "game_running", lambda self: True)
    updates.core = type("C", (), {"stream": None, "link": None})()
    now = [1_000_000.0]
    monkeypatch.setattr(core.time, "time", lambda: now[0])
    updates.state, updates.failures, updates.checked_at = "error", 3, now[0]
    now[0] += 4 * 3600 - 1
    updates.tick()
    assert not started
    now[0] += 1
    updates.tick()
    assert started == [updates.check_now]


def test_the_build_does_not_publish_the_widget():
    assert "icuewidget" not in BUILD


def test_only_a_pull_requests_older_build_is_stopped():
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in BUILD
    assert "|| github.run_id }}" in BUILD
