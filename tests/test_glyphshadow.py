"""glyphshadow.py: the numbers of the debug text in front of something bright, and which planet they are on.

The one real picture of it is debug_numbers_white_mesh.png (test_glyphs.py). The others here are
drawn: the shapes of the characters, white with their black one pixel down and to the right, as the
game draws them, over pictures of every brightness.
"""

import asyncio

import pytest

pytest.importorskip("PIL")
np = pytest.importorskip("numpy")

from sevenhills_link import glyphs, glyphshadow, position, screen  # noqa: E402
from sevenhills_link.location import Places, Tracker  # noqa: E402
from sevenhills_link.screen import ScreenReader, body_of_numbers, numbers_in, with_names  # noqa: E402

PLACES = Places.load()
W, H = 760, 420
# On the ground of Nyx I, 1 000 300 m from its middle.
PLANET = "-341.6640km -322.2940km 883.1729km"
SYSTEM = "6468759.1934km -3793773.6058km 883.1729km"
CAM = "-341664.000000 -322294.000000 883172.900000"
RADIUS = "Radius: 1000000.000000 ElevationUnderCam: 298.000000 Altitude 2.000000"


@pytest.fixture(autouse=True)
def _edge_as_new():
    screen._EDGE.update(px=screen.EDGES[0], searched=0.0)


def behind(mean: float, rough: float = 0.0, seed: int = 1):
    img = np.full((H, W), float(mean))
    if rough:
        img += np.repeat(np.repeat(np.random.default_rng(seed).normal(0, rough, (H // 4, W // 4)), 4, axis=0), 4, axis=1)
    return np.clip(img, 0, 255)


def drawn(img, planet=PLANET, system=SYSTEM, cam=CAM, radius=RADIUS):
    chars, both = glyphshadow._shapes(np)
    lines = [(40, "Zone: nyx1 Pos: " + planet), (53, "Zone: SolarSystem_881311687118 Pos: " + system), (66, "Zone: Root Pos: " + system),
             (300, "CamPos Planet Zone: " + cam), (313, radius)]
    for base, text in lines:
        for j, ch in enumerate(text):
            at = 2 * (W - glyphs.EDGE) - 15 * len(text) + 15 * j
            x = at // 2 + 1
            if ch == " " or x < 0:
                continue
            k = chars.index(ch if ch in chars else "0")           # a letter: any shape will do, they are only counted
            ink, black = (part[k].reshape(12, 8) for part in both[at & 1])
            cell = img[base - 9:base + 3, x:x + 8]
            cell[:] = cell * np.clip(1 - ink - black, 0, 1) + 255 * ink
    g = img.round().astype(np.uint8)
    return np.dstack([g, g, g, np.zeros_like(g)]).tobytes(), W, H


@pytest.mark.parametrize("mean,rough", [(20, 0), (120, 8), (200, 0), (200, 8), (225, 8), (245, 8), (252, 0)])
def test_read_in_front_of_any_brightness(mean, rough):
    found = numbers_in(*drawn(behind(mean, rough)))
    assert found and found["system"] == SYSTEM and found["planet"] == PLANET
    assert found["radius"] == ["1000000.000000", "298.000000", "2.000000"]


def test_the_white_alone_read_nothing_on_snow():
    pixels, w, h = drawn(behind(245, 8))
    assert glyphs._numbers(glyphs.darkest(pixels, w, h), w, h) is None


def test_two_lines_that_differ_give_nothing_on_snow_either():
    """The checks are the same: the Root line must say what the SolarSystem line says."""
    img = behind(245)
    pixels, w, h = drawn(img)
    a = np.frombuffer(pixels, np.uint8).reshape(h, w, 4).copy()
    a[57:69, 700:708] = 245                                        # a digit of the Root line wiped out
    a[57:69, 640:648] = 245
    a[57:69, 600:608] = 245
    found = numbers_in(a.tobytes(), w, h)
    assert found["system"] is None
    # The place on the planet stands: the camera's line and the "Radius:" line say the same (0.63.3).
    assert found["planet"] and found["cam"] and found["radius"]


def covered(*spots):
    """Dark sky, with the game's mission text over parts of the block: (top, bottom, left, right)."""
    pixels, w, h = drawn(behind(20))
    a = np.frombuffer(pixels, np.uint8).reshape(h, w, 4).copy()
    for top, bottom, left, right in spots:
        a[top:bottom, left:right] = 235
    return a.tobytes(), w, h


SYSTEM_LINES = (44, 70, 560, 760)


def test_the_mission_text_over_the_systems_lines():
    """0.63.3, seen in the game: no position for as long as the HUD's mission text lay over those two lines."""
    from sevenhills_link import screen
    from sevenhills_link.location import Places
    places = Places.load()
    found = numbers_in(*covered(SYSTEM_LINES))
    assert found["system"] is None and found["planet"] == PLANET        # the planet's own line, which the camera's confirms
    # Windows reads no name there: the planet is the one of a moment ago, when the radius is the same.
    text, lines = screen.with_names("", found, places, {}, {}, None, "nyx/nyx-i")
    assert lines and screen.read_debug_text(text)["block"]
    pos = screen.position.body_position(text, places)
    assert pos and pos["body"] == "nyx/nyx-i" and not screen.position.system_position(text)
    assert screen.with_names("", found, places, {}, {}, None, None) == ("", 0)
    assert screen.with_names("", found, places, {}, {}, None, "pyro/terminus") == ("", 0)      # another radius
    # The planet's line covered too: the camera's line alone, a few metres off.
    found = numbers_in(*covered((31, 70, 560, 760)))
    assert found["planet"] and max(abs(a - b) for a, b in zip(glyphs.metres(found["planet"]), glyphs.metres(PLANET))) < glyphs.CAM_SLACK_M


def test_one_line_is_not_enough_when_the_systems_are_covered():
    """The camera's line and the "Radius:" line must say the same: one of them alone is not believed."""
    cam, radius = ["-341664.000000", "-322294.000000", "883172.900000"], ["1000000.000000", "298.000000", "2.000000"]
    assert glyphs._by_camera(cam, radius, [])
    assert glyphs._by_camera(cam, None, []) is None and glyphs._by_camera(None, radius, []) is None
    assert glyphs._by_camera(["-341664.000000", "-322294.000000", "888172.900000"], radius, []) is None
    assert glyphs._by_camera(cam, ["1000000.000000", "298.000000", "20.000000"], []) is None


def test_without_numpy_the_old_way_stands(monkeypatch):
    monkeypatch.setattr(glyphs, "_sheet", lambda *a: None)
    assert numbers_in(*drawn(behind(245))) is None
    assert numbers_in(*drawn(behind(40)))["planet"] == PLANET


FOUND = {"system": SYSTEM, "planet": PLANET, "cam": CAM.split(), "radius": ["1000000.000000", "298.000000", "2.000000"]}


def test_the_planet_from_the_numbers_alone():
    assert body_of_numbers(FOUND, PLACES) == "nyx/nyx-i"
    assert body_of_numbers({**FOUND, "planet": None}, PLACES) is None             # in open space
    assert body_of_numbers({**FOUND, "radius": None}, PLACES) is None
    assert body_of_numbers({**FOUND, "radius": ["260000.000000", "1.0", "1.0"]}, PLACES) is None      # not that large
    assert body_of_numbers({**FOUND, "system": "1.0000km 2.0000km 3.0000km"}, PLACES) is None        # no planet there
    # A planet and its moons lie close together: the radius says which.
    at = {**FOUND, "system": "-18962000.0000km -2665000.0000km 1.0000km"}
    assert body_of_numbers({**at, "radius": ["260000.000000", "1.0", "1.0"]}, PLACES) == "stanton/crusader/cellin"
    assert body_of_numbers({**at, "radius": ["295000.000000", "1.0", "1.0"]}, PLACES) == "stanton/crusader/daymar"
    # Pyro IV and Pyro V lie close and the list has no radius for them: not guessed.
    assert body_of_numbers({**FOUND, "system": "-3800000.0000km -42900000.0000km 1.0000km"}, PLACES) is None


def test_the_lines_are_written_only_where_no_name_was_read():
    text, n = with_names("", FOUND, PLACES, {"nyx": "881311687118"})
    assert n == 5 and "Zone: SolarSystem_881311687118 Pos: " + SYSTEM in text
    pos = position.body_position(text, PLACES)
    assert pos["body"] == "nyx/nyx-i" and pos["lat"] == pytest.approx(61.995, abs=0.01) and pos["lon"] == pytest.approx(-136.671, abs=0.01)
    assert with_names(text, FOUND, PLACES) == (text, 0)            # it is all there already
    other = "Zone: OOC_Stanton_2c_Yela Pos: x\nZone: Root Pos: x"
    assert with_names(other, FOUND, PLACES) == (other, 0)          # Windows read another body's name
    assert with_names("hello", None, PLACES) == ("hello", 0)


def look(monkeypatch, pictures: list, ocr: str = ""):
    """ScreenReader._once over each picture in turn, with a Windows reader that reads `ocr`."""
    now = {"i": 0}

    async def recognize(_e, _px, _w, _h):
        return ocr

    monkeypatch.setattr(screen, "_game_rect", lambda: (0, 0, 2560, 1440))
    monkeypatch.setattr(screen, "_grab", lambda box: pictures[now["i"]])
    monkeypatch.setattr(screen, "_max_side", lambda e: 4000)
    monkeypatch.setattr(screen, "_enlarge", lambda px, w, h, m, s, p: (px, w, h, 1))
    monkeypatch.setattr(screen, "_recognize", recognize)
    r = ScreenReader(Tracker(PLACES), PLACES)
    r.set_enabled(True)
    loop = asyncio.new_event_loop()
    try:
        for now["i"] in range(len(pictures)):
            r._once(loop)
    finally:
        loop.close()
    return r


def test_in_the_snow_the_position_is_sent_though_windows_read_nothing(monkeypatch):
    snow = drawn(behind(245, 8))
    r = look(monkeypatch, [snow, snow])
    assert r.status == "reading" and r.place_id == "nyx/nyx-i"
    assert r.tracker.screen_pos["lat"] == pytest.approx(61.995, abs=0.01) and r.tracker.screen_pos["lon"] == pytest.approx(-136.671, abs=0.01)
    assert r.tracker.screen_space["sys"] == "nyx"


def test_a_screen_without_the_text_is_no_position_and_is_not_searched(monkeypatch):
    tried = []
    real = glyphs.read_numbers
    monkeypatch.setattr(glyphs, "read_numbers", lambda *a: (tried.append(1), real(*a))[1])
    plain = (np.dstack([behind(245, 8).astype(np.uint8)] * 4).tobytes(), W, H)
    r = look(monkeypatch, [plain, plain])
    assert r.status == "no_text" and r.tracker.screen_pos is None and len(tried) == 2


# ---- 0.63.1: a line that is covered, and a look that reads nothing

def hidden(name="sun_hud", rows=((350, 378),)):
    """The picture with the CamPos and Radius lines gone."""
    from pathlib import Path

    from PIL import Image
    img = Image.open(Path(__file__).parent / "data" / f"debug_numbers_{name}.png").convert("RGB")
    for a, b in rows:
        img.paste((90, 150, 230), (0, a, 760, b))
    return numbers_in(img.tobytes("raw", "BGRX"), *img.size)


def test_the_radius_line_is_worked_out_from_the_body_the_member_was_on():
    found = hidden()
    assert found["planet"] and not found["radius"] and not found["cam"]
    whole, body = screen.with_radius("", found, PLACES, {}, "nyx/nyx-i")
    text, n = with_names("", whole, PLACES, {}, {}, body)
    pos = position.body_position(text, PLACES)
    assert n and body == pos["body"] == "nyx/nyx-i" and 11_580 <= pos["alt"] <= 11_600
    assert screen.with_radius("Zone: nyx1 Pos: 1", found, PLACES, {}, None)[1] == "nyx/nyx-i"          # by its name
    for text, recent in (("", None), ("", "pyro/terminus"), ("Zone: pyro6 Pos: 1", "nyx/nyx-i")):      # not known, or not that large
        assert screen.with_radius(text, found, PLACES, {}, recent) == (found, None)


def test_a_look_that_reads_nothing_does_not_start_it_over():
    r = ScreenReader(Tracker(PLACES), PLACES)
    whole, body = screen.with_radius("", hidden(), PLACES, {}, "nyx/nyx-i")
    text = with_names("", whole, PLACES, {}, {}, body)[0]
    r._look_position(text, 100.0, True)
    r._look_position("nothing", 102.0)
    assert r.position is None
    r._look_position(text, 104.0, True)
    assert r.position["body"] == "nyx/nyx-i" and r.position["agl"] is None
    again = ScreenReader(Tracker(PLACES), PLACES)
    again._look_position(text, 100.0, True)
    again._look_position(text, 100.0 + screen.PREV_COUNTS_S + 1, True)
    assert again.position is None                                    # too long ago to confirm anything


def test_a_fault_in_the_second_reading_is_told_and_costs_nothing(monkeypatch):
    from sevenhills_link import glyphs, glyphshadow
    monkeypatch.setitem(glyphs.TROUBLE, "why", None)

    def broken(*_a, **_k):
        raise ImportError("no numpy here")
    monkeypatch.setattr(glyphshadow.Sheet, "__init__", broken)
    found = hidden(rows=())
    assert found and found["planet"]          # by the white of the evened picture (0.63.1)
    assert glyphs.TROUBLE["why"] == "ImportError: no numpy here"
    r = ScreenReader(Tracker(PLACES), PLACES)
    assert r.report()["numbers_error"] == "ImportError: no numpy here"


@pytest.mark.parametrize("tone", [lambda v: v ** 0.5, lambda v: 0.2 + 0.8 * v, lambda v: 0.65 * v, lambda v: 0.75 * v ** 0.7, lambda v: 2 * v])
def test_a_paler_or_dimmer_screen_is_read_as_well(tone):
    from pathlib import Path

    from PIL import Image
    img = Image.open(Path(__file__).parent / "data" / "debug_numbers_sun_hud.png").convert("RGB")
    img = img.point([min(255, round(255 * tone(v / 255))) for v in range(256)] * 3)
    found = numbers_in(img.tobytes("raw", "BGRX"), *img.size)
    assert found["system"] == "6469299.0857km -3793654.6826km -653.9064km" and found["planet"] == "-118.9627km 762.6077km -653.9064km"
