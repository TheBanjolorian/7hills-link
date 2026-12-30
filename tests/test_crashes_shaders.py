"""Why the game crashed, and the shader cache (game/crashes.py, game/shaders.py)."""
import os

import pytest

from sevenhills_link import detect
from sevenhills_link.game import crashes, shaders

START = "<2026-12-30T18:00:00.000Z> Log started\n"
NEAR = "<2026-12-30T19:30:00.000Z> [Notice] <Something> ordinary\n"


def report(what, **yes):
    flags = {"fatal error": "No", "GPU crash": "No", "Timeout": "No", "out of system memory": "No", "out of video memory": "No"}
    flags.update({k.replace("_", " "): "Yes" for k in yes})
    return "Cloud Imperium Games public crash handler taking over...\n" + what + "\nRun from internal: No\n" + "".join(f"Is {k}: {v}\n" for k, v in flags.items())


@pytest.mark.parametrize("text, kind, code", [
    (report("Exception EXCEPTION_ACCESS_VIOLATION(0xC0000005) at 0x7ff6"), "access", "EXCEPTION_ACCESS_VIOLATION (0xC0000005)"),
    (report("Exception STATUS_CRYENGINE_WATCH_DOG(0x2BADFF60)"), "hang", "STATUS_CRYENGINE_WATCH_DOG (0x2BADFF60)"),
    (report("Exception STATUS_CRYENGINE_GPU_CRASH(0x2BADFF59)", GPU_crash=1), "gpu", "STATUS_CRYENGINE_GPU_CRASH (0x2BADFF59)"),
    (report("Exception STATUS_CRYENGINE_OUT_OF_SYSMEM", out_of_system_memory=1), "memory", "STATUS_CRYENGINE_OUT_OF_SYSMEM"),
    (report("Exception STATUS_CRYENGINE_GPU_CRASH", GPU_crash=1, out_of_video_memory=1), "video_memory", "STATUS_CRYENGINE_GPU_CRASH"),
    (report("Exception STATUS_CRYENGINE_FATAL_ERROR", fatal_error=1), "fatal", "STATUS_CRYENGINE_FATAL_ERROR"),
    (report("something new"), "unknown", None),
])
def test_the_kind_of_crash(tmp_path, text, kind, code):
    p = tmp_path / "Game.log"
    p.write_text(START + NEAR + text)
    c = crashes.read_crash(p)
    assert (c["kind"], c["code"], c["played"]) == (kind, code, 5400)


def test_read_errors_on_the_drive_are_named_first(tmp_path):
    p = tmp_path / "Game.log"
    p.write_text(START + NEAR + "<2026-12-30T19:30:01.000Z> IO Read Failed for Data/x.dds.7 with Error 3 (File Error: 14 Data error (cyclic redundancy check)..)\n"
                 + report("Exception EXCEPTION_ACCESS_VIOLATION(0xC0000005)"))
    assert crashes.read_crash(p)["kind"] == "disk"


def test_no_report_is_no_crash(tmp_path):
    p = tmp_path / "Game.log"
    p.write_text(START + NEAR)
    assert crashes.read_crash(p) is None


def test_newest_first_and_counted(tmp_path):
    live = tmp_path / "LIVE"
    (live / "logbackups").mkdir(parents=True)
    now = 1798700000.0
    for i, t in enumerate(("WATCH_DOG", "WATCH_DOG", None)):
        p = live / "logbackups" / f"{i}.log"
        p.write_text(START + NEAR.replace("30T19", f"{28 + i}T19") + (report(f"STATUS_CRYENGINE_{t}") if t else ""))
        os.utime(p, (now - 100 * i, now - 100 * i))
    old = live / "logbackups" / "old.log"
    old.write_text(START + report("x"))
    os.utime(old, (now - 40 * 86400,) * 2)
    (live / "Game.log").write_text(START + report("x"))
    os.utime(live / "Game.log", (now, now))
    got = crashes.look({"LIVE": live}, running={"LIVE"}, now=now)     # the log of the game that is on is not read
    assert got["sessions"] == 3
    assert [c["kind"] for c in got["crashes"]] == ["hang", "hang"]
    assert got["crashes"][0]["times"] == 2 and got["crashes"][0]["at"] > got["crashes"][1]["at"]
    assert got["crashes"][0]["do"]


@pytest.fixture
def cache(tmp_path, monkeypatch):
    channel = tmp_path / "drive_c" / "Games" / "StarCitizen" / "LIVE"
    channel.mkdir(parents=True)
    root = tmp_path / "drive_c" / "users" / "me" / "AppData" / "Local" / "Star Citizen"
    for build in ("starcitizen_(sc-alpha-5.0.0)_a_0", "starcitizen_(sc-alpha-4.10.0)_b_0"):
        (root / build / "shaders" / "cache" / "d3d11").mkdir(parents=True)
        (root / build / "shaders" / "cache" / "d3d11" / "a.bin").write_bytes(b"x" * 1000)
        (root / build / "GraphicsSettings").mkdir()
        (root / build / "GraphicsSettings" / "GraphicsSettings.json").write_text("{}")
    (root / "Crashes").mkdir()
    (root / "Crashes" / "payload.zip").write_bytes(b"z")
    monkeypatch.setenv("LOCALAPPDATA", str(root.parent))
    monkeypatch.setattr(detect, "running_game_folders", lambda: [])
    return channel, root


def test_only_the_shaders_go(cache):
    channel, root = cache
    assert shaders.look([channel]) == {"builds": 2, "bytes": 2000, "files": 2}
    assert shaders.clear([channel]) == {"bytes": 2000, "files": 2, "left": 0}
    assert shaders.look([channel]) == {"builds": 0, "bytes": 0, "files": 0}
    left = sorted(p.name for p in root.rglob("*") if p.is_file())
    assert left == ["GraphicsSettings.json", "GraphicsSettings.json", "payload.zip"]


def test_never_while_the_game_runs(cache, monkeypatch):
    channel, _ = cache
    monkeypatch.setattr(detect, "running_game_folders", lambda: [channel])
    with pytest.raises(shaders.Running):
        shaders.clear([channel])
    assert shaders.look([channel])["files"] == 2


@pytest.mark.skipif(os.name == "nt", reason="making a link needs rights on Windows")
def test_a_link_to_somewhere_else_is_left_alone(cache, tmp_path):
    channel, root = cache
    other = tmp_path / "mine"
    other.mkdir()
    (other / "keep.txt").write_text("k")
    (root / "linked").mkdir()
    (root / "linked" / "shaders").symlink_to(other, target_is_directory=True)
    inside = root / "starcitizen_(sc-alpha-5.0.0)_a_0" / "shaders" / "link"
    inside.symlink_to(other, target_is_directory=True)
    shaders.clear([channel])
    assert (other / "keep.txt").exists()


def test_the_button_answers_the_page(cache, monkeypatch):
    from types import SimpleNamespace

    from sevenhills_link.app import JsApi
    channel, _ = cache
    api = JsApi(SimpleNamespace(installs=[detect.Install("LIVE", channel)]), False)
    assert api.shader_look()["files"] == 2
    monkeypatch.setattr(detect, "running_game_folders", lambda: [channel])
    assert "Close Star Citizen" in api.shader_clear()["error"]
    monkeypatch.setattr(detect, "running_game_folders", lambda: [])
    done = api.shader_clear()
    assert (done["files"], done["left"], done["look"]["files"]) == (2, 0, 0)


def test_a_code_link_does_not_know_is_for_google(tmp_path):
    live = tmp_path / "LIVE"
    live.mkdir()
    p = live / "Game.log"
    p.write_text(START + NEAR + report("Exception STATUS_SOMETHING_NEW(0x2BADFFFF)"))
    os.utime(p, (1798700000.0,) * 2)
    c = crashes.look({"LIVE": live}, now=1798700000.0)["crashes"][0]
    assert c["kind"] == "unknown" and c["code"] == "STATUS_SOMETHING_NEW (0x2BADFFFF)"
    assert "Google" in c["do"][0] and "http" not in " ".join(c["do"])
    p.write_text(START + NEAR + report("nothing with a code"))
    os.utime(p, (1798700000.0,) * 2)
    c = crashes.look({"LIVE": live}, now=1798700000.0)["crashes"][0]
    assert c["code"] is None and "Google" not in " ".join(c["do"])     # nothing to search for


def test_the_front_page_tells_once_and_only_of_a_new_crash(tmp_path):
    seen, list_ = tmp_path / "crash_seen.json", [{"at": 1000.0}, {"at": 500.0}]
    assert crashes.news(list_, crashes.load_seen(seen), now=2000.0) == {"at": 1000.0}
    crashes.save_seen(seen, 1000.0)
    assert crashes.news(list_, crashes.load_seen(seen), now=2000.0) is None
    assert crashes.news([{"at": 1500.0}] + list_, crashes.load_seen(seen), now=2000.0) == {"at": 1500.0}
    assert crashes.news(list_, 0, now=1000.0 + 90000) is None
    assert crashes.news([], 0) is None


def test_the_page_opens_only_logs_from_the_list(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from sevenhills_link import app
    live = tmp_path / "LIVE"
    live.mkdir()
    (live / "Game.log").write_text(START + NEAR + report("STATUS_CRYENGINE_FATAL_ERROR"))
    monkeypatch.setattr(app, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(detect, "running_game_folders", lambda: [])
    opened = []
    monkeypatch.setattr(app.subprocess, "Popen", lambda a: opened.append(a))
    api = app.JsApi(SimpleNamespace(installs=[detect.Install("LIVE", live)]), False)
    assert api.crashes_look()["crashes"][0]["kind"] == "fatal"
    assert api.crash_log(0) == {"ok": True} and opened == [["notepad.exe", str(live / "Game.log")]]
    assert "error" in api.crash_log(5) and "error" in api.crash_log("C:/x.exe") and len(opened) == 1
    api.crash_seen()
    assert api.crashes_look()["news"] is None
