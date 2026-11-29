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
  - a line ends 6 px from the window's right edge; one with an odd number of characters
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
    zone line counts as the planet's only when the "CamPos" line agrees with it;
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
"""

from __future__ import annotations

import re
from operator import mul

from .glyphdata import SHAPES

EDGE = 6                 # px between the end of a line and the window's right edge
ROWS, COLS = 12, 8       # the part of a character's cell that is compared: 9 px above the baseline to 2 below
FIRST_ZONE = 40          # baseline of the first zone line, px from the top of the window
LINE = 13                # px from one zone line to the next
BRIGHT = 200             # darkest colour of the white text is 230 and up; a sky's or a nebula's 60 to 120
# How well a character of a number must match its shape (1.0: exactly). Measured on fifteen
# screens: right readings 0.82 and up on a dark picture, down to 0.56 with cloud behind them.
MIN_SCORE = 0.50         # ... on a zone line, which a second line must confirm
MIN_SCORE_ALONE = 0.80   # ... on the "Radius:" and "CamPos" lines, which stand alone (0.85 and up there)
CAM_SLACK_M = 100.0      # how far the camera's line may lie from the planet's zone line (position.py uses the same)
SURE = 14                # the characters at a line's end that decide how the line stands (a number's worth)
ZONE_CHARS = 70          # how much of a zone line is read from its end: "Zone: Root Pos: " and three numbers of up to 17 characters
LONG_CHARS = 90          # ... and of the "Radius:" and "CamPos" lines

_M = r"-?\d+\.\d{2}m"
_KM = r"-?\d+\.\d{4}km"
_N = rf"(?:{_M}|{_KM})"
_SIX = r"-?\d+\.\d{6}"
_W = r"[^ ]"             # any character: the letters of a line are not read, only counted
# What stands before the numbers is part of the check: one space, the word before it, one
# space. A minus sign washed out by something bright behind it leaves two spaces there, and
# the number that follows is then not taken for a positive one.
RE_ZONE = re.compile(rf"(?:^| ){_W}{{4}} ({_N} {_N} {_N})$")                           # "Pos: N N N"
RE_ROOT = re.compile(rf"(?:^| ){_W}{{5}} {_W}{{4}} {_W}{{4}} ({_N} {_N} {_N})$")           # "Zone: Root Pos: N N N"
RE_CAM = re.compile(rf"(?:^| ){_W}{{6}} {_W}{{6}} {_W}{{5}} ({_SIX}) ({_SIX}) ({_SIX})$")  # "CamPos Planet Zone: N N N"
RE_RADIUS = re.compile(rf"(?:^| ){_W}{{7}} ({_SIX}) {_W}{{18}} ({_SIX}) {_W}{{8}} ({_SIX})$")  # "Radius: N ElevationUnderCam: N Altitude N"
RE_LAST = re.compile(rf"(?:^| )(?:{_N}|{_SIX})$")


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
        text.append(ch)
        scores.append(best / size)
    return "".join(text), scores


def read_line(g: bytes, w: int, h: int, base: int, right: int, count: int) -> tuple[str, list[float]] | None:
    """The last `count` characters of the line on this baseline. How the line stands (which
    half pixel it starts on, a pixel higher or lower) is decided on its last SURE
    characters, which on every line read here are a number."""
    best = None
    for start in (0, 1):
        for dy in (0, -1, 1):
            got = _read(g, w, h, base, right, count, start, dy, only_last=SURE)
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
    return _read(g, w, h, base, right, count, best[1], best[2])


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


def _sure(scores: list[float], m: re.Match, least: float) -> bool:
    """Every character of the numbers a line's pattern found matched its shape this well."""
    return all(min(s for s in scores[m.start(i):m.end(i)] if s) >= least for i in range(1, (m.lastindex or 0) + 1))


def metres(triple: str) -> tuple[float, ...]:
    """Three numbers as the block writes them ("12.7409km -3.16m ...") in metres."""
    return tuple(float(n[:-2]) * 1000.0 if n.endswith("km") else float(n[:-1]) for n in triple.split(" "))


def read_numbers(g: bytes | None, w: int, h: int) -> dict | None:
    """The numbers of the debug block in the top-right corner of a window, or None when
    they are not there to be read this way. `g`: the corner as `darkest` gives it, its
    right and top edges being the window's.

    {"system": the three numbers of the SolarSystem line as text ("6468834.6490km ..."),
               which the Root line under it repeats,
     "planet": the three of the planet's or moon's zone line, or None: the zone line
               above that the camera's line confirms,
     "cam":    the three of the "CamPos Planet Zone:" line (metres, no unit), or None,
     "radius": the three of the "Radius:" line, or None}
    """
    if not g or w < 500 or h < FIRST_ZONE + 2 * LINE or len(g) < w * h:
        return None
    right = w - EDGE
    zones: list[tuple[int, str, bool]] = []          # (baseline, the three numbers, it has the Root line's shape)
    cam = radius = None
    for base in _baselines(g, w, h, right):
        end = read_line(g, w, h, base, right, SURE)
        if not end or not RE_LAST.search(end[0]):
            continue
        if end[0].endswith("m"):
            got = read_line(g, w, h, base, right, ZONE_CHARS)
            m = RE_ZONE.search(got[0]) if got else None
            if m and _sure(got[1], m, MIN_SCORE):
                zones.append((base, m.group(1), bool(RE_ROOT.search(got[0]))))
            continue
        got = read_line(g, w, h, base, right, LONG_CHARS)
        if not got:
            continue
        m = RE_CAM.search(got[0])
        if m and not cam and _sure(got[1], m, MIN_SCORE_ALONE):
            cam = list(m.groups())
        m = RE_RADIUS.search(got[0])
        if m and not radius and _sure(got[1], m, MIN_SCORE_ALONE):
            radius = list(m.groups())
    # The SolarSystem line and the Root line under it: the lowest two zone lines one line
    # apart that carry the same numbers, the lower one shaped "Zone: Root Pos: ...".
    pair = None
    for i in range(len(zones) - 1, 0, -1):
        if abs(zones[i][0] - zones[i - 1][0] - LINE) <= 1 and zones[i][1] == zones[i - 1][1] and zones[i][2]:
            pair = i - 1
            break
    if pair is None:
        return None
    # The planet's line: a zone line above them that says what the camera's line says.
    planet = None
    if cam:
        spot = tuple(float(x) for x in cam)
        for _, triple, _ in zones[:pair]:
            if max(abs(a - b) for a, b in zip(metres(triple), spot)) <= CAM_SLACK_M:
                planet = triple
    return {"system": zones[pair][1], "planet": planet, "cam": cam if planet else None, "radius": radius}
