"""The characters of the `r_displayinfo` numbers read by their black shadow as well as their white.

glyphs.py looks for what is brighter than the picture behind it. On snow, in cloud or in front of
a white wall nothing is, and until 0.63.0 no number was read there: the player had to turn
towards something dark. But the game draws every character twice, in black one pixel down and to
the right and then in white over that (serverline.py found it on the server's line), so on white
the black is there to be read. Here a character is compared with what both would look like on what
is behind it: on a dark picture the white decides, on a bright one the black.

Only the matching of single characters is done here. What the lines must look like, and that two
of them must say the same thing before a number is believed, is the same as ever
(glyphs.read_numbers). It is asked only when the white alone gave nothing, so a screen that was
read before is read exactly as before.

Tried on a real screen with a white wall behind the text, on the other real screens in tests/data,
and on drawn text over pictures of every brightness. Needs numpy; without it nothing is read here.
"""

from __future__ import annotations

from .glyphdata import SHAPES

ROWS, COLS = 12, 8       # as in glyphs.py: 9 px above the baseline to 2 below
FAINT = 0.1              # what is left of the picture behind the screens the shapes were made from
FLAT = 60.0              # the length of a cell's pixels less their average: below this there is nothing in it
ALIKE = 0.45             # below this a cell is no character of a number
STRENGTH = (0.6, 1.5)    # how strongly a character stands out, 1.0: as the game draws it
LINE_END = 0.5           # how well a line's last three characters match, on average, where a line stands

_made: tuple | None = None


def _shapes(np) -> tuple:
    """(the characters, for both half-pixel starts: how much of each pixel is white, and how much is black)."""
    global _made
    if _made is None:
        chars = sorted({ch for ch, _ in SHAPES})
        both = []
        for phase in (0, 1):
            ink = np.stack([np.frombuffer(bytes.fromhex(SHAPES[(c, phase)]), np.uint8) for c in chars]).reshape(-1, ROWS, COLS) / 255.0
            ink = np.where(ink < FAINT, 0.0, ink)
            black = np.zeros_like(ink)
            black[:, 1:, 1:] = ink[:, :-1, :-1]
            both.append((ink.reshape(len(chars), -1), (black * (1.0 - ink)).reshape(len(chars), -1)))
        _made = (chars, both)
    return _made


class Sheet:
    """A corner of the screen (one byte a pixel, glyphs.darkest), with the two questions glyphs.read_numbers asks."""

    def __init__(self, g: bytes, w: int, h: int) -> None:
        import numpy as np
        self.np, self.w, self.h = np, w, h
        self.g = np.frombuffer(g, np.uint8, count=w * h).reshape(h, w).astype(np.float32)

    def _match(self, cells, phase: int) -> tuple:
        """For each cell (n x 96 pixels): (the best character's number, how well it matches; 0 where nothing is there)."""
        np = self.np
        _, both = _shapes(np)
        ink, black = both[phase]
        less = cells - cells.mean(axis=1, keepdims=True)
        size = np.sqrt((less * less).sum(axis=1))
        n = len(cells)
        best, which = np.zeros(n), np.zeros(n, int)
        # What is behind the character is not known: the white pulls the cell's middle value up and
        # the black pulls it down, so three guesses are held against it.
        for behind in np.percentile(cells, (35, 50, 65), axis=1):
            b = behind[:, None, None]
            drawn = ink[None] * (255.0 - b) - black[None] * b
            drawn = drawn - drawn.mean(axis=2, keepdims=True)
            alike = np.einsum("nck,nk->nc", drawn, less)
            own = (drawn * drawn).sum(axis=2) + 1e-6
            strength = alike / own
            fit = alike / (np.sqrt(own) * (size[:, None] + 1e-6))
            fit = np.where((strength > STRENGTH[0]) & (strength < STRENGTH[1]), fit, 0.0)
            at = fit.argmax(axis=1)
            val = fit[np.arange(n), at]
            better = val > best
            best, which = np.where(better, val, best), np.where(better, at, which)
        return which, np.where(size < FLAT, 0.0, best), size

    def read(self, base: int, right: int, count: int, start: int, dy: int, only_last: int = 0) -> tuple[str, list[float]] | None:
        """As glyphs._read: `count` characters ending at `right` on this baseline."""
        np = self.np
        top = base - 9 + dy
        if top < 0 or top + ROWS > self.h:
            return None
        x2 = 2 * right - 15 * count - start
        x2 -= x2 % 2
        x2 += start
        text, scores = [" "] * count, [0.0] * count
        chars = _shapes(np)[0]
        for phase in (0, 1):
            places = [(j, (x2 + 15 * j) // 2 + 1) for j in range(count - only_last if only_last else 0, count) if (x2 + 15 * j) & 1 == phase]
            places = [(j, x) for j, x in places if 0 <= x <= self.w - COLS]
            if not places:
                continue
            cells = np.stack([self.g[top:top + ROWS, x:x + COLS].ravel() for _, x in places])
            which, fit, size = self._match(cells, phase)
            middle = np.median(cells, axis=1)
            # No character of a number, but white or black is there: a letter, or part of the picture ("?").
            marks = ((cells >= 225) & (middle < 200)[:, None]).sum(axis=1) + ((cells <= 40) & (middle > 70)[:, None]).sum(axis=1)
            for k, (j, _) in enumerate(places):
                if fit[k] >= ALIKE:
                    text[j], scores[j] = chars[which[k]], float(fit[k])
                elif size[k] >= FLAT and marks[k] >= 2:
                    text[j], scores[j] = "?", float(fit[k])
        if only_last:
            text, scores = text[count - only_last:], scores[count - only_last:]
        return "".join(text), scores

    def baselines(self, right: int) -> list[int]:
        """Where lines stand: every row is tried for a line's last three characters."""
        np = self.np
        rows = np.arange(9, self.h - 3)
        hit = np.zeros(len(rows))
        for start in (0, 1):
            x2 = 2 * right - 45 - start
            x2 -= x2 % 2
            x2 += start
            fits = []
            for j in range(3):
                at = x2 + 15 * j
                x = at // 2 + 1
                if x < 0 or x + COLS > self.w:
                    return []
                strip = self.g[:, x:x + COLS]
                cells = np.lib.stride_tricks.sliding_window_view(strip, (ROWS, COLS))[:, 0].reshape(-1, ROWS * COLS)
                _, fit, _ = self._match(cells[rows - 9], at & 1)
                fits.append(np.where(fit >= ALIKE, fit, 0.0))
            f = np.stack(fits)
            hit = np.maximum(hit, np.where((f > 0).all(axis=0), f.mean(axis=0), 0.0))
        # Of rows side by side, the best one.
        out: list[int] = []
        for k in np.nonzero(hit > LINE_END)[0]:
            if out and rows[k] - out[-1] <= 2:
                if hit[k] > hit[out[-1] - 9]:
                    out[-1] = int(rows[k])
            else:
                out.append(int(rows[k]))
        return out
