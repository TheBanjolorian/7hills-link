"""The numbers of the `r_displayinfo` debug text, read by matching each character's shape.

Windows' text recognition (screen.py) reads the words of the debug block well and its
numbers badly: the digits are 12 px high, and with a nebula, clouds or a daylight sky
behind them it reads the zone names and not one position (measured on PTU 5.0 screens,
29 Nov 2026). The numbers are the easy part for a reader that knows the text, though:
the game draws the block in one face at one size, against the right edge of the window,
so every character stands in a place that can be worked out, and there are only fourteen
of them to tell apart ("0" to "9", ".", "-", "k", "m").

What is known about how the game draws the block (measured on lossless screenshots at
2560 × 1440; the text has the same size in pixels in any window):

  - a character is 7.5 px wide, so every other one starts on a half pixel and is drawn
    slightly differently: there are two shapes of each (glyphdata.py);
  - a line ends 6 px from the window's right edge (nearer when the window shows less of
    the picture than the game draws: screen.numbers_in looks for it); one with an odd number of characters
    starts on a half pixel, rounded either way, so both are tried;
  - the zone lines stand 13 px apart, the first with its baseline at 40 px.

What is read, and nothing else:

    Zone: nyx1 Pos: -266.6924km -581.2456km -776.5567km        the three numbers
    Zone: SolarSystem_881311687118 Pos: 6468834.6490km ...     the three numbers
    Zone: Root Pos: 6468834.6490km ...                         the three numbers
    CamPos Planet Zone: -266692.383899 -581245.641523 ...      the three numbers
    Radius: 1000000.000000 ElevationUnderCam: ... Altitude ... the three numbers

The names on those lines still come from Windows' reader (screen._with_numbers puts the
two together), and so does everything else.

A shape that looks like a digit is not believed for that alone:

  - the block always ends its zone lines with the SolarSystem line and the Root line,
    which carry the same numbers. Nothing is returned unless two lines 13 px apart read
    as the same three numbers; with something bright right behind the text they do not,
    and Windows' reading stands as before;
  - the planet's line has no twin, but the camera's line says the same spot in metres: a
    zone line counts as the planet's when the "CamPos" line agrees with it. Some screens
    have no "CamPos" line (LIVE 4.10, on foot at an outpost on Terminus, 13 Dec 2026):
    there a zone line counts as the planet's when its distance from the body's middle is
    what the "Radius:" line adds up to (radius + elevation + altitude) within
    RADIUS_SLACK_M. On real screens the two agree to a few centimetres; a misread digit
    of any weight breaks it;
  - a number must have the game's own shape (metres with two decimals, kilometres with
    four, the other lines with six) and every character of it must match its shape
    (MIN_SCORE);
  - what stands before the numbers is counted: the lines are known by the lengths of
    their words ("Zone: Root Pos:" is 5, 4 and 4 characters), with one space between
    them. A minus sign washed out by something white behind it leaves two spaces, on the
    SolarSystem and the Root line alike, and the two would agree on a number 27 million
    km away: the second space drops the line (seen on a real screen, tests/data);
  - after that the position goes through every check it went through before
    (position.py, screen.py): distance from the body's middle against the Radius line,
    the camera's line, two readings in a row, reachable from the last one.

Where the text is drawn differently (the window's frame cutting the right edge, a
stretched or scaled picture, the QR code moving the block) no two lines agree, nothing is
returned and nothing changes. Needs Pillow for one step (the darkest of each pixel's
three colours); the matching itself is plain Python, about 0.1 s a look.

In front of something bright the white of the characters is not enough. There they are read a
second time by their black shadow as well (glyphshadow.py, 0.63.0), with the same checks.
"""

from __future__ import annotations

import logging
import re
from operator import mul

from .glyphdata import SHAPES

log = logging.getLogger(__name__)

EDGE = 6                 # px between the end of a line and the window's right edge
ROWS, COLS = 12, 8       # the part of a character's cell that is compared: 9 px above the baseline to 2 below
FIRST_ZONE = 40          # baseline of the first zone line, px from the top of the window
LINE = 13                # px from one zone line to the next
BRIGHT = 200             # darkest colour of the white text is 230 and up; a sky's or a nebula's 60 to 120
# How well a character of a number must match its shape (1.0: exactly). Measured on real
# screens: 0.82 and up on a dark picture, down to 0.5 with cloud, leaves or a hologram behind
# it. No number is believed for its score alone: every one is held against a second line
# (SolarSystem = Root, planet = CamPos, Radius = the planet's distance from the middle).
OFF = 2                  # in how many places the SolarSystem and the Root line may differ ...
OFF_BELOW = 0.65         # ... when the differing character matched its shape less well than this
OFF_SURE = 0.80          # ... and the one on the whole line at least this well
UNSURE = 0.45            # below this a shape is no character of a number at all ("?")
MIN_SCORE = 0.50
CAM_SLACK_M = 100.0      # how far the camera's line may lie from the planet's zone line (position.py uses the same)
# Without a camera's line: how far the planet's zone line may lie from the distance the
# "Radius:" line adds up to. Measured on real screens: 0.005 to 0.02 m, standing and flying
# at 4.9 km; the zone line's own rounding (0.1 m a number) is 0.2 m at most.
RADIUS_SLACK_M = 5.0
SURE = 14               # the characters at a line's end that decide how the line stands (a number's worth)
ZONE_CHARS = 70          # how much of a zone line is read from its end: "Zone: Root Pos: " and three numbers of up to 17 characters
LONG_CHARS = 90          # ... and of the "Radius:" and "CamPos" lines

_M = r"-?\d+\.\d{2}m"
_KM = r"-?\d+\.\d{4}km"
_N = rf"(?:{_M}|{_KM})"
_SIX = r"-?\d+\.\d{6}"
_W = r"[^ ]"             # any character: the letters of a line are not read, only counted
_S = r"[ ?]"             # between two numbers: a space, or a space with something of the picture showing in it
# What stands before the numbers is part of the check: the word before them, then one space.
# A minus sign washed out by something bright behind it leaves two spaces there, and the
# number that follows is then not taken for a positive one. Between two numbers there is one
# place for the space, so a lost sign there gives itself away the same way.
RE_ZONE = re.compile(rf"{_W}{{4}} ({_N}{_S}{_N}{_S}{_N})$")                               # "Pos: N N N"
RE_ROOT_WORDS = re.compile(rf"(?:^|{_S}){_W}{{5}}{_S}{_W}{{4}}{_S}{_W}{{4}}{_S}$")                # "Zone: Root Pos: "
RE_CAM = re.compile(rf"{_W}{{5}} ({_SIX}){_S}({_SIX}){_S}({_SIX})$")                          # "... Zone: N N N": the one line that ends in three such numbers
RE_RADIUS = re.compile(rf"{_W}{{7}} ({_SIX}){_S}{_W}{{18}}{_S}({_SIX}){_S}{_W}{{8}}{_S}({_SIX})$")  # "Radius: N ElevationUnderCam: N Altitude N"
RE_LAST = re.compile(rf"(?:^|{_S})(?:{_N}|{_SIX})$")
# Grass, leaves or a hologram behind a space can look enough like a character to be read as
# one ("km7267.7870km" on a real screen), only less well than a real one. So a line is also
# tried with everything that matched its shape less well than this taken for "something
# there". A real character caught by it breaks its number, which then fits no pattern.
WEAK = (0.0, 0.55, 0.65)


def _templates() -> tuple[list, list]:
    """The shapes by half-pixel start: [(character, 96 numbers of length one), ...] twice."""
    out: tuple[list, list] = ([], [])
    for (ch, phase), hexed in sorted(SHAPES.items()):
        vals = [float(b) for b in bytes.fromhex(hexed)]
        size = sum(v * v for v in vals) ** 0.5 or 1.0
        out[phase].append((ch, [v / size for v in vals]))
    return out


TEMPLATES = _templates()


def darkest(pixels: bytes, w: int, h: int) -> bytes | None:
    """A capture (BGRA, as mss hands it over) as one byte a pixel: the darkest of its three
    colours. None without Pillow."""
    try:
        from PIL import Image, ImageChops  # type: ignore
    except Exception:  # noqa: BLE001
        return None
    r, g, b = Image.frombuffer("RGB", (w, h), pixels, "raw", "BGRX", 0, 1).split()
    return ImageChops.darker(ImageChops.darker(r, g), b).tobytes()


def _read(g: bytes, w: int, h: int, base: int, right: int, count: int, start: int, dy: int, only_last: int = 0) -> tuple[str, list[float]] | None:
    """`count` characters ending at `right` on this baseline, the line taken to start on a
    whole (`start` 0) or half (1) pixel and to stand `dy` px lower: (text, how well each
    character matched; 0 for a space). `only_last`: just that many at the end."""
    top = base - 9 + dy
    if top < 0 or top + ROWS > h:
        return None
    x2 = 2 * right - 15 * count - start       # where the first character starts, in half pixels
    x2 -= x2 % 2
    x2 += start
    text: list[str] = []
    scores: list[float] = []
    for j in range(count - only_last if only_last else 0, count):
        at = x2 + 15 * j
        x0 = at // 2 + 1
        if x0 < 0 or x0 + COLS > w:
            text.append(" ")
            scores.append(0.0)
            continue
        cell: list[int] = []
        for row in range(top, top + ROWS):
            cell.extend(g[row * w + x0:row * w + x0 + COLS])
        behind = sorted(cell)[len(cell) // 2]              # what is behind the character: the cell's middle value
        cell = [v - behind if v > behind else 0 for v in cell]
        # A space: nothing in the cell stands out from what is behind it, under a bright sky either.
        if max(cell) < max(30.0, 0.45 * (255.0 - behind)):
            text.append(" ")
            scores.append(0.0)
            continue
        size = sum(map(mul, cell, cell)) ** 0.5
        best, ch = max((sum(map(mul, cell, shape)), c) for c, shape in TEMPLATES[at & 1])
        # Something is there that is none of the fourteen: a letter, or part of the picture
        # behind a space (a branch, a hologram). "?": no character of a number, no space.
        text.append(ch if best / size >= UNSURE else "?")
        scores.append(best / size)
    return "".join(text), scores


def read_line(g: bytes, w: int, h: int, base: int, right: int, count: int, sheet=None) -> tuple[str, list[float]] | None:
    """The last `count` characters of the line on this baseline. How the line stands (which
    half pixel it starts on, a pixel higher or lower) is decided on its last SURE
    characters, which on every line read here are a number. `sheet`: read with the black of
    the characters too (glyphshadow.Sheet)."""
    def read(*a, **k):
        return sheet.read(*a, **k) if sheet else _read(g, w, h, *a, **k)

    best = None
    for start in (0, 1):
        for dy in (0, -1, 1):
            got = read(base, right, count, start, dy, only_last=SURE)
            if not got:
                continue
            hit = [s for s in got[1] if s]
            if len(hit) < 4:
                continue
            mean = sum(hit) / len(hit)
            if best is None or mean > best[0]:
                best = (mean, start, dy, got)
    if best is None:
        return None
    if count <= SURE:
        return best[3]
    return read(base, right, count, best[1], best[2])


def _baselines(g: bytes, w: int, h: int, right: int) -> list[int]:
    """Where lines of white text may stand: the rows where something bright near the right
    edge ends (a line's last characters have nothing below the baseline), and the places
    of the first zone lines whatever is behind them."""
    lo = max(0, right - 75)
    lit = [max(g[y * w + lo:y * w + right + 1]) >= BRIGHT for y in range(h)]
    found = [y for y in range(9, h - 3) if lit[y] and not lit[y + 1]]
    for base in range(FIRST_ZONE, FIRST_ZONE + 8 * LINE, LINE):
        if base < h - 3 and not any(abs(base - y) <= 1 for y in found):
            found.append(base)
    return sorted(found)


def _fit(pattern: re.Pattern, text: str, scores: list[float]) -> tuple[re.Match, str] | None:
    """The line against a pattern, as read and then with its weak characters set aside:
    (the match, the text it was found in)."""
    for least in WEAK:
        tried = "".join("?" if c not in " ?" and v < least else c for c, v in zip(text, scores)) if least else text
        m = pattern.search(tried)
        if m and _sure(tried, scores, m, MIN_SCORE):
            return m, tried
    return None


def _weak_set_aside(text: str, scores: list[float]) -> str:
    """The line with every character matched less well than WEAK's top level taken for
    "something there" (0.12.2: a bright canopy behind the space between "Root" and "Pos:"
    turned it into an "m", so the Root line was not known for what it is)."""
    return "".join("?" if c not in " ?" and v < WEAK[-1] else c for c, v in zip(text, scores))


def _sure(text: str, scores: list[float], m: re.Match, least: float) -> bool:
    """Every character of the numbers a line's pattern found matched its shape this well."""
    return all(scores[i] >= least for g in range(1, (m.lastindex or 0) + 1) for i in range(m.start(g), m.end(g)) if text[i] not in " ?")


SAME_HEIGHT_M = 1.0          # the two lines are written in the same picture: only rounding differs
BODY_M = (50_000.0, 30_000_000.0)      # from the middle of a body to somebody at it


def metres(triple: str) -> tuple[float, ...]:
    """Three numbers as the block writes them ("12.7409km -3.16m ...") in metres."""
    return tuple(float(n[:-2]) * 1000.0 if n.endswith("km") else float(n[:-1]) for n in triple.split(" "))


# What went wrong when the numbers were to be read by the black as well (0.63.1): shown under
# "Test screen reading" and in the log, since nothing else tells it from a screen that is hard to read.
TROUBLE: dict = {"why": None}


def _trouble(e: BaseException) -> None:
    why = f"{type(e).__name__}: {e}"[:200]
    if why != TROUBLE["why"]:
        log.warning("reading the numbers by their black failed (%s)", why)
    TROUBLE["why"] = why


def _sheet(g: bytes | None, w: int, h: int):
    """The picture for reading with the characters' black too, or None without numpy."""
    try:
        from .glyphshadow import Sheet
        return Sheet(g, w, h) if g and len(g) >= w * h else None
    except Exception as e:  # noqa: BLE001
        _trouble(e)
        return None


def _in_space(found: dict) -> bool:
    """The "Radius:" line puts the player far from the nearest planet: no planet's line to look for."""
    try:
        return bool(found["radius"]) and float(found["radius"][2]) > 2 * float(found["radius"][0])
    except ValueError:
        return False


LEVELS = 1.8             # how much darker the middle tones are made (levels)


def levels(g: bytes) -> bytes | None:
    """The picture with its darkest at 0, its brightest at 255 and the middle darkened (0.63.1). The shapes
    are held against the game's own colours; a game or screen set brighter, paler or dimmer shows others."""
    some = sorted(g[::7])
    lo, hi = some[len(some) // 500], some[-1 - len(some) // 1000]
    if hi - lo < 60:
        return None
    return bytes(g).translate(bytes(round(255 * max(0.0, min(1.0, (v - lo) / (hi - lo))) ** LEVELS) for v in range(256)))


def read_numbers(g: bytes | None, w: int, h: int, edge: int = EDGE) -> dict | None:
    """The numbers of the debug block (_numbers): by the white of the characters, and where that
    is not enough, in front of something bright, by their black as well (0.63.0)."""
    found = _numbers(g, w, h, edge)
    if found and found["system"] and ((found["planet"] and found["radius"]) or _in_space(found)):
        return found
    sheet = _sheet(g, w, h)
    try:
        more = _numbers(g, w, h, edge, sheet) if sheet else None
    except Exception as e:  # noqa: BLE001  (what the white gave still stands)
        _trouble(e)
        more = None
    if not more or not found:
        return more or found
    if more["system"] and found["system"]:
        pass
    elif found["system"] and not found["planet"] and abs(metres(found["system"])[2] - metres(more["planet"])[2]) <= CAM_SLACK_M:
        return {**more, "system": found["system"]}
    else:
        return found if found["system"] or not more["system"] else more
    return more if more["planet"] and (more["radius"] or not found["planet"]) else found


def _numbers(g: bytes | None, w: int, h: int, edge: int = EDGE, sheet=None) -> dict | None:
    """The numbers of the debug block in the top-right corner of a window, or None when
    they are not there to be read this way. `g`: the corner as `darkest` gives it, its
    right and top edges being the window's. `edge`: how far from the right edge the lines
    end (a window's frame can cover some of it, see screen.numbers_in).

    {"system": the three numbers of the SolarSystem line as text ("6468834.6490km ..."),
               which the Root line under it repeats, or None (0.63.3: those two lines are
               covered, and "planet" is then the camera's line, see _by_camera),
     "planet": the three of the planet's or moon's zone line, or None: the zone line
               above that the camera's line confirms, or with no camera's line on the
               screen the one whose distance from the middle the "Radius:" line confirms, or with
               neither the one that lies as high as the SolarSystem line (_same_height),
     "cam":    the three of the "CamPos Planet Zone:" line (metres, no unit), or None,
     "radius": the three of the "Radius:" line, or None}
    """
    if not g or w < 500 or h < FIRST_ZONE + 2 * LINE or len(g) < w * h:
        return None
    right = w - edge
    # Every line that ends like a zone line: (baseline, the text its pattern was found in, the text as read, the match)
    lines: list[tuple[int, str, str, re.Match | None, list[float]]] = []
    cam = radius = None
    for base in (sheet.baselines(right) if sheet else _baselines(g, w, h, right)):
        end = read_line(g, w, h, base, right, SURE, sheet)
        fit = _fit(RE_LAST, *end) if end else None
        if not fit:
            continue
        if fit[1].endswith("m"):
            got = read_line(g, w, h, base, right, ZONE_CHARS, sheet)
            if got:
                fit = _fit(RE_ZONE, *got)
                lines.append((base, fit[1] if fit else got[0], got[0], fit[0] if fit else None, got[1]))
            continue
        got = read_line(g, w, h, base, right, LONG_CHARS, sheet)
        if not got:
            continue
        fit = _fit(RE_CAM, *got)
        if fit and not cam:
            cam = list(fit[0].groups())
        fit = _fit(RE_RADIUS, *got)
        if fit and not radius:
            radius = list(fit[0].groups())
    # The SolarSystem line and the Root line under it: the lowest two lines one line apart
    # that carry the same numbers, the lower one with "Zone: Root Pos:" before them. One of
    # the two must be whole. The other must show the same character in the places of the
    # numbers; what it shows in the spaces between them does not
    # count (a hologram behind the Root line turned one into a character on a real screen).
    system = None
    used: tuple[int, int] = (-1, -1)
    for i in range(len(lines) - 1, 0, -1):
        upper, lower = lines[i - 1], lines[i]
        if abs(lower[0] - upper[0] - LINE) > 1:
            continue
        for whole, other in ((upper, lower), (lower, upper)):
            m = whole[3]
            if not m:
                continue
            at = [k for k in range(m.start(1), m.end(1)) if whole[1][k] not in " ?"]
            # Where the two differ, the other line's character must be one it was unsure of
            # and the whole line's one it was sure of, and that in no more than OFF places
            # (0.11.2: a HUD plate stood over a member's Root line on every look and turned
            # a "." of it into an "m").
            off = [k for k in at if other[2][k] != whole[1][k]]
            if (len(off) <= OFF and all(other[4][k] < OFF_BELOW and whole[4][k] >= OFF_SURE for k in off)
                    and any(RE_ROOT_WORDS.search(x[:m.start(1)]) for x in (lower[1], lower[2], _weak_set_aside(lower[2], lower[4])))):
                system, used = m.group(1).replace("?", " "), (i - 1, i)
                break
        if system:
            break
    if not system:
        # The game's mission text lies over those two (0.63.3): the two lowest lines say where on the
        # planet all the same, and each other right.
        planet = _by_camera(cam, radius, [m.group(1).replace("?", " ") for _, _, _, m, _ in lines if m])
        return {"system": None, "planet": planet, "cam": cam, "radius": radius} if planet else None
    # The planet's line: a whole zone line above them that says what the camera's line says.
    planet = None
    if cam:
        spot = tuple(float(x) for x in cam)
        for _, _, _, m, _ in lines[:used[0]]:
            triple = m.group(1).replace("?", " ") if m else None
            if triple and max(abs(a - b) for a, b in zip(metres(triple), spot)) <= CAM_SLACK_M:
                planet = triple
    elif radius:
        # No camera's line on this screen (0.30.1): the zone line whose distance from the
        # middle is what the "Radius:" line adds up to. Only a line in the body's own frame
        # lies that far out; an object container's or a ship's are a few hundred metres.
        try:
            out = sum(float(x) for x in radius)
        except ValueError:
            out = 0.0
        for _, _, _, m, _ in lines[:used[0]]:
            triple = m.group(1).replace("?", " ") if m else None
            try:
                dist = sum(v * v for v in metres(triple)) ** 0.5 if triple else None
            except ValueError:
                dist = None
            if dist and out > 1000 and abs(dist - out) <= RADIUS_SLACK_M:
                planet = triple
    confirmed = bool(planet)
    if not planet:
        planet = _same_height(system, [m.group(1).replace("?", " ") for _, _, _, m, _ in lines[:used[0]] if m])
    return {"system": system, "planet": planet, "cam": cam if confirmed else None, "radius": radius}


def _by_camera(cam: list[str] | None, radius: list[str] | None, zones: list[str]) -> str | None:
    """The planet's or moon's line as the camera's line gives it, where the "Radius:" line adds up to the
    same distance from the middle (0.63.3). The camera is the player's eyes, or a ship's length behind: one
    of `zones` that says the same is the player's own place, and wins."""
    if not cam or not radius:
        return None
    try:
        spot = [float(x) for x in cam]
        out = sum(float(x) for x in radius)
    except ValueError:
        return None
    dist = sum(v * v for v in spot) ** 0.5
    if not BODY_M[0] <= dist <= BODY_M[1] or abs(dist - out) > RADIUS_SLACK_M:
        return None
    own = {z for z in zones if max(abs(a - b) for a, b in zip(metres(z), spot)) <= CAM_SLACK_M}
    return own.pop() if len(own) == 1 else " ".join(f"{v / 1000:.4f}km" for v in spot)


def _same_height(system: str, above: list[str]) -> str | None:
    """The planet's or moon's line when neither the camera's line nor the "Radius:" line can be read
    (0.63.1: in a ship the game's own markers lie over those two). Every planet and moon stands
    upright in its system's plane, so the third number is the same on its line and on the
    SolarSystem line, to the last decimal on every screen we have. A ship or an object container
    has its own middle and its own way up, and is a few kilometres large at most."""
    try:
        z = metres(system)[2]
        fits = {t for t in above if abs(metres(t)[2] - z) <= SAME_HEIGHT_M and BODY_M[0] <= sum(v * v for v in metres(t)) ** 0.5 <= BODY_M[1]}
    except ValueError:
        return None
    return fits.pop() if len(fits) == 1 else None
