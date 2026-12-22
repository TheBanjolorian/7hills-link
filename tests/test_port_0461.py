"""0.46.1: the telemetry port goes back to the game's own, 2942, so StarDeck finds the game."""

import pytest

from sevenhills_link import core as core_mod, detect, gamecfg

OURS = b"r_displayinfo = 3\r\n; f\xf6rsta\r\n\r\n-- 7Hills Link: game telemetry for 7Net\r\ngrpc.client.server.enabled = 1\r\ngrpc.client.server.port = 50051\r\nserver.game.telemetry.enabled = 1\r\n"


def test_switch_on_writes_the_games_own_port(tmp_path):
    cfg = tmp_path / "user.cfg"
    assert gamecfg.apply(cfg) is True
    assert gamecfg.port_of(cfg) == 2942 and gamecfg.on_old_port(cfg) is False


def test_our_old_line_is_moved_and_nothing_else(tmp_path):
    cfg = tmp_path / "user.cfg"
    cfg.write_bytes(OURS)
    assert gamecfg.on_old_port(cfg) is True
    assert gamecfg.move_port(cfg) is True
    assert cfg.read_bytes() == OURS.replace(b"50051", b"2942")      # line ends and odd letters kept
    assert gamecfg.move_port(cfg) is False


@pytest.mark.parametrize("data", [
    b"grpc.client.server.port = 50051\n",                                                     # the player's own
    b"-- 7Hills Link: game telemetry for 7Net\ngrpc.client.server.port = 50123\n",             # another port
    OURS + b"\r\ngrpc.client.server.port = 50051\r\n",                                         # theirs after ours: theirs counts
    b"-- 7Hills Link: game telemetry for 7Net\ngrpc.client.server.enabled = 1\n-- mine\ngrpc.client.server.port = 50051\n",
    b"-- 7Hills Link: game telemetry for 7Net\n-- grpc.client.server.port = 50051\n",
    b"",
])
def test_a_port_the_player_chose_stays(tmp_path, data):
    cfg = tmp_path / "user.cfg"
    cfg.write_bytes(data)
    assert gamecfg.on_old_port(cfg) is False and gamecfg.move_port(cfg) is False
    assert cfg.read_bytes() == data
    assert gamecfg.move_port(tmp_path / "none.cfg") is False


class Inst:
    channel = "PTU"

    def __init__(self, cfg):
        self.user_cfg = cfg


@pytest.fixture
def core(tmp_path, monkeypatch):
    cfg = tmp_path / "user.cfg"
    cfg.write_bytes(OURS)
    inst = Inst(cfg)
    c = core_mod.Core.__new__(core_mod.Core)
    import threading
    c.lock = threading.RLock()
    c.installs, c.channel, c.game_paths, c._port_admin, c.needs_restart = [inst], "PTU", {}, set(), False
    monkeypatch.setattr(detect, "find_installs", lambda roots: [inst])
    monkeypatch.setattr(detect, "apply_choices", lambda found, paths: found)
    monkeypatch.setattr(detect, "user_roots", lambda: [])
    monkeypatch.setattr(core_mod.Core, "_sync_passphrase", lambda self: None)
    return c


def test_scan_moves_it_only_while_the_game_is_closed(core, monkeypatch):
    cfg = core.installs[0].user_cfg
    monkeypatch.setattr(detect, "running_channel", lambda: "PTU")
    core.scan()
    assert cfg.read_bytes() == OURS
    monkeypatch.setattr(detect, "running_channel", lambda: None)
    core.scan()
    assert gamecfg.port_of(cfg) == 2942 and core.needs_restart is False and core.old_port_installs() == []


def test_a_protected_file_waits_for_the_button(core, monkeypatch):
    monkeypatch.setattr(detect, "running_channel", lambda: None)
    real = gamecfg.move_port

    def refuse(path):
        raise gamecfg.NeedsAdmin(str(path))
    asked = []

    def elevated(path, actions=None, only=None):
        asked.append(only)
        return real(path)
    monkeypatch.setattr(gamecfg, "move_port", refuse)
    monkeypatch.setattr(gamecfg, "apply_elevated", elevated)
    core.scan()
    assert core.old_port_installs() == ["PTU"] and asked == []      # no Windows question by itself
    assert core.move_port()["needs_admin"] == ["PTU"] and asked == ["default-port"]
    assert core.old_port_installs() == []


def test_write_cfg_default_port(tmp_path):
    from sevenhills_link.__main__ import main
    cfg = tmp_path / "user.cfg"
    cfg.write_bytes(OURS)
    assert main(["--write-cfg", str(cfg), "--default-port"]) == 0
    assert cfg.read_bytes() == OURS.replace(b"50051", b"2942")
