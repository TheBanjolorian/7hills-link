"""The server lines of the `r_displayinfo` debug text: which game server this is, how many
players are on it and on its shard, and how fast it runs.

Star Citizen 5.0 writes them under the zone lines (PTU, 29 Nov 2026):

    Server FPS 8.7 [8.0..9.5] - 114.9ms [104.8..125.7], Hitches: 0
    Server: ptu-use1b-sc-alpha-500-13284307-13189109-game-74, restarts 0, pop. [shard 516, srv 36]

A shard is run by many servers, each with its own part of the space. The game moves a
player between them on the way, with nothing about it in Game.log, and says the number of
the one that runs the space around the player here and nowhere else: "game-74", 36 players
on it, 516 on the whole shard.

These lines are drawn smaller than the zone lines glyphs.py reads, so they have shapes of
their own (serverglyphs.py). What is known about them, measured on lossless screenshots
at 2560 x 1440 (the text has the same size in pixels in any window):

  - a character is 6.6 px wide, so there are five ways one can stand on the pixels;
  - a line starts on a whole pixel, the last one that lets it end 6 px from the window's
    right edge (`edge`, see screen.numbers_in), so its end lies up to four fifths of a
    pixel short of that;
  - the FPS line stands 13 px above the "Server:" line, and how far down the two stand
    depends on how many zone lines there are, so the "Server:" line is looked for;
  - each character is drawn in black one pixel down and to the right, and then in its own
    colour over that. On snow or in front of a white wall the black is all there is to
    see, so a character is compared with what both would look like on what is behind it;
  - the "Server:" line is white. The FPS line's colour follows the figure (orange below
    15, khaki at 16 and at 30 have been seen), so its colour is taken from the picture: from
    the pixels that the letters of "Server FPS" cover whole.

A number is not believed for its digits' shapes alone:

  - "Server:" is known by the fixed words around its numbers, from the line's end:
    "game-N, restarts N, pop. [shard N, srv N]". In the main menu it says "Local" and in
    between two servers "NO AUTHORITY", with no "game-" in either;
  - a character must match its shape, stand out as strongly as the game draws it, and
    match clearly better than the next digit;
  - no server has more players than its shard;
  - the FPS line says the same thing twice, as frames a second and as milliseconds, with
    the lowest and the highest around the first: all four must agree.

Tried on 15 PTU screens, each read with shapes made from the others, and on one from LIVE
5.0 (22 Dec 2026): every number right.
Needs Pillow to take the colours apart; the rest is plain Python, about 30 ms a look.
"""

from __future__ import annotations

import math
from operator import mul

from .serverglyphs import SHAPES

EDGE = 6                 # px between the end of a line and the window's right edge
WIDE = 33                # a character's width in fifths of a pixel (6.6 px): every place here is counted in those
ROWS, COLS, UP = 11, 8, 8   # the part of a character's cell that is compared: from 8 px above the baseline to 2 below
FPS_UP = 13              # the FPS line's baseline, px above the "Server:" line's
FIRST, LAST = 84, 262    # where the "Server:" line's baseline is looked for, px from the top of the window
BRIGHT = 200             # the white text's darkest colour is 230 and up

# Measured on the real screens' true characters, held against shapes made from the others:
# 0.90 to 0.99 on average a screen, the lowest single one 0.34 with something bright behind it.
MIN_WORD = 0.60          # the letters of a word, on average
MIN_DIGIT = 0.55         # each digit ...
MIN_LEAD = 0.03          # ... and this much better than any other digit
STRENGTH = (0.70, 1.45)  # how strongly it stands out, 1.0: as the game draws it. True ones: 0.83 to 1.25

FPS_LONG = (52, 80)      # how many characters the FPS line has (62 to 66 seen)
WHOLE = 0.9              # a pixel this much covered shows the text's own colour
FAINTEST = 60            # what looks like text no brighter than this is none (khaki has 100 more red than blue)

DIGITS = "0123456789"


class _Shape:
    """A character at one of its five places on the pixels: how much of each pixel its own
    colour covers, and how much its black still shows beside it."""

    __slots__ = ("ink", "black", "ii", "bb", "ib", "whole")

    def __init__(self, hexed: str) -> None:
        ink = [int(c, 16) / 15.0 for c in hexed]
        self.ink = ink
        self.black = [(ink[k - COLS - 1] if k >= COLS and k % COLS else 0.0) * (1.0 - v) for k, v in enumerate(ink)]
        self.ii = sum(map(mul, ink, ink))
        self.bb = sum(map(mul, self.black, self.black))
        self.ib = sum(map(mul, ink, self.black))
        self.whole = [k for k, v in enumerate(ink) if v >= WHOLE]


def _load(shapes: dict) -> dict:
    return {key: _Shape(hexed) for key, hexed in shapes.items()}


_SHAPES = _load(SHAPES)


class _Sheet:
    """The picture, as one or more of its colours' parts (one byte a pixel each), the text's
    own colour in the same parts, and what has been cut out of the picture so far."""

    def __init__(self, parts: tuple[bytes, ...], w: int, h: int, colour: tuple[float, ...]) -> None:
        self.parts, self.w, self.h, self.colour = parts, w, h, colour
        self._cells: dict = {}

    def cell(self, x: int, base: int) -> tuple | None:
        """([(the cell's pixels less what is behind them, what is behind them) in each part],
        the length of all those pixels together)."""
        key = (x, base)
        if key not in self._cells:
            self._cells[key] = self._cut(x, base)
        return self._cells[key]

    def _cut(self, x: int, base: int) -> tuple | None:
        top = base - UP
        if x < 0 or x + COLS > self.w or top < 0 or top + ROWS > self.h:
            return None
        out, size2 = [], 0
        for g in self.parts:
            cell: list[int] = []
            for y in range(top, top + ROWS):
                cell.extend(g[y * self.w + x:y * self.w + x + COLS])
            behind = sorted(cell)[len(cell) // 2]      # the cell's middle value
            cell = [v - behind for v in cell]
            size2 += sum(map(mul, cell, cell))
            out.append((cell, behind))
        return (out, math.sqrt(size2)) if size2 > 1 else None

    def match(self, ch: str, at: int, base: int) -> float:
        """How well `ch` stands at `at` (fifths of a pixel) on this baseline: 1.0 exactly."""
        shape = _SHAPES.get((ch, at % 5))
        got = self.cell(at // 5, base)
        if not shape or not got:
            return 0.0
        alike = drawn2 = 0.0
        for (cell, behind), colour in zip(got[0], self.colour):
            # What the character and its black would add to what is behind them.
            ink, black = colour - behind, -float(behind)
            alike += ink * sum(map(mul, cell, shape.ink))
            drawn2 += ink * ink * shape.ii
            if behind > 6:
                alike += black * sum(map(mul, cell, shape.black))
                drawn2 += black * black * shape.bb + 2 * ink * black * shape.ib
        if drawn2 < 1.0 or not STRENGTH[0] <= alike / drawn2 <= STRENGTH[1]:
            return 0.0
        return alike / (got[1] * math.sqrt(drawn2))

    def colour_of(self, text: str, at: int, base: int) -> tuple[float, ...] | None:
        """The colour `text` is drawn in if it stands at `at`: the middle value, in each part,
        of the pixels its characters cover whole."""
        places = []
        for i, ch in enumerate(text):
            x, phase = divmod(at + WIDE * i, 5)
            shape = _SHAPES.get((ch, phase))
            if shape and 0 <= x <= self.w - COLS and UP <= base <= self.h - ROWS + UP:
                places += [(base - UP + k // COLS) * self.w + x + k % COLS for k in shape.whole]
        if len(places) < 20:
            return None
        return tuple(float(sorted(g[p] for p in places)[len(places) // 2]) for g in self.parts)

    def word(self, text: str, at: int, base: int) -> float:
        """How well `text` stands with its first character at `at`: the average of its letters."""
        hits = [self.match(ch, at + WIDE * i, base) for i, ch in enumerate(text) if ch != " "]
        return sum(hits) / len(hits)

    def number(self, at: int, base: int, count: int) -> int | None:
        """The `count` digits from `at` on, or None when one of them is not sure."""
        out = ""
        for i in range(count):
            first, second = sorted(((self.match(d, at + WIDE * i, base), d) for d in DIGITS), reverse=True)[:2]
            if first[0] < MIN_DIGIT or first[0] - second[0] < MIN_LEAD:
                return None
            out += first[1]
        return int(out)


def _longest(tries) -> tuple[float, int]:
    """Of (how well, how many digits), the one that fits best."""
    return max(tries, key=lambda t: t[0])


def _server_line(s: _Sheet, right: int) -> dict | None:
    """The "Server:" line, read from its end: "game-N, restarts N, pop. [shard N, srv N]"."""
    end = 5 * right
    best: tuple | None = None
    for base in range(FIRST, min(LAST, s.h - ROWS + UP)):
        for short in range(5):                             # how many fifths of a pixel short of `right` the line ends
            bracket = end - short - WIDE
            got = s.cell(bracket // 5, base)
            if not got or max(got[0][0][0]) + got[0][0][1] < BRIGHT or s.match("]", bracket, base) < MIN_WORD:
                continue

            def at(k: int, last: int = end - short) -> int:
                """Where the k-th character from the line's end stands."""
                return last - WIDE * k

            srv_fit, srv = _longest((s.word("srv", at(5 + n), base), n) for n in (1, 2, 3))
            if srv_fit < MIN_WORD:
                continue
            shard_fit, shard = _longest((s.word("[shard", at(14 + srv + n), base), n) for n in (1, 2, 3, 4))
            if shard_fit < MIN_WORD:
                continue
            both = srv + shard
            restarts_fit, restarts = _longest((s.word("restarts", at(30 + both + n), base), n) for n in (1, 2, 3))
            if restarts_fit < MIN_WORD:
                continue
            fit = srv_fit * 3 + shard_fit * 6 + restarts_fit * 8
            if best is None or fit > best[0]:
                best = (fit, base, short, srv, shard, restarts)
    if best is None:
        return None
    _, base, short, srv, shard, restarts = best

    def at(k: int) -> int:
        return end - short - WIDE * k

    on_server = s.number(at(1 + srv), base, srv)
    on_shard = s.number(at(7 + srv + shard), base, shard)
    if on_server is None or on_shard is None or on_server > on_shard:
        return None
    name_end = 32 + srv + shard + restarts                 # the characters from the server's name to the line's end
    fit, digits = _longest((s.word("game-", at(name_end + n + 5), base), n) for n in (1, 2, 3, 4, 5))
    if fit >= MIN_WORD:
        number = s.number(at(name_end + digits), base, digits)
        if number is None:
            return None
    elif s.word("NO AUTHORITY", at(name_end + 12), base) >= MIN_WORD:
        number = None
    else:
        return None                                        # the main menu's "Local", or a name that cannot be read
    return {"base": base, "n": number, "shard": on_shard, "srv": on_server}


def _fps_line(parts: tuple[bytes, ...], w: int, h: int, right: int, base: int) -> float | None:
    """The FPS line on this baseline: "Server FPS N.N [N.N..N.N] - N.Nms [...". Its colour is
    not known beforehand, so every place the line can start at is tried with the colour the
    letters of "Server FPS" would have there."""
    best: tuple | None = None
    for start in sorted({(5 * right - WIDE * n) // 5 * 5 for n in range(*FPS_LONG)}):
        s = _Sheet(parts, w, h, ())
        colour = s.colour_of("Server FPS", start, base)
        if not colour or max(colour) < FAINTEST:
            continue
        s.colour = colour
        fit = s.word("Server FPS", start, base)
        if fit >= MIN_WORD and (best is None or fit > best[0]):
            best = (fit, start, s)
    if best is None:
        return None
    _, start, s = best

    def number(j: int, after: str) -> tuple[float, int] | None:
        """The number with one decimal from character `j` on, with `after` behind it: (it, where the next begins)."""
        fit, whole = _longest((s.word(". " + after, start + WIDE * (j + n), base), n) for n in (1, 2, 3, 4))
        if fit < MIN_WORD:
            return None
        big, tenths = s.number(start + WIDE * j, base, whole), s.number(start + WIDE * (j + whole + 1), base, 1)
        return None if big is None or tenths is None else (big + tenths / 10.0, j + whole + 2 + len(after))

    j = 11
    said: list[float] = []
    for after in (" [", "..", "] - ", "ms ["):
        got = number(j, after)
        if not got:
            return None
        said.append(got[0])
        j = got[1]
    fps, low, high, ms = said
    if ms <= 0 or not low - 0.11 <= fps <= high + 0.11:
        return None
    return fps if abs(1000.0 / ms - fps) <= 0.08 + 60.0 / (ms * ms) else None


def read(pixels: bytes, w: int, h: int, edge: int = EDGE) -> dict | None:
    """The server lines in the top-right corner of a window (BGRA, as mss hands it over; its
    right and top edges being the window's), or None when they are not there to be read.

    {"n":     the server's number, None while the game says "NO AUTHORITY",
     "shard": players on the shard, "srv": players on the server,
     "fps":   the server's frames a second, None when that line could not be read}
    """
    if w < 700 or h < FIRST + ROWS or len(pixels) < 4 * w * h:
        return None
    try:
        from PIL import Image, ImageChops  # type: ignore
    except Exception:  # noqa: BLE001
        return None
    r, g, b = Image.frombuffer("RGB", (w, h), pixels, "raw", "BGRX", 0, 1).split()
    right = w - edge
    # White is as bright in the darkest of a pixel's three colours as in the others, and a sky is not.
    dark = ImageChops.darker(ImageChops.darker(r, g), b)
    line = _server_line(_Sheet((dark.tobytes(),), w, h, (255.0,)), right)
    if not line:
        return None
    # Orange and khaki have more red than blue, and most of what stands behind the text (sky, snow,
    # metal, a ship's white name) has not: in that difference the line stands alone on black. A
    # line in another colour, or in front of sand, is looked for in all three colours.
    base = line.pop("base") - FPS_UP
    warm = (ImageChops.subtract(r, b).tobytes(),)
    line["fps"] = _fps_line(warm, w, h, right, base)
    if line["fps"] is None:
        line["fps"] = _fps_line((r.tobytes(), g.tobytes(), b.tobytes()), w, h, right, base)
    return line
