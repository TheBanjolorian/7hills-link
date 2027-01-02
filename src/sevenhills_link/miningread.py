"""The mining scanner off the screen, for Edge's Mining tab (0.34.0, decided 2026-12-14/15).

Two things are read, with the same Windows OCR as the debug text (screen.py), on this PC:

- The RS number. After a radar ping each find gets a number by a small orange pin just above
  the crosshair, e.g. "25,620": the rock's signature times the number of rocks (6 × Iron 4 270).
  Read from a band round the crosshair. A number counts when it is one of the signatures the page
  hands over (edge_mining) times 1 to MAX_ROCKS, and when two looks within CONFIRM_S read the same.
  Since 0.64.0 a look that reads nothing between them no longer starts it over, and the band is
  read in several ways (RS_WAYS): the one that last gave a number, and one of the others.
- The scan panel, once you aim at one rock: its mass, resistance, instability and what it is made
  of ("Iron 11.63%"). Read from the whole game window, less often. The game's own words (Mass,
  Resistance, Instability, Composition) and StarStrings' short ones (Mass:, Res:, Inst:, Comp.)
  both work: only the start of each word is looked for. It counts when two looks agree.

Only while the Mining tab on the Edge page asks (edge_mining, about once a second), only while
the game shows: in front, or behind a window that lies somewhere else (Cockpit, say). While the
game says you are in another operator mode than scanning or mining it looks less often. Nothing is sent anywhere: the result goes to the page in Link's own
window, and no picture is kept.

`7HillsLink.exe --rs-test picture.png` reads a saved screenshot the same way (check_picture).
"""

from __future__ import annotations

import json
import re
import threading
import time

from .log import log

ASK_KEEP_S = 4.0         # the page stopped asking this long ago: stop looking
RS_EVERY_S = 1.0
PANEL_EVERY_S = 2.5
OTHER_MODE_EVERY_S = 3.0  # in another operator mode than scanning or mining: a ping can still show a number
CONFIRM_S = 8.0          # two looks this far apart may still confirm each other
# How the band is read: (enlarged how many times, prepared how; see screen._enlarge).
RS_WAYS = [(2, "none"), (2, "warm_inv"), (2, "white_inv"), (2, "soft_inv")]
KEEP_RESULT_S = 30.0     # a reading older than this is dropped
MAX_ROCKS = 12
# The band the RS number is looked for in, as parts of the game window (left, top, right, bottom).
# The number sat 34 % down on a 2560 × 1440 screen (2026-12-15), 39 % in Spooner's notes.
RS_BAND = (0.30, 0.20, 0.70, 0.52)

RE_NUMBER = re.compile(r"(?<![\d.,])(\d{1,3}(?:[,  .]\d{3})+|\d{3,7})(?![\d%])")
RE_PCT = re.compile(r"(\d{1,3}(?:[.,]\d{1,2})?)\s*%")
RE_COMP = re.compile(r"^([A-Za-z][A-Za-z' ]{1,28}?)(?:\s*\((?:ore|raw|rs\s*\d+)\))*\s*[:\-|]?\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*%", re.I)
RE_QUALITY = re.compile(r"%\D{0,6}(\d{1,4})\b")
WORDS_NOT_ORE = ("mass", "res", "inst", "comp", "type", "scan", "charge", "window", "power", "laser", "throttle",
                 "optimal", "cargo", "range", "thrust", "vel", "results", "extract", "clustering", "inert mat lvl")


def _num(s: str) -> float | None:
    t = re.sub(r"[,  ]", "", s)
    if t.count(".") > 1 or (t.count(".") == 1 and len(t.split(".")[1]) == 3):
        t = t.replace(".", "")      # 25.620 written with a point for the thousands
    try:
        return float(t)
    except ValueError:
        return None


def rs_values(text: str | None, signatures: list[int] | None) -> list[int]:
    """The numbers in a read band that can be an RS number: a signature × 1..MAX_ROCKS. Without
    signatures, any whole number from 1 000 to 200 000. Best first: the ones nearest the middle
    lines of the band come first in the text, so the order is kept."""
    out: list[int] = []
    sigs = [s for s in (signatures or []) if isinstance(s, (int, float)) and s > 0]
    for m in RE_NUMBER.finditer(text or ""):
        v = _num(m.group(1))
        if v is None or v != int(v):
            continue
        v = int(v)
        if sigs:
            ok = any(1 <= round(v / s) <= MAX_ROCKS and abs(round(v / s) * s - v) < 0.5 for s in sigs)
        else:
            ok = 1000 <= v <= 200000
        if ok and v not in out:
            out.append(v)
    return out


def _after(line: str, word: str) -> float | None:
    i = line.lower().find(word)
    if i < 0:
        return None
    m = RE_NUMBER.search(line[i + len(word):]) or re.search(r"(\d+(?:[.,]\d+)?)", line[i + len(word):])
    return _num(m.group(1)) if m else None


def read_panel(text: str | None) -> dict | None:
    """The scan panel in read text: {mass, resistance, instability, composition: [{name, pct, quality}]},
    or None when no mass and no composition line is there."""
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    mass = res = inst = None
    comp: list[dict] = []
    for line in lines:
        low = line.lower()
        if mass is None and low.startswith("mass"):
            mass = _after(line, "mass")
            continue
        if res is None and low.startswith("res"):
            m = RE_PCT.search(line)
            res = _num(m.group(1)) if m else None
            continue
        if inst is None and low.startswith("inst") and not low.startswith("instability window"):
            m = re.search(r"(\d+(?:[.,]\d+)?)", line)
            inst = _num(m.group(1)) if m else None
            continue
        m = RE_COMP.match(line)
        if m:
            name = re.sub(r"\s+", " ", m.group(1)).strip().title()
            if any(name.lower().startswith(w) for w in WORDS_NOT_ORE) or len(name) < 3:
                continue
            pct = _num(m.group(2).replace(",", "."))
            if pct is None or not 0 < pct <= 100:
                continue
            q = RE_QUALITY.search(line[m.end() - 1:])
            quality = int(q.group(1)) if q and 0 <= int(q.group(1)) <= 1000 else None
            comp.append({"name": name, "pct": pct, "quality": quality})
    if mass is None and not comp:
        return None
    if mass is not None and not 1 <= mass <= 10_000_000:
        mass = None
    return {"mass": mass, "resistance": res, "instability": inst, "composition": comp[:6]}


def operator_mode(frame) -> str | None:
    """The operator mode in a raw telemetry frame (5.0 builds that send it), lower case, or None."""
    stack = [frame]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("operator_mode", "operatorMode") and isinstance(v, (str, int)):
                    return str(v).lower().replace("operator_mode_", "")
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(x, list):
            stack.extend(x[:20])
    return None


def band(rect: tuple[int, int, int, int], part: tuple[float, float, float, float] = RS_BAND) -> tuple[int, int, int, int]:
    l, t, r, b = rect
    w, h = r - l, b - t
    return l + int(w * part[0]), t + int(h * part[1]), l + int(w * part[2]), t + int(h * part[3])


class MiningReader:
    """Started the first time the page asks; looks only while it keeps asking."""

    def __init__(self, core) -> None:
        self._core = core
        self._lock = threading.Lock()
        self._asked = 0.0
        self._sigs: list[int] = []
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.state = "off"
        self.error: str | None = None
        self._rs: tuple[int, float] | None = None
        self._rs_seen: dict[int, float] = {}      # every number a look read, and when it last did
        self._way = 0                             # the way that last gave a number
        self._other = 0                           # the one of the others whose turn it was last
        self._panel: tuple[dict, float] | None = None
        self._panel_seen: dict | None = None
        self._rs_at = self._panel_at = 0.0

    def ask(self, signatures=None) -> dict:
        now = time.time()
        with self._lock:
            self._asked = now
            if isinstance(signatures, list):
                self._sigs = sorted({int(s) for s in signatures if isinstance(s, (int, float)) and 0 < s < 1_000_000})[:600]
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._run, name="miningread", daemon=True)
                self._thread.start()
            rs = self._rs if self._rs and now - self._rs[1] <= KEEP_RESULT_S else None
            panel = self._panel if self._panel and now - self._panel[1] <= KEEP_RESULT_S else None
            return {
                "on": bool(self._core.prefs.get("mining_read")),
                "state": self.state,
                "error": self.error,
                "rs": {"value": rs[0], "age": round(now - rs[1], 1)} if rs else None,
                "panel": {**panel[0], "age": round(now - panel[1], 1)} if panel else None,
            }

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        import asyncio
        loop = asyncio.new_event_loop()
        engine = None
        while not self._stop.is_set():
            if time.time() - self._asked > ASK_KEEP_S:
                self.state = "off" if not self._core.prefs.get("mining_read") else "idle"
                if time.time() - self._asked > 60:
                    break           # the page is gone: the thread ends, the next ask starts it again
                self._stop.wait(0.5)
                continue
            if not self._core.prefs.get("mining_read"):
                self.state = "off"
                self._stop.wait(1.0)
                continue
            try:
                mode = operator_mode(self._core._peek_frame())
            except Exception:  # noqa: BLE001
                mode = None
            other = bool(mode) and not any(k in mode for k in ("scan", "mining"))
            if other and time.time() - self._rs_at < OTHER_MODE_EVERY_S:
                self._stop.wait(0.5)
                continue
            try:
                from . import screen
                rect = screen._game_rect()
                behind = not rect
                rect = rect or screen._game_rect_behind(band)
            except Exception as e:  # noqa: BLE001
                rect, behind, self.error = None, False, f"{type(e).__name__}: {e}"[:160]
            if not rect:
                self.state = "not_in_front"
                self._stop.wait(1.0)
                continue
            try:
                if engine is None:
                    engine = screen._ocr_engine()
            except Exception as e:  # noqa: BLE001
                self.state, self.error = "no_ocr", str(e)[:160]
                self._stop.wait(5.0)
                continue
            try:
                self._look(loop, engine, rect, other, behind)
                self.error = None
            except Exception as e:  # noqa: BLE001
                self.state, self.error = "error", f"{type(e).__name__}: {e}"[:160]
                log.debug("mining read failed", exc_info=True)
            self._stop.wait(0.25)
        loop.close()

    def _read_band(self, read) -> list[int]:
        """One look at the band: the way that last gave a number, and when it gives none, the next
        of the others. `read`: a way in, the numbers that can be an RS number out."""
        vals = read(RS_WAYS[self._way])
        if vals:
            return vals
        others = [i for i in range(len(RS_WAYS)) if i != self._way]
        self._other = (self._other + 1) % len(others)
        vals = read(RS_WAYS[others[self._other]])
        if vals:
            self._way = others[self._other]
        return vals

    def _count(self, vals: list[int], now: float) -> None:
        """A number counts once another look within CONFIRM_S read it too."""
        self._rs_seen = {v: at for v, at in self._rs_seen.items() if now - at <= CONFIRM_S}
        again = next((v for v in vals if v in self._rs_seen), None)
        if again is not None:
            self._rs = (again, now)
        for v in vals[:3]:
            self._rs_seen[v] = now

    def _look(self, loop, engine, rect, other_mode: bool = False, behind: bool = False) -> None:
        from . import screen
        now = time.time()
        if now - self._rs_at >= RS_EVERY_S:
            self._rs_at = now
            shot = screen._grab(band(rect))

            def read(way) -> list[int]:
                px, w, h, _ = screen._enlarge(*shot, screen._max_side(engine), *way)
                return rs_values(loop.run_until_complete(screen._recognize(engine, px, w, h)), self._sigs)

            vals = self._read_band(read)
            with self._lock:
                self._count(vals, time.time())
                fresh = self._rs and time.time() - self._rs[1] < 3
                self.state = "reading" if fresh else "not_scanning" if other_mode else "looking"
        # The panel is read from the whole window: not while something else may lie over part of it.
        if not behind and now - self._panel_at >= PANEL_EVERY_S:
            self._panel_at = now
            px, w, h = screen._grab(rect)
            panel = read_panel(loop.run_until_complete(screen._recognize(engine, px, w, h)))
            with self._lock:
                if panel and panel.get("mass") and self._panel_seen and panel["mass"] == self._panel_seen.get("mass"):
                    self._panel = (panel, time.time())
                self._panel_seen = panel


def check_picture(path: str, signatures: list[int] | None = None) -> int:
    """--rs-test: read a saved screenshot of the game window as the client reads the screen, print
    what it found as JSON. Exit 0 read, 2 no picture, 3 no Windows text recognition on this PC."""
    from . import screen
    try:
        from PIL import Image  # type: ignore
        img = Image.open(path).convert("RGB")
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"could not open the picture: {e}"}))
        return 2
    try:
        engine = screen._ocr_engine()
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"no Windows text recognition: {e}"}))
        return 3
    import asyncio
    loop = asyncio.new_event_loop()
    w, h = img.size

    def ocr(box, scale, prep="none"):
        part = img.crop(box)
        px = part.tobytes("raw", "BGRX")
        px, pw, ph, _ = screen._enlarge(px, part.size[0], part.size[1], screen._max_side(engine), scale, prep)
        return loop.run_until_complete(screen._recognize(engine, px, pw, ph))

    ways = []
    for scale, prep in RS_WAYS:
        began = time.perf_counter()
        text = ocr(band((0, 0, w, h)), scale, prep)
        ways.append({"scale": scale, "prepared": prep, "ms": round((time.perf_counter() - began) * 1000),
                     "rs": rs_values(text, signatures), "text": text.splitlines()[:20]})
    full_text = ocr((0, 0, w, h), 1)
    out = {"picture": f"{w} x {h}", "rs": next((x["rs"] for x in ways if x["rs"]), []), "panel": read_panel(full_text),
           "ways": ways}
    print(json.dumps(out, indent=2))
    return 0
