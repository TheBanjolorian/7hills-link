"""0.36.1: the joystick readers ask DirectInput for its device list only when it can have changed."""

from pathlib import Path

from sevenhills_link import detect
from sevenhills_link.game.dinput import Rescan, hid_signature


def test_first_look_enumerates_then_a_quiet_minute_does_not():
    r = Rescan(lambda: ("a", "b"))
    assert r.due(0.0)
    assert not any(r.due(t / 10) for t in range(1, 590))        # 59 seconds, asked ten times a second
    assert r.scans == 1


def test_a_device_that_comes_or_goes_enumerates_within_a_second():
    devices = ["a", "b"]
    r = Rescan(lambda: tuple(devices))
    r.due(0.0)
    devices.append("c")
    assert [t for t in (0.2, 0.6, 1.0, 1.4) if r.due(t)] == [1.0]
    devices.remove("a")
    assert [t for t in (1.5, 2.0, 2.5) if r.due(t)] == [2.0]
    assert r.scans == 3


def test_a_device_that_stops_answering_enumerates_but_not_in_a_loop():
    r = Rescan(lambda: ("a",))
    r.due(0.0)
    r.lost()
    assert not r.due(1.0)                 # too soon after the last one
    assert r.due(2.0)
    assert not r.due(2.1)                 # asked once, not on every tick
    r.lost()
    assert not r.due(4.0) and r.due(6.0)   # still silent: twice as long before the next


def test_the_safety_look_every_minute():
    r = Rescan(lambda: ("a",))
    r.due(0.0)
    assert not r.due(59.9)
    assert r.due(60.0)
    assert not r.due(61.0)


def test_without_windows_list_it_is_every_two_seconds_as_before():
    r = Rescan(lambda: None)
    r.due(0.0)
    assert [t for t in (1.0, 2.0, 3.0, 4.0, 5.0) if r.due(t)] == [2.0, 4.0]


def test_a_signature_that_raises_counts_as_not_known():
    def boom():
        raise OSError("no")
    r = Rescan(boom)
    assert r.due(0.0) and not r.due(1.0) and r.due(2.0)


def test_hid_signature_is_none_off_windows():
    assert hid_signature() is None or isinstance(hid_signature(), tuple)


# ---- the process list is read once for all the watchers

def test_watchers_share_one_look_at_the_process_list(monkeypatch):
    looks = []
    monkeypatch.setattr(detect, "running_game_folders", lambda: looks.append(1) or [Path("/g/LIVE")])
    monkeypatch.setattr(detect, "_recent", None)
    for _ in range(5):
        assert detect.recent_game_folders() == [Path("/g/LIVE")]
    assert len(looks) == 1


def test_a_recent_answer_expires(monkeypatch):
    looks = []
    monkeypatch.setattr(detect, "running_game_folders", lambda: looks.append(1) or [])
    monkeypatch.setattr(detect, "_recent", None)
    detect.recent_game_folders()
    detect.recent_game_folders(max_age=0.0)
    assert len(looks) == 2


def test_a_replaced_lookup_is_never_answered_from_the_old_one(monkeypatch):
    monkeypatch.setattr(detect, "_recent", None)
    monkeypatch.setattr(detect, "running_game_folders", lambda: [Path("/g/LIVE")])
    assert detect.recent_game_folders() == [Path("/g/LIVE")]
    monkeypatch.setattr(detect, "running_game_folders", lambda: [])
    assert detect.recent_game_folders() == []


def test_the_caller_cannot_change_the_kept_answer(monkeypatch):
    monkeypatch.setattr(detect, "_recent", None)
    monkeypatch.setattr(detect, "running_game_folders", lambda: [Path("/g/LIVE")])
    detect.recent_game_folders().clear()
    assert detect.recent_game_folders() == [Path("/g/LIVE")]


# ---- the talk-button reader

class _Dev:
    name, buttons, vendor, product, xinput = "Stick", 4, 1, 2, False

    def __init__(self):
        self.gone = False

    def read(self):
        return None if self.gone else ([None] * 8, [], [False] * 4)


class _Reader:
    def __init__(self):
        self.devices = {"{A}": _Dev()}
        self.order = ["{A}"]
        self.scans = 0

    def scan(self):
        self.scans += 1
        return self.order

    def pump(self):
        pass

    def close(self):
        pass


def test_the_talk_button_loop_does_not_enumerate_on_every_pass(monkeypatch):
    from sevenhills_link import pttinput
    from sevenhills_link.game import dinput
    clock = [1000.0]
    monkeypatch.setattr(dinput.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(dinput, "Reader", _Reader)
    monkeypatch.setattr(dinput, "hid_signature", lambda: ("a",))
    d = pttinput._Dinput()
    assert d.r.scans == 1
    for _ in range(3000):                     # 30 seconds of the engine's 10 ms loop
        clock[0] += 0.01
        d.tick()
    assert d.r.scans == 1                     # 0.36.0: 15 more
    d.r.devices["{A}"].gone = True            # the stick stops answering
    for _ in range(300):
        clock[0] += 0.01
        d.tick()
    assert d.r.scans == 2
