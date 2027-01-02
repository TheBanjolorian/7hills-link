"""glyphs.py: the numbers of the debug text read by matching each character's shape.

The pictures in tests/data are the top-right 760 × 420 px of real PTU 5.0 screens at
2560 × 1440 (29 Nov 2026), everything blacked out but the lines the matching reads: the
zone lines and, where the screen had them, the "CamPos" and "Radius:" lines (see
tests/data/README.md). What they say was read off the screenshots by eye.
"""

from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from sevenhills_link import glyphs, position  # noqa: E402
from sevenhills_link.location import Places, Tracker  # noqa: E402
from sevenhills_link.screen import ScreenReader, _with_numbers, numbers_in, read_debug_text  # noqa: E402

DATA = Path(__file__).parent / "data"
PLACES = Places.load()


@pytest.fixture(autouse=True)
def _edge_as_new():
    """The place the text was last found at is kept between looks: every test starts fresh."""
    from sevenhills_link import screen
    screen._EDGE.update(px=screen.EDGES[0], searched=0.0)


def corner(name: str) -> tuple[bytes, int, int]:
    """A test picture as a screen capture hands it over (BGRA)."""
    img = Image.open(DATA / f"debug_numbers_{name}.png").convert("RGB")
    return img.tobytes("raw", "BGRX"), img.width, img.height


# What Windows' reader makes of such a screen: the names, and numbers that are no numbers.
OCR_SKY = """Zone: cluster_ht_a_science_l_003_remote_arctic (Big Ridge) Pos: -14.7B73km B99Ø.73m 1139.b9m
Zone: sector_ht_a_arctic_001 (Northern Reach) Pos: -11.4352km 4B.54B7km
Zone: nyx1 Pos: -2bb.b924km -5B1.245bkm
Zone: SolarSystem_881311687118 Pos: b4bBB34.b49Økm -3794Ø32
Zone: Root Pos: b4bBB34.b49Økm
Current player location : sector ht a arctic 001 (Northern Reach) (LZ : sector ht a arctic 001 (Northern Reach))
Planet:nyx1 (working) (Load Complete)
XYPos: -343429.399256 -748490.911895 Page: 5 (-Z)"""


def test_the_shapes_are_all_there():
    assert {ch for ch, _ in glyphs.SHAPES} == set("0123456789.-km")
    assert all(len(bytes.fromhex(v)) == glyphs.ROWS * glyphs.COLS for v in glyphs.SHAPES.values())
    assert len(glyphs.TEMPLATES[0]) == len(glyphs.TEMPLATES[1]) == 14


def test_a_daylight_sky_with_a_planet_line():
    found = numbers_in(*corner("sky"))
    assert found == {"system": "6468834.6490km -3794032.5574km -776.5567km",
                     "planet": "-266.6924km -581.2456km -776.5567km",
                     "cam": ["-266692.383899", "-581245.641523", "-776556.680939"],
                     "radius": ["1000000.000000", "4694.187500", "1293.686279"]}


def test_clouds_behind_the_text():
    found = numbers_in(*corner("clouds"))
    assert found["system"] == "6468837.5948km -3794025.0537km -779.3512km"
    assert found["planet"] == "-266.2084km -584.0319km -779.3512km"
    assert found["radius"] == ["1000000.000000", "4745.312500", "4882.550781"]


def test_a_nebula_and_no_planet_near():
    """In open space the zone above the SolarSystem line is no planet's: the camera's line
    (a planet millions of km away) does not confirm it, and it is not taken for one."""
    found = numbers_in(*corner("nebula"))
    assert found["system"] == "-13499930.5501km -23382702.7140km -35.5364km"
    assert found["planet"] is None and found["cam"] is None


def test_something_white_behind_the_text_is_read_by_the_black():
    """A white mesh right behind the first number: its minus sign is washed out on both the
    SolarSystem and the Root line, so the two agree on a number without it, 27 million km
    from where the player is. The space the sign leaves gives it away, and by the white alone
    nothing is read. The black under each character is there, and by that all of it is (0.63.0)."""
    pixels, w, h = corner("white_mesh")
    assert glyphs._numbers(glyphs.darkest(pixels, w, h), w, h) is None
    assert numbers_in(pixels, w, h)["system"] == "-13499931.5646km -23382702.3809km -36.8952km"


def test_not_the_debug_text_gives_nothing():
    assert numbers_in(bytes(760 * 420 * 4), 760, 420) is None                  # a black corner
    assert numbers_in(bytes([255]) * (760 * 420 * 4), 760, 420) is None        # a white one
    assert numbers_in(b"", 0, 0) is None
    assert numbers_in(bytes(100), 760, 420) is None                            # a capture that is too short
    # The same text 3 px further left (a window whose frame covers the edge, another layout): nothing agrees.
    img = Image.open(DATA / "debug_numbers_sky.png").convert("RGB")
    moved = Image.new("RGB", img.size)
    moved.paste(img, (-3, 0))
    assert numbers_in(moved.tobytes("raw", "BGRX"), *img.size) is None


def test_a_line_not_one_line_apart_is_no_pair():
    """Two lines with the same numbers count only one line apart, the lower one shaped like
    the Root line."""
    img = Image.open(DATA / "debug_numbers_nebula.png").convert("RGB")
    apart = Image.new("RGB", img.size)
    apart.paste(img.crop((0, 43, 760, 57)), (0, 43))       # the SolarSystem line where it was
    apart.paste(img.crop((0, 56, 760, 70)), (0, 86))       # the Root line 30 px lower
    assert numbers_in(apart.tobytes("raw", "BGRX"), *img.size) is None


def test_the_numbers_go_where_the_names_are():
    found = numbers_in(*corner("sky"))
    text, lines = _with_numbers(OCR_SKY, found, PLACES)
    assert lines == 5                                       # SolarSystem, Root, nyx1, CamPos, Radius
    assert "Zone: nyx1 Pos: -266.6924km -581.2456km -776.5567km" in text
    assert "Zone: SolarSystem_881311687118 Pos: 6468834.6490km -3794032.5574km -776.5567km" in text
    assert "Zone: Root Pos: 6468834.6490km -3794032.5574km -776.5567km" in text
    assert "Radius: 1000000.000000 ElevationUnderCam: 4694.187500 Altitude 1293.686279" in text
    # The lines no position is read from keep what the OCR made of them.
    assert "Pos: -14.7B73km" in text and "Current player location" in text
    # Before: no position at all from this reading. Now both, and they pass every check.
    assert position.body_position(OCR_SKY, PLACES) is None and position.system_position(OCR_SKY) is None
    pos = position.body_position(text, PLACES)
    assert pos and pos["body"] == "nyx/nyx-i" and pos["checked"] == ["distance", "side"]
    assert abs(pos["alt"] - 5988) <= 2          # 4694 m of ground above the radius, 1294 m above the ground
    space = position.system_position(text)
    assert space and (space["x"], space["y"], space["z"]) == (6468834.6, -3794032.6, -776.6) and space["checked"] == ["root"]


def test_nothing_found_leaves_the_text_alone():
    assert _with_numbers(OCR_SKY, None, PLACES) == (OCR_SKY, 0)
    assert _with_numbers(None, None, PLACES) == ("", 0)


def test_no_line_is_made_up_for_a_name_the_ocr_did_not_read():
    """Without a SolarSystem line in what the OCR read there is no name to say which system
    the numbers belong to, and without the planet's name no body: nothing is written."""
    found = numbers_in(*corner("sky"))
    bare = "Zone: cluster_ht_a Pos: 1.00m 2.00m 3.00m\nZone: other-thing Pos: 1.00m 2.00m 3.00m\nCurrent player location : X (LZ : X)"
    text, lines = _with_numbers(bare, found, PLACES)
    assert "SolarSystem" not in text and "Root" not in text and "nyx1" not in text
    assert lines == 1 and "Radius: 1000000.000000" in text       # the radius line alone says nothing
    assert position.body_position(text, PLACES) is None and position.system_position(text) is None


def test_two_bodies_named_get_no_planet_numbers():
    """The planet's numbers go to the one body the zones name. Two different ones (a misread
    name, a moon and its planet): which line is the planet's is not known, the OCR's stand."""
    found = numbers_in(*corner("sky"))
    two = OCR_SKY.replace("Zone: sector_ht_a_arctic_001 (Northern Reach) Pos:", "Zone: OOC_Stanton_2c_Yela Pos:")
    text, _ = _with_numbers(two, found, PLACES)
    assert "Zone: nyx1 Pos: -2bb" in text and "CamPos" not in text


def test_the_reader_sends_what_the_matching_read():
    """Two looks at the same screen: the place, the position on the body and the one in the
    system's frame all count, where the OCR's numbers alone gave only the place."""
    found = numbers_in(*corner("sky"))
    text, lines = _with_numbers(OCR_SKY, found, PLACES)
    reader = ScreenReader(Tracker(PLACES), PLACES)
    reader.look(text, matched=lines)
    reader.look(text, matched=lines)
    assert reader.place_id and reader.place_id.startswith("nyx")
    assert reader.last["matched"] == 5
    assert reader.position and reader.position["body"] == "nyx/nyx-i" and reader.position["r"] == 1000
    assert abs(reader.position["lat"] - (-50.52)) < 0.05 and abs(reader.position["lon"] - (-114.65)) < 0.05
    assert reader.space and reader.space["sys"] == "nyx" and reader.space["x"] == 6468834.6
    alone = ScreenReader(Tracker(PLACES), PLACES)
    alone.look(OCR_SKY)
    alone.look(OCR_SKY)
    assert alone.place_id and alone.position is None and alone.space is None and alone.last["matched"] is None


def test_the_block_is_still_the_ocrs_to_find():
    """The matching adds numbers to lines the OCR found; whether the debug block is there
    is still decided by the zone lines in the text."""
    found = numbers_in(*corner("sky"))
    text, _ = _with_numbers("FPS 35.7\nSession: x", found, PLACES)
    assert not read_debug_text(text)["block"]


def test_a_look_matches_the_numbers_once_and_uses_them(monkeypatch):
    """ScreenReader._once: the corner is captured, its numbers matched by shape once (not
    once per way of reading), and put into what the OCR read before anything is decided:
    with them the reading is not "a place but no numbers", so the other ways are not tried."""
    import asyncio

    from sevenhills_link import screen
    grabs, ocr_runs, matchings = [], [], []
    pixels, w, h = corner("sky")
    real = screen.numbers_in

    def numbers(*a):
        matchings.append(1)
        return real(*a)

    async def recognize(_e, _px, _w, _h):
        ocr_runs.append(1)
        return OCR_SKY

    monkeypatch.setattr(screen, "_game_rect", lambda: (0, 0, 2560, 1440))
    monkeypatch.setattr(screen, "_grab", lambda box: (grabs.append(box), (pixels, w, h))[1])
    monkeypatch.setattr(screen, "numbers_in", numbers)
    monkeypatch.setattr(screen, "_max_side", lambda e: 4000)
    monkeypatch.setattr(screen, "_enlarge", lambda px, w_, h_, m, s, p: (px, w_, h_, 1))
    monkeypatch.setattr(screen, "_recognize", recognize)
    r = ScreenReader(Tracker(PLACES), PLACES)
    r.set_enabled(True)
    loop = asyncio.new_event_loop()
    try:
        r._once(loop)
        r._once(loop)
    finally:
        loop.close()
    assert grabs == [(2560 - 760, 0, 2560, 420)] * 2 and len(ocr_runs) == 2 and len(matchings) == 2
    assert r.way == 0 and r.last["matched"] == 5
    assert r.position and r.position["body"] == "nyx/nyx-i" and r.space and r.space["sys"] == "nyx"
    assert r.tracker.screen_pos and r.tracker.screen_space


def test_a_failed_matching_never_fails_the_look(monkeypatch):
    from sevenhills_link import screen
    monkeypatch.setattr(screen.glyphs, "read_numbers", lambda *a: 1 / 0)
    assert numbers_in(*corner("sky")) is None


def test_a_misread_solarsystem_name_still_gets_the_numbers():
    """Windows read "SolarSystem_881311687118" as "50tarsystem_881311687118" on the real sky
    picture (the build, 29 Nov 2026), so the system's numbers had no line to go on."""
    found = numbers_in(*corner("sky"))
    read = OCR_SKY.replace("Zone: SolarSystem_881311687118 Pos:", "Zone: 50tarsystem_881311687118 Pos:")
    assert position.system_position(read) is None
    text, lines = _with_numbers(read, found, PLACES)
    assert lines == 5 and "Zone: SolarSystem_881311687118 Pos: 6468834.6490km" in text
    space = position.system_position(text)
    assert space and space["zone"] == "881311687118" and space["checked"] == ["root"]
    # A zone that only has "system" somewhere in its name is not it.
    other, _ = _with_numbers("Zone: life_system_room Pos: 1.00m 2.00m 3.00m\nZone: Root Pos: x", found, PLACES)
    assert "SolarSystem" not in other


def _space_text(x_km: float) -> str:
    line = f"{x_km:.4f}km 13539980.2368km 12526208.9056km"
    return (f"Zone: AEGS_Eclipse_883339861166 Pos: -0.00m 6.89m 0.73m\nZone: SolarSystem_879573084226 Pos: {line}\n"
            f"Zone: Root Pos: {line}\nCurrent player location : StantonSolarSystem")


def test_the_position_follows_a_ship_through_quantum_travel():
    """On a PTU 5.0 recording an Eclipse in quantum travel moved 464 486 km in 3.5 s. Numbers
    matched by shape are already confirmed by the Root line, so two such readings count
    when light could have covered the distance; numbers from the OCR alone still do not."""
    from sevenhills_link.screen import _space_matched
    r = ScreenReader(Tracker(PLACES), PLACES)
    assert r._look_space(_space_text(-45822364.7470), 100.0, "stanton", sure=True) and r.space is None   # the first reading
    r._look_space(_space_text(-46087783.0), 102.0, "stanton", sure=True)                 # 265 000 km in 2 s
    assert r.space and r.space["x"] == -46087783.0 and r.space["sys"] == "stanton"
    assert r.tracker.screen_space["x"] == -46087783.0
    r._look_space(_space_text(-46286850.1443), 103.5, "stanton", sure=True)
    assert r.space["x"] == -46286850.1
    # Faster than light is no position: a million km in two seconds.
    r._look_space(_space_text(-47286850.0), 105.5, "stanton", sure=True)
    assert r.space["x"] == -46286850.1
    # The same jump read by the OCR alone: nothing counts, as before 0.11.1.
    o = ScreenReader(Tracker(PLACES), PLACES)
    o._look_space(_space_text(-45822364.7470), 100.0, "stanton")
    o._look_space(_space_text(-46087783.0), 102.0, "stanton")
    assert o.space is None
    # One matched reading after one from the OCR: the narrow limit still holds.
    o._look_space(_space_text(-46286850.1443), 103.5, "stanton", sure=True)
    assert o.space is None
    # Which reading is "matched": the text's position is the one found by shape.
    found = {"system": "-45822364.7470km 13539980.2368km 12526208.9056km"}
    assert _space_matched(_space_text(-45822364.7470), found)
    assert not _space_matched(_space_text(-45822364.7470), None)
    assert not _space_matched(_space_text(-45822999.0), found)
    assert not _space_matched("nothing", found)


def test_standing_still_counts_as_before():
    r = ScreenReader(Tracker(PLACES), PLACES)
    for now, sure in ((100.0, False), (102.0, True), (104.0, False)):
        r._look_space(_space_text(-45822364.7470), now, "stanton", sure=sure)
    assert r.space and r.space["x"] == -45822364.7


def test_the_text_is_found_nearer_the_edge_and_the_place_is_kept():
    """A window that shows a few pixels less of the picture than the game draws (2555 and
    2559 px wide pictures from a member's PC): the lines end nearer the right edge."""
    from sevenhills_link import screen
    img = Image.open(DATA / "debug_numbers_sky.png").convert("RGB")
    moved = Image.new("RGB", img.size)
    moved.paste(img, (5, 0))                                   # the text now ends 1 px from the edge
    pixels = moved.tobytes("raw", "BGRX")
    assert numbers_in(pixels, *img.size, search=False) is None
    found = numbers_in(pixels, *img.size)
    assert found and found["system"] == "6468834.6490km -3794032.5574km -776.5567km" and found["planet"]
    assert screen._EDGE["px"] == 1
    # From then on it is read there at once, and a screen with nothing on it is not searched again for a while.
    assert numbers_in(pixels, *img.size, search=False) == found
    assert numbers_in(bytes(760 * 420 * 4), 760, 420) is None and screen._EDGE["px"] == 1


def _scribble(img, x: int, base: int):
    """Something of the picture showing in one character's place: a bright stroke."""
    for i in range(8):
        img.putpixel((x + i, base - 8 + i), (250, 250, 250))
        img.putpixel((x + i, base - 7 + i), (250, 250, 250))


def test_something_in_a_space_of_the_root_line_does_not_cost_the_position():
    """A member's own name plate (a hologram) stood behind his Root line and turned the space
    between two numbers into a character. The SolarSystem line is whole and every character
    of the Root line's numbers says the same, so the two still agree."""
    img = Image.open(DATA / "debug_numbers_nebula.png").convert("RGB")
    _scribble(img, 545, 66)                                    # the space after the Root line's first number
    found = numbers_in(img.tobytes("raw", "BGRX"), *img.size)
    assert found and found["system"] == "-13499930.5501km -23382702.7140km -35.5364km"


def _paint_over(img, chars_from_right: int, base: int, count: int = 1):
    """White over `count` characters of a line, the last of them `chars_from_right` from its end."""
    left = round(754 - (chars_from_right + count) * 7.5)
    for x in range(left, left + round(count * 7.5)):
        for y in range(base - 9, base + 3):
            img.putpixel((x, y), (250, 250, 250))


def test_one_character_of_the_root_line_lost_behind_a_hud_plate():
    """A HUD plate stood over a member's Root line on every look and turned one character of
    a number into another (0.11.2). The SolarSystem line is whole and sure of that
    character, the Root line was not sure of its own: the two still agree."""
    img = Image.open(DATA / "debug_numbers_nebula.png").convert("RGB")
    _paint_over(img, 20, 66)                                   # one digit of the Root line's second number
    found = numbers_in(img.tobytes("raw", "BGRX"), *img.size)
    assert found and found["system"] == "-13499930.5501km -23382702.7140km -35.5364km"


def test_more_of_the_root_line_lost_and_it_confirms_nothing():
    img = Image.open(DATA / "debug_numbers_nebula.png").convert("RGB")
    _paint_over(img, 20, 66, count=3)
    assert numbers_in(img.tobytes("raw", "BGRX"), *img.size) is None


def test_something_in_the_spaces_of_both_lines():
    """Grass behind the text: something in a space of the SolarSystem line and of the Root
    line. Read as a character it would glue two numbers together; set aside as "something
    there", the numbers stand."""
    img = Image.open(DATA / "debug_numbers_nebula.png").convert("RGB")
    _scribble(img, 545, 53)
    _scribble(img, 545, 66)
    found = numbers_in(img.tobytes("raw", "BGRX"), *img.size)
    assert found and found["system"] == "-13499930.5501km -23382702.7140km -35.5364km"


def test_something_in_the_space_between_root_and_pos():
    """A bright canopy behind the space between "Root" and "Pos:" turned it into a letter on a
    member's screen (0.12.2), so the line was not known for the Root line though every number
    on it was right."""
    img = Image.open(DATA / "debug_numbers_nebula.png").convert("RGB")
    # The Root line ends 42 characters after the space between "Root" and "Pos:".
    found_before = numbers_in(img.tobytes("raw", "BGRX"), *img.size)
    text = "-13499930.5501km -23382702.7140km -35.5364km"
    x = round(754 - (len(text) + 6) * 7.5) + 1                # the space between "Root" and "Pos:"
    for i in range(7):                                         # a short bright stroke: read as a weak "-"
        for y in (62, 63):
            img.putpixel((x + i, y), (250, 250, 250))
    found = numbers_in(img.tobytes("raw", "BGRX"), *img.size)
    assert found_before and found and found["system"] == found_before["system"]


# The outpost screen (LIVE 4.10, 13 Dec 2026): on foot at Canard View on Terminus, at night.
# Its block has no "CamPos" line. What Windows' reader could make of it: the names, and
# numbers that are no numbers.
OCR_OUTPOST = """CamDir: -158 -12 -55 FOV: 84 Focal: 0.10 FStop: 64.0
Zone: pyro6 Pos: -2ØØ.Ø494km 179.Ø41bkm -1Ø2.2l72km
Zone: SolarSystem_967289531732 Pos: -4811BØ4Ø.2291km 485Ø3263.1Ø33km
Zone: Root Pos: -4811BØ4Ø.2291km
Current player location : Pyro6 Outpost col m trdpst indy 001  (LZ : Pyro6 Outpost col m trdpst indy 001)
Planet:pyro6  (Load Complete)
Radius: 2B5ØØØ.ØØØØØØ ElevationUnderCam: 2263.6B75ØØ Altitude 6.24B362
XYPos: 255071.152212 -145623.496894 Page: 1 (-X)"""


def test_no_camera_line_and_the_radius_line_confirms_the_planet():
    """No "CamPos" line on this screen: before 0.30.1 the planet's line was never read by
    shape, and with only the reader's numbers the position on Terminus never counted. Its
    distance from the middle (287 269.93 m) is what the Radius line adds up to (287 269.94 m)."""
    found = numbers_in(*corner("outpost_night"))
    assert found == {"system": "-48118040.2291km 48503263.1033km -102.2172km",
                     "planet": "-200.0494km 179.0416km -102.2172km",
                     "cam": None,
                     "radius": ["285000.000000", "2263.687500", "6.248362"]}


def test_without_the_radius_line_the_height_confirms_the_planet():
    """0.63.1: the planet's line and the SolarSystem line end with the same number."""
    img = Image.open(DATA / "debug_numbers_outpost_night.png").convert("RGB")
    img.paste((0, 0, 0), (0, 290, 760, 320))                 # the Radius line gone
    found = numbers_in(img.tobytes("raw", "BGRX"), *img.size)
    assert found and found["radius"] is None and found["planet"] == "-200.0494km 179.0416km -102.2172km"


def test_only_a_body_as_high_as_the_system_line_says():
    system = "6469299.0857km -3793654.6826km -653.9064km"
    same = glyphs._same_height
    assert same(system, ["-97.8717km -143.5354km -3440.19m", "-118.9627km 762.6077km -653.9064km"]) == "-118.9627km 762.6077km -653.9064km"
    assert same(system, ["-118.9627km 762.6077km -653.9164km"]) is None          # ten metres off: a misread digit
    assert same("1.0km 2.0km 3.00m", ["0.01m 9.27m 3.00m"]) is None              # a ship, not a planet
    assert same(system, ["-118.9627km 762.6077km -653.9064km", "-118.9627km 762.0077km -653.9064km"]) is None


def test_the_sun_and_the_hud_behind_the_text():
    """A member's ship over Nyx I, where no position came (2 January 2027)."""
    assert numbers_in(*corner("sun_hud")) == {
        "system": "6469299.0857km -3793654.6826km -653.9064km", "planet": "-118.9627km 762.6077km -653.9064km",
        "cam": ["-118962.667401", "762607.740293", "-653906.427862"], "radius": ["1000000.000000", "242.687500", "11348.286133"]}


def test_the_outpost_screen_gives_terminus_and_canard_view():
    """The whole way: the numbers by shape go into what the reader read, the position on
    Terminus checks out, and the location line the place list does not know ("Pyro6 Outpost
    col m trdpst indy 001") is put at Canard View, about 200 m from where the player stands."""
    found = numbers_in(*corner("outpost_night"))
    text, lines = _with_numbers(OCR_OUTPOST, found, PLACES)
    assert lines == 4                                       # SolarSystem, Root, pyro6, Radius
    assert position.body_position(OCR_OUTPOST, PLACES) is None
    pos = position.body_position(text, PLACES)
    assert pos and pos["body"] == "pyro/terminus" and pos["checked"] == ["distance", "side"]
    assert (pos["lat"], pos["lon"]) == (-20.84388, 138.17187)     # five decimals (0.33.1)
    r = ScreenReader(Tracker(PLACES), PLACES)
    r.look(text, matched=lines)
    r.look(text, matched=lines)
    assert r.place_id == "pyro/terminus/canard-view"
    assert r.position and r.position["body"] == "pyro/terminus" and r.position["r"] == 285
    assert r.space and r.space["sys"] == "pyro"
