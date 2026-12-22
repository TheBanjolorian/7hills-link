"""serverline.py: the debug text's two lines about the game server, and what becomes of them.

The lines are drawn here with the game's own shapes (tools/make_debug_screenshot.py), at the
places the game puts them, in front of dark, white, sky-blue and restless pictures. How the
reading does on real screens was measured outside this repository (serverline.py says so):
those pictures show session and account names.
"""

import importlib.util
import json
import random
from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from sevenhills_link import location, screen, serverline  # noqa: E402
from sevenhills_link.core import aged  # noqa: E402
from sevenhills_link.location import Places, Tracker  # noqa: E402
from sevenhills_link.screen import ScreenReader  # noqa: E402
from sevenhills_link.serverglyphs import SHAPES  # noqa: E402

PLACES = Places.load()
W, H = screen.BOX
FPS_LINE = "Server FPS 8.7 [8.0..9.5] - 114.9ms [104.8..125.7], Hitches: 0"
PTU_LINE = "Server: ptu-use1b-sc-alpha-000-00000000-00000000-game-74, restarts 0, pop. [shard 516, srv 36]"
ORANGE, KHAKI, WHITE, GREEN = (255, 164, 0), (240, 230, 140), (255, 255, 255), (50, 205, 50)
BLOCK = """Zone: ObjectContainer-000 Pos: 1.00m -2.00m -3.00m
Zone: OOC_Stanton_2c_Yela Pos: -500.0000km 300.0000km -2000.00m
Current player location : GrimHEX (LZ : GrimHEX)"""


@pytest.fixture(scope="module")
def drawn():
    spec = importlib.util.spec_from_file_location("make_debug_screenshot", Path(__file__).parent.parent / "tools" / "make_debug_screenshot.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def restless(seed: int) -> Image.Image:
    """Something like the game behind the text: patches and edges in every shade."""
    rnd = random.Random(seed)
    small = Image.new("RGB", (95, 53))
    small.putdata([tuple(rnd.randrange(20, 235) for _ in range(3)) if rnd.random() < 0.3 else (70, 80, 95) for _ in range(95 * 53)])
    return small.resize((W, H), Image.Resampling.BICUBIC)


BEHIND = {"black": lambda: Image.new("RGB", (W, H), (4, 4, 5)), "white": lambda: Image.new("RGB", (W, H), (244, 245, 246)),
          "grey": lambda: Image.new("RGB", (W, H), (122, 120, 118)), "sky": lambda: Image.new("RGB", (W, H), (150, 190, 238)),
          "sand": lambda: Image.new("RGB", (W, H), (205, 170, 120)), "restless": lambda: restless(3)}


@pytest.fixture
def corner(drawn):
    def make(server: str | None = PTU_LINE, fps: str | None = FPS_LINE, colour=ORANGE, behind: str = "black", base: int = 170, edge: int = 6) -> tuple[bytes, int, int]:
        img = BEHIND[behind]()
        if fps:
            drawn.small_line(img, fps, base - 13, colour, right=W - edge)
        if server:
            drawn.small_line(img, server, base, right=W - edge)
        return img.tobytes("raw", "BGRX"), W, H
    return make


# ---------------------------------------------------------------- the reading

def test_the_shapes_are_all_there():
    assert all(len(v) == serverline.ROWS * serverline.COLS and int(v, 16) >= 0 for v in SHAPES.values())
    # Counted from the line's end these can stand in any of the five ways ...
    assert all((ch, phase) in SHAPES for ch in set("0123456789.-[]" + "srvshardrestartsgame" + "ms") for phase in range(5))
    # ... and these always stand the same way, counted from its start (three fifths further each).
    for text, first in (("Server FPS", 0), ("NO AUTHORITY", 8)):
        assert all(ch == " " or (ch, 3 * (first + i) % 5) in SHAPES for i, ch in enumerate(text))


@pytest.mark.parametrize("behind", list(BEHIND))
def test_whatever_is_behind_the_text(corner, behind):
    assert serverline.read(*corner(behind=behind)) == {"n": 74, "shard": 516, "srv": 36, "fps": 8.7}


@pytest.mark.parametrize("line,expected", [
    ("Server: pub-euw1b-sc-alpha-000-00000000-game-2796, restarts 0, pop. [shard 442, srv 60]", (2796, 442, 60)),
    ("Server: pub-euw1b-sc-alpha-000-00000000-game-796, restarts 0, pop. [shard 442, srv 60]", (796, 442, 60)),
    ("Server: pub-euw1b-sc-alpha-000-00000000-game-128, restarts 12, pop. [shard 1042, srv 137]", (128, 1042, 137)),
    ("Server: pub-apse2a-sc-alpha-000-00000000-game-31, restarts 3, pop. [shard 107, srv 7]", (31, 107, 7)),
    ("Server: pub-apse2a-sc-alpha-000-00000000-game-16, restarts 3, pop. [shard 7, srv 7]", (16, 7, 7)),
    ("Server: pub-apse2a-sc-alpha-000-00000000-00000000-game-10485, restarts 0, pop. [shard 88, srv 1]", (10485, 88, 1)),
])
def test_numbers_of_every_length_and_every_way_a_line_can_stand(corner, line, expected):
    got = serverline.read(*corner(line))
    assert (got["n"], got["shard"], got["srv"]) == expected and got["fps"] == 8.7


def test_the_lines_above_cover_every_way_a_line_can_stand():
    lines = [m for m in test_numbers_of_every_length_and_every_way_a_line_can_stand.pytestmark if m.name == "parametrize"][0].args[1]
    assert {2 * len(line) % 5 for line, _ in lines} == {0, 1, 2, 3, 4}


@pytest.mark.parametrize("base", [92, 144, 170, 183, 235])
def test_it_is_found_however_many_zone_lines_there_are(corner, base):
    assert serverline.read(*corner(base=base))["n"] == 74


@pytest.mark.parametrize("edge", [0, 1, 6, 8])
def test_a_window_that_shows_less_of_the_picture(corner, edge):
    """screen.numbers_in finds how far from the edge the text ends; the server line follows it."""
    px = corner(edge=edge)
    assert serverline.read(*px, edge)["shard"] == 516
    assert serverline.read(*px, 3) is None


def test_between_two_servers_there_is_no_number(corner):
    line = "Server: NO AUTHORITY, restarts 1, pop. [shard 495, srv 137]"
    assert serverline.read(*corner(line)) == {"n": None, "shard": 495, "srv": 137, "fps": 8.7}


def test_the_main_menu_is_no_server(corner):
    assert serverline.read(*corner("Server: Local, restarts 1, pop. [shard 0, srv 0]", "Server FPS 0.0 [0.0..0.0] - 0.0ms [0.0..0.0], Hitches: 0")) is None


def test_more_players_on_the_server_than_on_its_shard_is_a_misreading(corner):
    assert serverline.read(*corner("Server: pub-euw1b-sc-alpha-000-00000000-game-9, restarts 0, pop. [shard 42, srv 60]")) is None


@pytest.mark.parametrize("colour", [ORANGE, KHAKI, WHITE, GREEN])
@pytest.mark.parametrize("behind", ["black", "grey", "sky", "white"])
def test_the_fps_line_in_any_colour(corner, colour, behind):
    line = "Server FPS 28.1 [25.0..29.8] - 35.6ms [33.6..40.0], Hitches: 0"
    assert serverline.read(*corner(fps=line, colour=colour, behind=behind))["fps"] == 28.1


@pytest.mark.parametrize("line", [
    "Server FPS 8.7 [8.0..9.5] - 174.9ms [104.8..125.7], Hitches: 0",      # 174.9 ms is 5.7 a second
    "Server FPS 8.7 [9.0..9.5] - 114.9ms [104.8..125.7], Hitches: 0",      # lower than the lowest
    "Server FPS 8.7 [8.0..8.5] - 114.9ms [104.8..125.7], Hitches: 0",      # higher than the highest
    None,
])
def test_an_fps_line_that_does_not_add_up_is_left_out(corner, line):
    assert serverline.read(*corner(fps=line)) == {"n": 74, "shard": 516, "srv": 36, "fps": None}


def test_something_over_a_number_gives_nothing_rather_than_a_guess(corner):
    px, w, h = corner()
    img = Image.frombuffer("RGB", (w, h), px, "raw", "BGRX", 0, 1).copy()
    img.paste((230, 230, 230), (W - 6 - 76, 160, W - 6 - 66, 172))               # a bright plate over the middle of "516"
    assert serverline.read(img.tobytes("raw", "BGRX"), w, h) is None


def test_pictures_without_the_lines(corner):
    assert serverline.read(*corner(server=None)) is None                         # the FPS line alone
    for behind in BEHIND:
        assert serverline.read(*corner(server=None, fps=None, behind=behind)) is None
    assert serverline.read(b"", 0, 0) is None and serverline.read(bytes(100), W, H) is None
    data = Path(__file__).parent / "data"
    for name in ("sky", "clouds", "nebula", "white_mesh"):                       # real screens, the server lines blacked out
        img = Image.open(data / f"debug_numbers_{name}.png").convert("RGB")
        assert serverline.read(img.tobytes("raw", "BGRX"), *img.size) is None


def test_the_drawn_screenshot_the_build_reads_has_them(drawn):
    """build.yml asks the finished exe for these lines on this same picture."""
    for backdrop in drawn.BACKDROPS:
        img = drawn.draw(2560, 1440, "yela", backdrop)
        img = img.crop(screen._box(0, 0, *img.size, "box"))
        assert serverline.read(img.tobytes("raw", "BGRX"), *img.size) == {"n": 1234, "shard": 100, "srv": 5, "fps": 27.4}, backdrop


# ---------------------------------------------------------------- what counts, and what is sent

GOT = {"n": 74, "shard": 516, "srv": 36, "fps": 8.7}


@pytest.fixture
def clock(monkeypatch):
    now = [1_800_000_000.0]
    monkeypatch.setattr(screen.time, "time", lambda: now[0])
    monkeypatch.setattr(location.time, "time", lambda: now[0])
    return now


def look(reader, clock, server, after: float = 2.0, text: str = BLOCK):
    clock[0] += after
    reader.look(text, server=server)


def sent(reader, clock):
    return (aged(reader.tracker.snapshot(), clock[0]) or {}).get("server")


def test_two_looks_must_agree(clock):
    r = ScreenReader(Tracker(PLACES), PLACES)
    look(r, clock, GOT)
    assert sent(r, clock) is None
    look(r, clock, {**GOT, "shard": 518, "srv": 35, "fps": 8.9})
    assert sent(r, clock) == {"n": 74, "shard": 518, "srv": 35, "fps": 8.9, "seen_s": 0}


@pytest.mark.parametrize("other", [{"n": 71}, {"n": None}, {"shard": 816}, {"srv": 86}])
def test_two_looks_that_differ_say_nothing(clock, other):
    r = ScreenReader(Tracker(PLACES), PLACES)
    look(r, clock, GOT)
    look(r, clock, {**GOT, **other})
    assert sent(r, clock) is None


def test_a_look_that_missed_the_line_does_not_start_it_over(clock):
    r = ScreenReader(Tracker(PLACES), PLACES)
    look(r, clock, GOT)
    look(r, clock, None)
    look(r, clock, GOT)
    assert sent(r, clock)["n"] == 74
    r = ScreenReader(Tracker(PLACES), PLACES)
    look(r, clock, GOT)
    look(r, clock, GOT, after=screen.SERVER_PAIR_S + 1)       # too long ago to vouch for this one
    assert sent(r, clock) is None


def test_the_same_server_is_sent_every_half_minute_and_a_new_one_at_once(clock):
    """The place is uploaded whenever it changes, and these numbers change at every look."""
    r = ScreenReader(Tracker(PLACES), PLACES)
    look(r, clock, GOT)
    look(r, clock, GOT)
    seen = set()
    for i in range(10):
        look(r, clock, {**GOT, "shard": 516 + i, "fps": 8.0 + i / 10})
        seen.add(json.dumps(r.tracker.snapshot()["server"], sort_keys=True))
    assert len(seen) == 1
    for i in range(6):
        look(r, clock, {**GOT, "shard": 530 + i})
    assert sent(r, clock)["shard"] > 525                       # half a minute later: the new numbers
    look(r, clock, {**GOT, "n": 91, "srv": 55})
    assert sent(r, clock)["n"] == 74
    look(r, clock, {**GOT, "n": 91, "srv": 55})
    assert sent(r, clock)["n"] == 91 and sent(r, clock)["srv"] == 55


def test_a_reading_without_fps_waits_longer_to_replace_one_that_has_it(clock):
    t = Tracker(PLACES)
    t.seen_server(GOT, clock[0])
    t.seen_server({**GOT, "fps": None}, clock[0] + location.SERVER_EVERY_S + 1)
    assert t.server["fps"] == 8.7
    t.seen_server({**GOT, "fps": None}, clock[0] + 2 * location.SERVER_EVERY_S + 1)
    assert t.server["fps"] is None
    t.seen_server(GOT, clock[0] + 3 * location.SERVER_EVERY_S + 2)
    assert t.server["fps"] == 8.7


def test_its_age_goes_with_it_and_after_ten_minutes_it_is_gone(clock):
    r = ScreenReader(Tracker(PLACES), PLACES)
    look(r, clock, GOT)
    look(r, clock, GOT)
    assert sent(r, clock)["seen_s"] == 0
    look(r, clock, None, after=100, text="")                   # the debug text was switched off
    assert sent(r, clock) == {**GOT, "seen_s": 100}
    clock[0] += location.SERVER_KEEP_S - 100
    assert sent(r, clock)["seen_s"] == location.SERVER_KEEP_S
    clock[0] += 1
    assert sent(r, clock) is None


def test_another_shard_or_reading_switched_off_forgets_it(clock):
    r = ScreenReader(Tracker(PLACES), PLACES)
    look(r, clock, GOT)
    look(r, clock, GOT)
    r.tracker.feed("<2026-12-22T20:00:00.000Z> [Notice] <Join PU> address[0.0.0.0] port[0] shard[pub_euw1b_13165946_020] locationId[1]")
    assert r.tracker.server is None and r.tracker.shard == "pub_euw1b_13165946_020"
    look(r, clock, GOT)
    look(r, clock, GOT)
    assert r.tracker.server
    r.set_enabled(False)
    assert r.tracker.server is None


def test_the_window_can_show_the_last_look(clock):
    r = ScreenReader(Tracker(PLACES), PLACES)
    look(r, clock, GOT)
    assert r.report()["last"]["server"] == GOT
    look(r, clock, GOT, text="nothing of the block")
    assert r.report()["last"]["server"] is None


def test_a_capture_that_cannot_be_read_never_stops_the_look(monkeypatch):
    def broken(*_):
        raise ValueError("no")
    monkeypatch.setattr(serverline, "read", broken)
    assert screen.server_in(bytes(4 * W * H), W, H) is None
