"""The place from the game screen: the debug text `r_displayinfo` writes in the top-right corner.

With `r_displayinfo 3` in the game console, Star Citizen prints a block of debug
text in the top-right corner. Among it, as on a real 4.10 screen:

    Zone: ObjectContainer-000 Pos: 23.05m -42.14m -47.02m
    Zone: OOC_Stanton_2c_Yela Pos: -568.6817km 383.6074km -2089.02m
    Zone: SolarSystem_926344131032 Pos: -19023600.8518km ...
    Zone: Root Pos: ...
    Current player location : GrimHEX  (LZ : GrimHEX)

This module looks at that corner of the game window every two seconds, reads the
text with Windows' own OCR (Windows.Media.Ocr, on this PC, no network) and turns it
into a place from data/places.json: the landing area on the location line when the
place list has it, else the planet, moon or belt among the zones. A place counts
once two readings in a row agree.

Only the debug block counts. A place is taken from the screen only when at least
two "Zone: ... Pos" lines are there, so a mission text or a notice that happens to
say "location: Lorville" in that corner is never read as where you are.

How it is read was settled by trying it: the build reads a drawn copy of a real
screen with Windows' OCR (tools/make_debug_screenshot.py, build.yml). What that
showed, and what is done about it:

  - The text is 12 px high and the OCR wants more: the box is enlarged three times.
  - The OCR cuts lines and words apart where the picture behind them changes
    ("Zone:" on one line and the rest on the next, "pl ayer"). So the lines are put
    together here, from where each word stands (_lines_from_words).
  - Which preparation reads best depends on the picture behind the text, so there
    are several WAYS and the reader moves on to the next one whenever a look names
    no place, and stays with the one that does.
    A way that names a place but reads no numbers (0.10.4) has the others tried at once.
  - The numbers are what the OCR reads worst: 12 px digits, and with a nebula, clouds or a
    daylight sky behind them none at all. From 0.11.0 the numbers of the lines a position
    is read from are read by matching each character's shape (glyphs.py) and put in place
    of the OCR's (_with_numbers). The names still come from the OCR, and where the
    matching finds nothing the OCR's numbers stand as before.
  - In front of snow, clouds or a white wall the letters cannot be told from what is behind
    them. From 0.63.0 the numbers are read there by the black shadow the game draws under each
    character (glyphshadow.py), and the planet is worked out from them when no name was read
    (body_of_numbers).

The same text also gives the exact position on a planet or moon (position.py). It is
read with the place, shown under "Test screen reading", and sent only when the member
turned on "Share exact position" (off by default).

And it names the game server (0.47.0, serverline.py): its number, the players on it and on
the shard, and its frames a second. Matched by shape like the numbers, never by the OCR.

What leaves the PC: the place id, those four figures (and, with that setting on, latitude,
longitude and height), through the same upload as the Game.log
place (location.py), which also decides between the two: the screen never
replaces a station the log knows with the moon it sits on. No picture is kept or
sent; the zone names of the last look stay in memory for "Test screen reading"
under Settings and nowhere else.

It runs only on Windows, only while the game window is in front or still showing with
nothing over that corner (0.10.4: before, only in front), and only when the
member shares Full (core.py decides). Anything missing (no Windows OCR, no game, no
debug text) just leaves the Game.log place in charge, and the window says which.
"""

from __future__ import annotations

import asyncio
import re
import sys
import threading
import time

from . import glyphs, position, serverline
from .location import AREA_KINDS, ship_zone
from .log import log

POLL_S = 2.0
SEARCH_EVERY_S = 20.0    # how often the other ways are tried when the reader's own reads a place but no numbers
IDLE_POLL_S = 10.0       # how often it looks once the debug text has not been there for a while
PREV_COUNTS_S = 10.0     # two readings this far apart may still confirm each other, with looks between them that read nothing
RECENT_BODY_S = 600.0    # a position without its planet's name is held against the body of the last one for this long
STALE_S = 15.0           # a screen place older than this no longer counts
# The exact position (position.py): two readings in a row must lie this close together,
# as far as a ship near the ground can have moved in between plus some slack.
POS_SPEED_MS = 3000.0
POS_SLACK_M = 300.0
# Further away than could be flown since the last position that counted: a quantum hop round the same
# planet, or waking up somewhere else on it. It counts once this many looks in a row agree (0.63.2).
HOP_LOOKS = 4
COURSE_MIN_M = 20.0      # the course is taken between two positions at least this far apart
# The position in the solar system's frame (position.system_position): two readings in a row
# must lie this close together. A ship in quantum travel moves far faster, so nothing counts
# (and nothing is sent) while it jumps.
SPACE_SPEED_KMS = 5.0    # ... for numbers the OCR read; matched by shape, LIGHT_KMS (0.11.1, _look_space)
SPACE_SLACK_KM = 5.0
LIGHT_KMS = 300000.0     # no ship is faster, in quantum travel either: the furthest a position can move in a second
# The game server's line (serverline.py): two looks this close in time must name the same server,
# with player counts no further apart than this. One look can miss the line in between.
SERVER_PAIR_S = 15.0
SERVER_SLACK = 25
# A location line naming a landing area the place list does not know (0.30.1): the named spot
# on the same body nearest to the exact position, when it is no further than this.
NEAR_SPOT_M = 1000.0
SPOT_NAMES_MAX = 200     # how many such names are remembered for the session
BOX = (760, 420)         # px in the window's top-right corner: the block is about 640 × 330 px on a real screen
CORNER = (0.55, 0.0, 1.0, 0.40)   # the wider corner, as fractions of the window, should a screen draw the text larger
# The ways a look can be made, in the order they are tried: which part of the window,
# enlarged how many times, prepared how (see _enlarge). The first is the reader's own;
# it moves on to the next whenever a look names no place and stays with one that does.
# "white_inv" first (0.10.4): under a bright sky or in front of a nebula the two older
# preparations read a place at best and no numbers, see _enlarge.
WAYS = [("box", 3, "white_inv"), ("box", 3, "soft_inv"), ("box", 3, "none"),
        ("corner", 2, "white_inv"), ("corner", 2, "soft_inv"), ("corner", 2, "none")]
PREPS = ("none", "soft", "soft_inv", "white", "white_inv")

# A zone line of the debug block. The OCR often loses the underscores and reads ":" as ";".
RE_ZONE = re.compile(r"\bZ[o0]ne\s*[:;.]?\s*(\S.*?)\s+P[o0]s\b", re.I)
# A zone line that still came out in two halves ("Zone:" / "SolarSystem_926344131032 Pos: ..."):
# the half that carries the name counts.
_ZONE_NAME = r"((?=[\w-]*[_-])[A-Za-z][\w-]*|Root)"      # a name with "_" or "-" in it, as every zone but Root has
RE_ZONE_NO_HEAD = re.compile(r"^\W*" + _ZONE_NAME + r"\s+P[o0]s\b", re.I)
RE_ZONE_NO_TAIL = re.compile(r"\bZ[o0]ne\s*[:;.]\s*" + _ZONE_NAME + r"\W*$", re.I)
# "Current player location : GrimHEX  (LZ : GrimHEX)"; the bracket is read as "[" or "{" at times.
RE_PLAYER_AT = re.compile(r"\bl[o0]cati[o0]n\s*[:;.]?\s*(.*?)\s*(?:[(\[{]\s*LZ\s*[:;.]?\s*(.*?)\s*[)\]}]?)?\s*$", re.I)
RE_SYSTEM_NAME = re.compile(r"system[_ ]?(\d{9,})$", re.I)     # the end of the SolarSystem line's name, whatever its start was read as
MIN_ZONE_LINES = 2       # fewer: not the debug block

IS_WINDOWS = sys.platform == "win32"


def read_debug_text(text: str | None) -> dict:
    """What the debug block says: {"block": is it there, "zones": [...], "location", "lz"}.

    `location` and `lz` are the two names on the "Current player location : X (LZ : Y)"
    line; both are None when the block is not there.
    """
    zones: list[str] = []
    ships: list[str] = []
    location: str | None = None
    lz: str | None = None
    for line in (text or "").splitlines():
        line = line.strip()
        # A ship's name standing as one word anywhere: the reader at times puts it on a line
        # of its own, away from its "Zone:" and "Pos:".
        for word in line.split():
            found = ship_zone(word)
            if found and found[0] not in ships:
                ships.append(found[0])
        m = RE_ZONE.search(line) or RE_ZONE_NO_HEAD.search(line) or RE_ZONE_NO_TAIL.search(line)
        if m:
            zones.append(m.group(1).strip()[:60])
            continue
        m = RE_PLAYER_AT.search(line)
        if m and location is None:
            location = (m.group(1) or "").strip()[:60] or None
            lz = (m.group(2) or "").strip()[:60] or None
    block = len(zones) >= MIN_ZONE_LINES
    return {"block": block, "zones": zones, "ships": ships if block else [], "location": location if block else None, "lz": lz if block else None}


def _with_numbers(text: str | None, found: dict | None, places) -> tuple[str, int]:
    """What the OCR read, with the numbers glyphs.read_numbers found in place of its own:
    (the text, how many lines got their numbers that way).

    The names stay the OCR's: the SolarSystem line and the Root line get the system's
    numbers, the line of a planet or moon gets the planet's (when the zones name one body
    and no other), and the "Radius:" and "CamPos" lines are written anew. A line the OCR
    did not read at all is not made up, but for the Root line, which has no name to read.
    """
    text = text or ""
    if not found:
        return text, 0
    lines = text.splitlines()
    zones: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        line = line.strip()
        m = RE_ZONE.search(line) or RE_ZONE_NO_HEAD.search(line) or RE_ZONE_NO_TAIL.search(line)
        if m:
            zones.append((i, m.group(1).strip()))
    done = 0
    # The SolarSystem line by its name, also where the OCR misread its first letters
    # ("50tarsystem_881311687118" on a real sky): it is then written as the game writes it,
    # with the number the name ends in, which is all that is used of it.
    systems = []
    for i, name in zones:
        m = RE_SYSTEM_NAME.search(name)
        if position.RE_SYSTEM.match(name):
            systems.append((i, name))
        elif m:
            systems.append((i, "SolarSystem_" + m.group(1)))
    if found.get("system") and systems:
        for i, name in systems:
            lines[i] = f"Zone: {name} Pos: {found['system']}"
        roots = [i for i, name in zones if name.lower() == "root"]
        for i in roots:
            lines[i] = f"Zone: Root Pos: {found['system']}"
        if not roots:
            lines.append(f"Zone: Root Pos: {found['system']}")
        done += len(systems) + 1
    if found.get("planet"):
        bodies = []
        for i, name in zones:
            pid = places.named(name) or places.hint(name)
            if pid and places.kind(pid) in ("planet", "moon"):
                bodies.append((i, name, pid))
        if bodies and len({pid for _, _, pid in bodies}) == 1:
            for i, name, _ in bodies:
                lines[i] = f"Zone: {name} Pos: {found['planet']}"
            done += len(bodies)
            if found.get("cam"):
                lines = [x for x in lines if not position.RE_CAMPOS.search(x)]
                lines.append("CamPos Planet Zone: " + " ".join(found["cam"]))
                done += 1
    if found.get("radius"):
        r, e, a = found["radius"]
        lines = [x for x in lines if not position.RE_RADIUS.search(x)]
        lines.append(f"Radius: {r} ElevationUnderCam: {e} Altitude {a}")
        done += 1
    return "\n".join(lines), done


def _space_matched(text: str | None, found: dict | None) -> bool:
    """Whether the position in space this text gives is the one matched by shape (and so
    confirmed by the Root line), not one the OCR read."""
    if not found or not found.get("system"):
        return False
    sp = position.system_position(text)
    if not sp:
        return False
    try:
        x, y, z = (round(v / 1000.0, 1) for v in glyphs.metres(found["system"]))
    except ValueError:
        return False
    return max(abs(sp["x"] - x), abs(sp["y"] - y), abs(sp["z"] - z)) < 0.05


# Which planet the numbers alone are on (0.63.0): in front of snow or a white wall the numbers are
# read by their black shadow (glyphshadow.py), but Windows' reader gets no name there.
NEAR_PLANET_MKM = 0.25   # how far, in millions of km, the player may be from where the place list has the planet; its moons lie inside that
RADIUS_SLACK_KM = 0.6    # the place list has whole kilometres
RADIUS_KM = {"nyx/nyx-i": 1000.0, "pyro/terminus": 285.0}     # read off the screen; the list has none for these


def body_of_numbers(found: dict | None, places, learnt: dict | None = None) -> str | None:
    """The planet or moon a player is at, from the numbers alone, or None unless it can be only one.

    The SolarSystem line says where in the system: that is near one planet, or two. The
    "Radius:" line says how large the body is, which tells a planet from its moons. `learnt`: the
    radius in km of bodies named on the screen earlier in the session. The planet's own line must
    have been read and confirmed (glyphs.py), so this is never asked of a player in open space."""
    if not found or not found.get("planet") or not found.get("radius") or not found.get("system"):
        return None
    try:
        x, y, _ = (v / 1e9 for v in glyphs.metres(found["system"]))
        radius = float(found["radius"][0]) / 1000.0
    except ValueError:
        return None
    near = [p["id"] for p in places.by_id.values() if p["kind"] == "planet" and p.get("pos")
            and ((p["pos"][0] - x) ** 2 + (p["pos"][1] - y) ** 2) ** 0.5 <= NEAR_PLANET_MKM]
    known = {**RADIUS_KM, **(learnt or {})}
    fits, unsure = [], False
    for p in places.by_id.values():
        if p["id"] not in near and not (p["kind"] == "moon" and p.get("parent") in near):
            continue
        km = p.get("radius") or known.get(p["id"])
        if km is None:
            unsure = True            # it could be this one: nothing says it is not
        elif abs(km - radius) <= RADIUS_SLACK_KM:
            fits.append(p["id"])
    return fits[0] if len(fits) == 1 and not unsure else None


def _still_on(found: dict, places, learnt: dict | None, recent: str | None) -> str | None:
    """`recent`, where the SolarSystem line is covered (0.63.3) and the "Radius:" line still gives that body's radius."""
    if found.get("system") or not found.get("planet") or not found.get("radius") or not recent or recent not in places.by_id:
        return None
    km = places.by_id[recent].get("radius") or {**RADIUS_KM, **(learnt or {})}.get(recent)
    return recent if km and abs(km - float(found["radius"][0]) / 1000.0) <= RADIUS_SLACK_KM else None


ON_BODY = (0.97, 1.5)     # from the middle, in radii: as far as a position is believed without its "Radius:" line


def with_radius(text: str, found: dict | None, places, learnt: dict | None, recent: str | None) -> tuple[dict | None, str | None]:
    """The numbers with a "Radius:" line worked out, where that one could not be read and the planet's
    could (0.63.1), and the body they are on: (the numbers, the body), or (found, None) where there is nothing
    to do or nothing to go by. The body is the one the zones name, else `recent`, where the member was a moment ago;
    its radius is the one the screen has given for it before (`learnt`, km)."""
    if not found or not found.get("planet") or found.get("radius"):
        return found, None
    named = {pid for z in read_debug_text(text)["zones"] if (pid := places.named(z) or places.hint(z)) and places.kind(pid) in ("planet", "moon")}
    if len(named) > 1:
        return found, None
    pid = named.pop() if named else recent
    km = ({**RADIUS_KM, **(learnt or {})}).get(pid) if pid else None
    if not km:
        return found, None
    out = sum(v * v for v in glyphs.metres(found["planet"])) ** 0.5
    if not ON_BODY[0] <= out / (km * 1000.0) <= ON_BODY[1]:
        return found, None
    return {**found, "radius": [f"{km * 1000.0:.6f}", "0.000000", f"{out - km * 1000.0:.6f}"]}, pid


def with_names(text: str, found: dict | None, places, zones_of: dict | None = None, learnt: dict | None = None, body: str | None = None,
               recent: str | None = None) -> tuple[str, int]:
    """The text with the lines a position is read from written anew, where the numbers were read
    and the planet's name was not: (the text, how many lines). `zones_of`: the number in the name
    of each system's SolarSystem line, where the session has seen it. `body`: known already (with_radius).
    `recent`: where the member was a moment ago (_still_on)."""
    if not found or position.body_position(text, places):
        return text, 0
    pid = body or body_of_numbers(found, places, learnt) or _still_on(found, places, learnt, recent)
    if not pid:
        return text, 0
    kept = []
    for line in text.splitlines():
        m = RE_ZONE.search(line) or RE_ZONE_NO_HEAD.search(line) or RE_ZONE_NO_TAIL.search(line)
        name = m.group(1).strip() if m else ""
        other = (places.named(name) or places.hint(name)) if name else None
        if other and places.kind(other) in ("planet", "moon") and other != pid:
            return text, 0           # Windows did read a name, and it is another body's
        if (other == pid and places.kind(places.named(name)) in ("planet", "moon")) or RE_SYSTEM_NAME.search(name) or name.lower() == "root" \
                or position.RE_CAMPOS.search(line) or position.RE_RADIUS.search(line):
            continue
        kept.append(line)
    # The name that stands for this body and no other, as the game writes it or as the list does.
    name = next((k for k in [*places.by_id[pid].get("match", []), places.name_of(pid)] if k and places.named(k) == pid), None)
    if not name:
        return text, 0
    zone = (zones_of or {}).get(places.system_of(pid)) or "0"
    new = [f"Zone: {name} Pos: {found['planet']}"]
    if found.get("system"):
        new += [f"Zone: SolarSystem_{zone} Pos: {found['system']}", f"Zone: Root Pos: {found['system']}"]
    else:
        new.append("Zone: Root Pos:")       # covered, but it always stands there: two zone lines make the block
    if found.get("cam"):
        new.append("CamPos Planet Zone: " + " ".join(found["cam"]))
    new.append("Radius: {} ElevationUnderCam: {} Altitude {}".format(*found["radius"]))
    return "\n".join(kept + new), len(new)


EDGES = (6, 5, 4, 3, 2, 1, 0, 7, 8)     # px from the window's right edge to the end of a line: the game's own first
_EDGE = {"px": EDGES[0], "searched": 0.0}
EDGE_SEARCH_S = 20.0


def numbers_in(pixels: bytes, w: int, h: int, search: bool | None = None) -> dict | None:
    """glyphs.read_numbers on a capture of the "box" (BGRA). Never raises: None means the
    OCR's own numbers stand.

    The lines end 6 px from the window's right edge. A window with a frame on a screen of
    the game's own size shows a few pixels less of the picture (2555 of 2560 px on a
    member's PC, 0.11.1), and the text then ends nearer the edge: when nothing is found
    where it was last, the other places are tried and the one that works is kept. Not
    more often than every EDGE_SEARCH_S (`search` None), since on a screen that cannot be
    read this way it is nine readings instead of one."""
    try:
        g = glyphs.darkest(pixels, w, h)
        found = glyphs.read_numbers(g, w, h, _EDGE["px"])
        if search is not False and not (found and found["system"]):       # paler or dimmer than the game draws it (0.63.1)
            even = glyphs.levels(g)
            more = glyphs.read_numbers(even, w, h, _EDGE["px"]) if even else None
            found = more if more and (more["system"] or not found) else found
        if found or search is False or (search is None and time.time() - _EDGE["searched"] < EDGE_SEARCH_S):
            return found
        _EDGE["searched"] = time.time()
        for px in EDGES:
            if px == _EDGE["px"]:
                continue
            found = glyphs.read_numbers(g, w, h, px)
            if found:
                log.info("the debug text ends %d px from the window's edge", px)
                _EDGE["px"] = px
                return found
        return None
    except Exception as e:  # noqa: BLE001
        log.debug("matching the numbers failed: %s: %s", type(e).__name__, e)
        return None


def server_in(pixels: bytes, w: int, h: int) -> dict | None:
    """serverline.read on the same capture, with the lines ending where numbers_in found them
    to. Never raises: None means the server's line says nothing this time."""
    try:
        return serverline.read(pixels, w, h, _EDGE["px"])
    except Exception as e:  # noqa: BLE001
        log.debug("reading the server line failed: %s: %s", type(e).__name__, e)
        return None


class _LookFailed(Exception):
    def __init__(self, what: str, error: BaseException) -> None:
        super().__init__(what)
        self.what, self.error = what, error


class ScreenReader:
    """A thread that keeps tracker.screen set to the place the screen shows, or None."""

    def __init__(self, tracker, places) -> None:
        self.tracker = tracker
        self.places = places
        self.enabled = False            # core.py: on while sharing Full
        # unavailable | off | idle | no_text | reading | error
        #   unavailable: not Windows or no OCR on this PC; off: not sharing Full;
        #   idle: the game is not in front; no_text: in front but no debug block;
        #   reading: the debug block is there; error: the last look failed
        self.status = "unavailable" if not IS_WINDOWS else "off"
        self.place_id: str | None = None
        self.language: str | None = None    # the OCR language in use
        self.error: str | None = None       # why it is unavailable, or what the last look failed on
        self.last: dict | None = None       # the last look, for "Test screen reading"
        self.way = 0                        # which of WAYS the next look uses
        self.misses = 0                     # looks in a row that found no debug block
        self._searched = 0.0                # when the other ways were last tried for one that reads the numbers
        self._looked = 0.0
        self._pos_prev: tuple[dict, float] | None = None   # the last position read, and when
        self._course_from: tuple[str, tuple[float, float]] | None = None   # (body, where the course is measured from)
        self._course: int | None = None                    # the last course, whole degrees
        self.position: dict | None = None                  # the last position that counted, for "Test screen reading"
        self._space_prev: tuple[dict, float] | None = None # the last position in the system's frame read, and when
        # The last positions that counted, and when: a new one must be reachable from there (_reachable).
        self._pos_ok: tuple[dict, float] | None = None
        self._space_ok: tuple[dict, float] | None = None
        self._hop = 0                       # pairs of looks in a row that agree on a place out of reach of _pos_ok
        self.space: dict | None = None                     # the last one that counted: {"sys", "x", "y", "z" (km), "at"}
        self._server_prev: tuple[dict, float] | None = None   # the game server's line as last read, and when
        # Which solar system a SolarSystem zone line belongs to (0.9.1). The numbers on that line do
        # not say; the number in its name does, and it is learnt whenever the same screen also names
        # a place we know. Game.log is not asked: in Pyro and Nyx it says nothing, and the last place
        # it gave can be hours old and in another system. Kept for the session.
        self._system_of_zone: dict[str, str] = {}
        # A location-line name the place list does not have → the spot the exact position put it
        # at (0.30.1, _spot_by_position). Kept for the session, so a look that reads no position
        # still names the spot.
        self._spot_of_name: dict[str, str] = {}
        # The radius in km of each planet and moon named on the screen this session (body_of_numbers).
        self._radius_of: dict[str, float] = {}
        self._last: str | None = None
        self._ship_last: str | None = None                 # the ship the look before this one named
        self.ship: str | None = None                       # the ship two looks agreed on, for "Test screen reading"
        self._at = 0.0
        self._engine = None
        self._logged: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ control

    def start(self) -> None:
        if not IS_WINDOWS or self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="screen", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def set_enabled(self, on: bool) -> None:
        self.enabled = bool(on)
        if on and self.status == "off":
            self.status = "idle"
        if not on:
            self._clear()
            self.tracker.forget_kept()
            self.misses = 0
            if self.status != "unavailable":
                self.status = "off"

    def report(self) -> dict:
        """For the window (Settings → Game → Test screen reading). Stays on this PC."""
        last = dict(self.last) if self.last else None
        if last:
            last["ago"] = round(max(0.0, time.time() - last.pop("at")))
            pid = last.get("place")
            last["place_name"] = self.places.name_of(pid) if pid else None
        # `sending`: what the tracker really does with a position, not what the switch says.
        return {"status": self.status, "language": self.language, "error": self.error, "last": last,
                "numbers_error": glyphs.TROUBLE["why"],
                "sending": bool(getattr(self.tracker, "share_position", False))}

    # ------------------------------------------------------------ work

    def _clear(self, keep_space: bool = False) -> None:
        """Forget what the screen said. `keep_space`: the debug text is still there but names no
        place we know (deep space), so the position in the solar system's frame stays."""
        self.place_id = None
        self._last = None
        self._pos_prev = None
        self._course_from = None
        self._course = None
        self.position = None
        if not keep_space:
            self._space_prev = None
            self.space = None
        self._ship_last = None
        self.ship = None
        with self.tracker._lock:
            self.tracker.screen = None
            self.tracker.screen_pos = None
            if not keep_space:
                self.tracker.screen_space = None
            self.tracker.screen_ship = None

    def _look_position(self, text: str | None, now: float, worked_out: bool = False) -> dict | None:
        """The exact position this reading gives (position.py). It counts, and is handed to the
        tracker, once it lies close to the reading before it; the tracker sends it only when
        the member has turned on "Share exact position". `worked_out`: the "Radius:" line was not
        on the screen to be read (with_radius), so the height over the ground is not known."""
        pos = position.body_position(text, self.places)
        if pos and worked_out:
            pos.pop("agl", None)
        # A look that reads nothing says nothing against the one before it (0.63.1): in flight, with
        # the game's markers over the text, every other look could fail and no position ever counted.
        prev = self._pos_prev if self._pos_prev and now - self._pos_prev[1] <= PREV_COUNTS_S else None
        if pos or not prev:
            self._pos_prev = (pos, now) if pos else None
        if not pos:
            if self.position and now - self.position["at"] > STALE_S:
                self.position = None
                with self.tracker._lock:
                    self.tracker.screen_pos = None
            return None
        agree = bool(prev and prev[0]["body"] == pos["body"]
                     and position.apart_m(prev[0], pos) <= POS_SLACK_M + POS_SPEED_MS * max(0.0, now - prev[1]))
        near = self._reachable(self._pos_ok, pos, now)
        self._hop = self._hop + 1 if agree and not near else 0
        # Out of reach of the last one that counted, and still right (0.63.2): a quantum hop to the other
        # side of the planet takes half a minute, and its place was refused for up to ten minutes after.
        if agree and (near or self._hop >= HOP_LOOKS - 1):
            self._pos_ok, self._hop = (pos, now), 0
            # The course: from the spot it was last measured from to here, once that is far
            # enough to say anything. Standing still keeps the last course.
            here = pos["exact"]
            if not self._course_from or self._course_from[0] != pos["body"]:
                self._course_from, self._course = (pos["body"], here), None
            elif position.ground_m(self._course_from[1], here, pos["radius"] + max(0, pos["alt"])) >= COURSE_MIN_M:
                self._course = round(position.bearing(self._course_from[1], here)) % 360
                self._course_from = (pos["body"], here)
            self.position = {"body": pos["body"], "lat": pos["lat"], "lon": pos["lon"], "alt": pos["alt"], "hdg": self._course,
                             # The radius in km to the metre (0.33.1): "alt" is counted from the exact radius,
                             # so r * 1000 + alt is the distance from the body's middle.
                             "r": round(pos["radius"] / 1000, 3), "agl": pos.get("agl"), "at": now}
            with self.tracker._lock:
                self.tracker.screen_pos = dict(self.position)
        return pos

    @staticmethod
    def _reachable(last: tuple[dict, float] | None, new: dict, now: float) -> bool:
        """Whether a position can be reached from the last one that counted, in the time since
        (0.10.4). Two readings in a row that agree are not enough: a number misread the same
        way twice agrees with itself. On a body the limit is the speed already used between
        two readings; in the solar system's frame nothing, quantum travel included, is faster
        than light. A position on another body, or in another system, has nothing to be held
        against."""
        if not last:
            return True
        was, at = last
        dt = max(0.0, now - at)
        if "body" in new:
            return was["body"] != new["body"] or position.apart_m(was, new) <= POS_SLACK_M + POS_SPEED_MS * dt
        return was.get("zone") != new.get("zone") or position.space_apart_km(was, new) <= SPACE_SLACK_KM + LIGHT_KMS * dt

    def _look_space(self, text: str | None, now: float, pid: str | None = None, sure: bool = False) -> dict | None:
        """The position in the solar system's frame this reading gives (position.system_position).
        It counts, and is handed to the tracker, once it lies close to the reading before it and
        the system it is in is known from the screen itself (`pid`: the place this same reading
        names); the tracker sends it only when the member has turned on "Share exact position".

        `sure` (0.11.1): the numbers were matched by shape, so the Root line has confirmed them
        already. Two such readings in a row need only lie within what light travels in
        between: the position then follows a ship through quantum travel (130 000 km/s on a
        PTU 5.0 recording), where before nothing counted until it dropped out. Numbers from
        the OCR alone keep the narrow limit: those can be misread the same way twice."""
        sp = position.system_position(text)
        if sp:
            if pid and sp["zone"]:
                self._system_of_zone[sp["zone"]] = self.places.system_of(pid)
            sp["sys"] = self._system_of_zone.get(sp["zone"])
        if sp:
            sp["sure"] = bool(sure)
        prev, self._space_prev = self._space_prev, ((sp, now) if sp else None)
        if not sp:
            if self.space and now - self.space["at"] > STALE_S:
                self.space = None
                with self.tracker._lock:
                    self.tracker.screen_space = None
            return None
        if not sp["sys"]:
            # Which system is not known yet (no place has been read beside this zone): not sent.
            if self.space:
                self.space = None
                with self.tracker._lock:
                    self.tracker.screen_space = None
            return sp
        speed = LIGHT_KMS if prev and sp["sure"] and prev[0].get("sure") else SPACE_SPEED_KMS
        # The same system, not the same name (0.63.2): the OCR reads the long number in the zone's name a
        # little differently from look to look, and each time the two looks did not count as a pair.
        same = prev and (prev[0].get("zone") == sp["zone"] or (sp["sure"] and prev[0].get("sure") and prev[0].get("sys") == sp["sys"]))
        if (same and position.space_apart_km(prev[0], sp) <= SPACE_SLACK_KM + speed * max(0.0, now - prev[1])
                and self._reachable(self._space_ok, sp, now)):
            self._space_ok = (sp, now)
            self.space = {"sys": sp["sys"], "x": sp["x"], "y": sp["y"], "z": sp["z"], "at": now}
            with self.tracker._lock:
                self.tracker.screen_space = dict(self.space)
        return sp

    def _look_server(self, got: dict | None, now: float) -> None:
        """The game server this look read (serverline.py). It counts, and is handed to the
        tracker, once two looks close in time name the same server and much the same number of
        players: a digit misread with something bright passing behind it is not misread the
        same way twice. The two need not follow each other, for the same reason."""
        if not got:
            return
        prev, self._server_prev = self._server_prev, (got, now)
        if (prev and now - prev[1] <= SERVER_PAIR_S and prev[0]["n"] == got["n"]
                and all(abs(prev[0][k] - got[k]) <= SERVER_SLACK for k in ("shard", "srv"))):
            self.tracker.seen_server(got, now)

    def _look_ship(self, seen: dict, now: float) -> str | None:
        """The ship whose zone this reading shows (the innermost zone that is one), handed to
        the tracker once two readings in a row name the same ship."""
        found = next((z for z in (ship_zone(zone) for zone in seen["zones"]) if z), None)
        if not found and len(seen.get("ships") or []) == 1:
            found = ship_zone(seen["ships"][0])      # its name alone on a line: the only ship named in the block
        name = found[0] if found else None
        if name and name == self._ship_last:
            self.ship = name
            with self.tracker._lock:
                self.tracker.screen_ship = {"name": name, "number": found[1], "at": now}
        elif not name and not self._ship_last:
            self.ship = None
            with self.tracker._lock:
                self.tracker.screen_ship = None
        self._ship_last = name
        return name

    def _fail(self, what: str, e: BaseException) -> None:
        """A look that did not work: say so in the window and once in link.log."""
        self.error = f"{what}: {type(e).__name__}: {e}"[:200]
        self.status = "error"
        self.last = {"at": time.time(), "error": self.error}
        if self.error != self._logged:       # once per kind of failure, not every two seconds
            self._logged = self.error
            log.warning("screen reading failed (%s)", self.error)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        try:
            self._engine = _ocr_engine()
            self.language = _language_of(self._engine)
            log.info("screen reading ready (Windows OCR, %s)", self.language or "language unknown")
        except Exception as e:  # no OCR language pack, old Windows, missing winrt
            self.error = f"{type(e).__name__}: {e}"[:200]
            log.info("screen reading unavailable: %s", self.error)
            self.status = "unavailable"
            return
        while not self._stop.is_set():
            self._stop.wait(POLL_S)
            if not self.enabled or self.resting():
                continue
            self._once(loop)
            if self.place_id and time.time() - self._at > STALE_S:
                self._clear()

    def resting(self, now: float | None = None) -> bool:
        """Most members never switch the debug text on. Once every way has looked twice and
        found no block, a look is made every IDLE_POLL_S instead of every POLL_S, until the
        block is there."""
        return self.misses >= len(WAYS) * 2 and (time.time() if now is None else now) - self._looked < IDLE_POLL_S

    def _once(self, loop) -> None:
        try:
            rect = _game_rect()
        except Exception as e:  # noqa: BLE001
            return self._fail("finding the game window", e)
        behind = False
        if not rect:
            # Not in front, but perhaps still showing (0.10.4): the member clicked on another
            # screen, Discord say. Before, the position was gone 15 seconds later.
            try:
                rect = _game_rect_behind()
            except Exception:  # noqa: BLE001
                rect = None
            behind = bool(rect)
        if not rect:
            # Game minimized or covered (or this window over its corner): keep what the last
            # look found, so the window can say it; the place itself expires after STALE_S.
            if self.status not in ("reading", "no_text", "error"):
                self.status = "idle"
            return
        self._looked = time.time()

        matched: dict = {}      # {"found": the numbers, "server": the server's line}, matched by shape once a look

        def read(way: int) -> tuple[str, int, int, int, int, str, int | None]:
            which, scale, prep = WAYS[way % len(WAYS)]
            try:
                pixels, bw, bh = _grab(_box(*rect, which))
            except Exception as e:  # noqa: BLE001
                raise _LookFailed("capturing the screen", e) from None
            try:
                began = time.perf_counter()
                box = (pixels, bw, bh) if which == "box" else None
                pixels, bw, bh, scale = _enlarge(pixels, bw, bh, _max_side(self._engine), scale, prep)
                text = loop.run_until_complete(_recognize(self._engine, pixels, bw, bh))
                # The numbers by shape, once a look. Without a zone line from the OCR too (0.63.0):
                # in front of snow it reads none, and the numbers are there all the same. Where the
                # text ends is then not searched for: most members never switch the debug text on.
                zones = bool(read_debug_text(text)["zones"])
                if "found" not in matched or (zones and not matched["zones"]):
                    box = box or _grab(_box(*rect, "box"))
                    matched["zones"] = zones
                    matched["found"] = numbers_in(*box) if zones else numbers_in(*box, False)
                    if zones or matched["found"]:
                        matched["server"] = server_in(*box)
                text, lines = _with_numbers(text, matched.get("found"), self.places)
                whole, body = with_radius(text, matched.get("found"), self.places, self._radius_of, self._recent_body())
                matched["worked_out"] = bool(body)
                text, named = with_names(text, whole, self.places, self._zone_numbers(), self._radius_of, body, self._recent_body())
                lines += named
                return text, bw, bh, scale, round((time.perf_counter() - began) * 1000), prep, lines if "found" in matched else None
            except Exception as e:  # noqa: BLE001
                raise _LookFailed("reading the text", e) from None

        try:
            text, bw, bh, scale, ms, prep, lines = read(self.way)
        except _LookFailed as e:
            return None if behind else self._fail(e.what, e.error)
        # A way that names a place but reads no numbers (0.10.4): under a bright sky or in
        # front of a nebula a way can read the letters and not the digits, and it used to be
        # kept for the place alone. Every block has its SolarSystem line, so numbers can
        # always be read. The other ways are tried at once, and the first that gives a place
        # and numbers is the reader's way from then on. Not more often than every
        # SEARCH_EVERY_S: on a screen no way reads, that would be six readings every look.
        if self._weak(text) and time.time() - self._searched >= SEARCH_EVERY_S:
            self._searched = time.time()
            for other in range(len(WAYS)):
                if other == self.way % len(WAYS):
                    continue
                try:
                    found = read(other)
                except _LookFailed:
                    continue
                if self._numbers(found[0]):
                    self.way = other
                    text, bw, bh, scale, ms, prep, lines = found
                    break
        if behind and not read_debug_text(text)["block"]:
            # Behind another window a look without the block proves nothing: it does not
            # count as "the debug text is gone", only as no look. The next way gets its turn.
            self.way = (self.way + 1) % len(WAYS)
            if self.status not in ("reading", "no_text", "error"):
                self.status = "idle"
            return
        self.error = None
        self.look(text, size=(bw, bh), scale=scale, ms=ms, prep=prep, matched=lines, found=matched.get("found"), server=matched.get("server"),
                  worked_out=bool(matched.get("worked_out")))

    def _recent_body(self) -> str | None:
        """The planet or moon the last position that counted was on, when that was not long ago."""
        return self._pos_ok[0]["body"] if self._pos_ok and time.time() - self._pos_ok[1] <= RECENT_BODY_S else None

    def _zone_numbers(self) -> dict[str, str]:
        """The number in each system's SolarSystem line, as the screen last had it."""
        return {system: zone for zone, system in self._system_of_zone.items() if system and zone != "0"}

    def _numbers(self, text: str | None) -> bool:
        """This reading names a place and gives a position, on a body or in space."""
        seen = read_debug_text(text)
        if not seen["block"] or not self.place_of(seen):
            return False
        return bool(position.body_position(text, self.places) or position.system_position(text))

    def _weak(self, text: str | None) -> bool:
        """This reading names a place but gives no position at all."""
        seen = read_debug_text(text)
        return bool(seen["block"] and self.place_of(seen)) and not self._numbers(text)

    def look(self, text: str | None, size: tuple[int, int] | None = None, scale: int = 1, ms: int | None = None,
             prep: str | None = None, matched: int | None = None, found: dict | None = None, server: dict | None = None, worked_out: bool = False) -> str | None:
        """One reading of the corner: update the status, the last look and, after two that
        agree, the place. A look that names no place moves the reader on to the next of
        WAYS. Returns the place this reading names (also used by the tests)."""
        seen = read_debug_text(text)
        # The position first: it can say which spot an unknown location-line name is (0.30.1).
        pos = self._look_position(text, time.time(), worked_out) if seen["block"] else None
        pid = self.place_of(seen, pos) if seen["block"] else None
        ship = self._look_ship(seen, time.time()) if seen["block"] else None
        if pos:
            self._radius_of[pos["body"]] = pos["radius"] / 1000.0
        space = self._look_space(text, time.time(), pid, sure=_space_matched(text, found)) if seen["block"] else None
        self._look_server(server if seen["block"] else None, time.time())
        self.last = {"at": time.time(), "ship": ship, "space": space, "position": {**{k: pos[k] for k in ("body", "lat", "lon", "alt", "radius", "checked")}, "hdg": self._course,
                                  # False: read, and not counted (a first look, or out of reach of the last one)
                                  "counted": bool(self.position and self._pos_ok and self._pos_ok[0] is pos)} if pos else None, "size": list(size) if size else None, "scale": scale, "prepared": prep, "ms": ms,
                     "matched": matched,      # how many lines got their numbers by shape (glyphs.py); None: not tried
                     "server": server if seen["block"] else None,      # the game server's line (serverline.py)
                     "lines": len([x for x in (text or "").splitlines() if x.strip()]),
                     "block": seen["block"], "zones": seen["zones"][:6], "location": seen["location"] or seen["lz"],
                     "place": pid, "error": None,
                     "cut": position.cut_at_edge(text) if seen["block"] else False}
        if not pid:
            self.way = (self.way + 1) % len(WAYS)
        if not seen["block"]:
            self.misses += 1
            self.status = "no_text"
            self._clear()
            return None
        self.misses = 0
        self.status = "reading"
        if pid == self._last:
            if pid:
                self.place_id, self._at = pid, time.time()
                with self.tracker._lock:
                    self.tracker.screen = {"place_id": pid, "at": self._at}
            elif self.place_id:
                self._clear(keep_space=True)      # twice in a row the block names no place we know: the old one is over
        self._last = pid
        return pid

    def place_of(self, seen: dict, pos: dict | None = None) -> str | None:
        """The place a debug block names: the landing area on the location line when the place
        list has it and it lies where the zones say, else the deepest planet, moon, belt or
        station among the zones. `pos`: the exact position this same look read
        (position.body_position), for a location line the place list does not know."""
        area: str | None = None
        for zone in seen["zones"]:
            pid = self.places.named(zone) or self.places.hint(zone)
            if pid and (area is None or pid.count("/") > area.count("/")):
                area = pid
        # The location line: the name before "(LZ : ...)", else the landing zone's own name.
        spot = None
        for name in (seen.get("location"), seen.get("lz")):
            pid = self.places.named(name, self.places.system_of(area)) if name else None
            if not pid and name:
                # A name the place list does not have still says where it is (0.9.3): out at a
                # gas cloud in Nyx the line reads "Nyx_TSG_QVExtractionStation_005" and no zone
                # names the system, so without this the screen placed you nowhere and the last
                # place from Game.log (another system) stood.
                pid = self.places.hint(name)
            if not pid:
                continue
            if self.places.is_spot(pid):
                spot = pid
                break
            # The line can also name the moon or the system: one more zone.
            if area is None or (pid.count("/") > area.count("/") and self.places.within(pid, area)):
                area = pid
        if not spot:
            spot = self._spot_by_position(seen, area, pos)
        if spot and (area is None or self.places.within(spot, area) or self.places.kind(area) == "system"):
            return spot
        return area

    def _spot_by_position(self, seen: dict, area: str | None, pos: dict | None) -> str | None:
        """The landing area a location line names in a way the place list does not know, from
        where the player stands (0.30.1). On LIVE 4.10 some outposts have no English name and
        the line shows the game's own: "Pyro6 Outpost col m trdpst indy 001" at Canard View on
        Terminus. Only the planet came out of that, and the map said Terminus.

        The spot is the named one on the same body nearest to the exact position, within
        NEAR_SPOT_M, and never one further off than a spot without a name (Places.nearest_spot).
        What is found is remembered for the name, so a look that reads no position names it too;
        a look that does read one always decides by it.
        A line that names the planet, the moon or the system itself (out on open ground) is no
        landing area, and the zones naming a spot already settle it."""
        if area and self.places.is_spot(area):
            return None
        names = [n for n in (seen.get("location"), seen.get("lz")) if n]
        unknown = [n for n in names if self.places.kind(self.places.named(n)) not in AREA_KINDS]
        if not unknown:
            return None
        key = re.sub(r"\s+", " ", unknown[0]).strip().lower()
        if pos and (area is None or pos["body"] == area or self.places.within(area, pos["body"])):
            lat, lon = pos.get("exact") or (pos["lat"], pos["lon"])
            near = self.places.nearest_spot(pos["body"], lat, lon, pos["radius"], NEAR_SPOT_M)
            if near:
                if key not in self._spot_of_name and len(self._spot_of_name) >= SPOT_NAMES_MAX:
                    self._spot_of_name.pop(next(iter(self._spot_of_name)))
                self._spot_of_name[key] = near
            # A position that puts the player at no named spot wins over what the name gave
            # before: the game may use one such name for more than one building.
            return near
        known = self._spot_of_name.get(key)
        return known if known and (area is None or self.places.within(known, area)) else None

    def place_from_text(self, text: str | None) -> str | None:
        """What OCR returned → a place, or None. Only inside the debug block."""
        seen = read_debug_text(text)
        return self.place_of(seen) if seen["block"] else None


def _box(l: int, t: int, r: int, b: int, which: str = "box") -> tuple[int, int, int, int]:
    """The part of a window or picture that is read, in its top-right corner.

    "box": BOX pixels, where the block is on a real screen whatever the window's size
    (the game draws the debug text at one size in pixels). "corner": CORNER of the
    window and never less than BOX, for a screen that draws it larger.
    """
    w, h = r - l, b - t
    bw, bh = BOX
    if which == "corner":
        bw, bh = max(bw, w - int(w * CORNER[0])), max(bh, int(h * CORNER[3]))
    bw, bh = min(w, bw), min(h, bh)
    return r - bw, t, r, t + bh


def _lines_from_words(words: list[tuple[float, float, float, float, str]]) -> list[str]:
    """Text lines from the words the OCR found, each given as (x, y, width, height, text).

    The OCR groups words into lines itself, and gets it wrong on this text: where the
    picture behind the block changes it ends a line in the middle ("Zone:" on one line,
    "SolarSystem_... Pos: ..." on the next) or a word ("pl" "ayer"). The debug text is
    one face at one size on straight lines, so where the words stand says it better:
    words at the same height are one line, read from the left, and two words with no
    room for a space between them are one word. A word much taller than the rest is
    something else on the screen and gets a line of its own.
    """
    words = [w for w in words if str(w[4]).strip()]
    if not words:
        return []
    heights = sorted(w[3] for w in words)
    tall = heights[len(heights) // 2] or 1.0
    rows: list[list] = []                                   # [the line's middle, its words]
    apart: list[str] = []
    for w in sorted(words, key=lambda w: w[1] + w[3] / 2):
        if w[3] > tall * 1.8:
            apart.append(str(w[4]))
            continue
        mid = w[1] + w[3] / 2
        if rows and abs(mid - rows[-1][0]) <= tall * 0.5:
            rows[-1][1].append(w)
            rows[-1][0] += (mid - rows[-1][0]) / len(rows[-1][1])
        else:
            rows.append([mid, [w]])
    out: list[str] = []
    for _, row in rows:
        row.sort(key=lambda w: w[0])
        widths = sorted(w[2] / max(len(str(w[4])), 1) for w in row)
        letter = widths[len(widths) // 2] or 1.0
        text = str(row[0][4])
        for a, b in zip(row, row[1:]):
            text += ("" if b[0] - (a[0] + a[2]) < letter * 0.4 else " ") + str(b[4])
        out.append(text)
    return out + apart


# ---------------------------------------------------------------- Windows bits

def _game_rect() -> tuple[int, int, int, int] | None:
    """Screen rectangle of the game's client area, only while the game window is in front."""
    import psutil  # type: ignore
    import win32gui  # type: ignore
    import win32process  # type: ignore

    hwnd = win32gui.GetForegroundWindow()
    if not hwnd or win32gui.IsIconic(hwnd):
        return None
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    try:
        if psutil.Process(pid).name().lower() != "starcitizen.exe":
            return None
    except Exception:
        return None
    l, t, r, b = win32gui.GetClientRect(hwnd)
    x, y = win32gui.ClientToScreen(hwnd, (l, t))
    if r - l < 200 or b - t < 200:
        return None
    return x, y, x + (r - l), y + (b - t)


_BEHIND = {"hwnd": None, "searched": 0.0}
BEHIND_SEARCH_S = 10.0       # how often every window is gone through to find the game's


def _game_rect_behind(part=None) -> tuple[int, int, int, int] | None:
    """Screen rectangle of the game's client area while another window is in front: the
    game window is still showing (not minimized) and nothing lies over the corner the debug
    text is in. None otherwise.

    The corner must be the game's own: what is captured is the screen, and a picture of
    somebody else's debug text over that corner (a screenshot open in a chat window) would
    else be read as this member's place.

    `part`: what of the window must be the game's own, a function of its rectangle (miningread.py
    asks for the band round the crosshair); the corner when left out.
    """
    import psutil  # type: ignore
    import win32gui  # type: ignore
    import win32process  # type: ignore

    def is_game(hwnd) -> bool:
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            return psutil.Process(pid).name().lower() == "starcitizen.exe"
        except Exception:  # noqa: BLE001
            return False

    def showing(hwnd) -> bool:
        return bool(hwnd) and win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)

    hwnd = _BEHIND["hwnd"]
    if not (showing(hwnd) and is_game(hwnd)):
        hwnd = _BEHIND["hwnd"] = None
        if time.time() - _BEHIND["searched"] < BEHIND_SEARCH_S:
            return None
        _BEHIND["searched"] = time.time()
        found: list = []

        def each(h, _):
            if showing(h) and is_game(h):
                l, t, r, b = win32gui.GetClientRect(h)
                found.append(((r - l) * (b - t), h))
            return True

        win32gui.EnumWindows(each, None)
        if not found:
            return None
        hwnd = _BEHIND["hwnd"] = max(found)[1]
    l, t, r, b = win32gui.GetClientRect(hwnd)
    if r - l < 200 or b - t < 200:
        return None
    x, y = win32gui.ClientToScreen(hwnd, (l, t))
    rect = (x, y, x + (r - l), y + (b - t))
    # Nothing over the corner: the window found at a few spots of it must be the game's own.
    bl, bt, br, bb = part(rect) if part else _box(*rect, "corner")
    for fx, fy in ((0.05, 0.1), (0.5, 0.1), (0.95, 0.1), (0.5, 0.5), (0.05, 0.9), (0.95, 0.9)):
        at = win32gui.WindowFromPoint((int(bl + (br - bl - 1) * fx), int(bt + (bb - bt - 1) * fy)))
        if not at or win32gui.GetAncestor(at, 2) != hwnd:      # 2: GA_ROOT
            return None
    return rect


def _grab(box: tuple[int, int, int, int]) -> tuple[bytes, int, int]:
    import mss  # type: ignore

    l, t, r, b = box
    with mss.mss() as sct:
        shot = sct.grab({"left": l, "top": t, "width": r - l, "height": b - t})
        return bytes(shot.bgra), shot.width, shot.height


SOFT_FROM, SOFT_TO = 90, 190    # "soft": darker than the first is black, brighter than the second white
# "white": the same on the darkest of a pixel's three colours. Measured on two PTU 5.0 screens
# (29 Nov 2026): a daylight sky and a cyan nebula have a darkest colour of 60 to 120, the
# white text 230 and up.
WHITE_FROM, WHITE_TO = 140, 210
WARM_FROM, WARM_TO = 40, 130     # "warm": red less blue. Rock and sand lie below 60, an orange sign above 130


def _enlarge(pixels: bytes, w: int, h: int, max_side: int, scale: int = 2, prep: str = "none") -> tuple[bytes, int, int, int]:
    """The capture made ready for the OCR (BGRA in, BGRA out): enlarged `scale` times and
    prepared as `prep` says. Returned as it is when Pillow is missing, and never larger
    than the OCR takes.

    prep "none": only enlarged. "soft": the brightest of the three colours of each pixel,
    with everything dark made black and everything bright white, so the white, yellow and
    orange debug text stands on a flat black background instead of on the game's picture.
    "soft_inv": the same, black text on white.
    "white": the darkest of the three colours instead. "soft" fails on a bright picture: the
    brightest colour of a daylight sky or a nebula is as high as the text's, so the whole
    corner comes out white and the text is gone (it was read only with the game's menu up,
    which darkens the picture). White text is bright in all three colours and a blue sky or
    a cyan cloud is not, so on the darkest colour the text stands out again. The yellow and
    orange lines of the block are lost this way; no line the place or the position is read
    from is one of them. "white_inv": the same, black text on white.
    "warm_inv": how much more red than blue there is (0.63.4), black on white: an orange number
    stands alone in front of snow, cloud and sky, which have as much blue or more.
    """
    while scale > 1 and (w * scale > max_side or h * scale > max_side):
        scale -= 1
    if scale <= 1 and prep == "none":
        return pixels, w, h, 1
    try:
        from PIL import Image, ImageChops  # type: ignore
    except Exception:  # noqa: BLE001
        return pixels, w, h, 1
    bicubic = getattr(Image, "Resampling", Image).BICUBIC
    # Read as three colours plus an unused byte, never as RGBA: a capture's fourth byte is
    # often 0, and Pillow would weigh every pixel by that "alpha" and return a black picture.
    img = Image.frombuffer("RGB", (w, h), pixels, "raw", "BGRX", 0, 1)
    if prep == "none":
        big = img.resize((w * scale, h * scale), bicubic)
    else:
        r, g, b = img.split()
        white, warm = prep.startswith("white"), prep.startswith("warm")
        pick = ImageChops.darker if white else ImageChops.lighter
        light = ImageChops.subtract(r, b) if warm else pick(pick(r, g), b)
        if scale > 1:
            light = light.resize((w * scale, h * scale), bicubic)
        lo, hi = (WHITE_FROM, WHITE_TO) if white else (WARM_FROM, WARM_TO) if warm else (SOFT_FROM, SOFT_TO)
        light = light.point([0 if v <= lo else 255 if v >= hi else round((v - lo) * 255 / (hi - lo)) for v in range(256)])
        if prep.endswith("_inv"):
            light = ImageChops.invert(light)
        big = Image.merge("RGB", (light, light, light))
    return big.tobytes("raw", "BGRX"), w * scale, h * scale, scale


def _ocr_engine():
    from winrt.windows.globalization import Language  # type: ignore
    from winrt.windows.media.ocr import OcrEngine  # type: ignore

    engine = None
    try:
        engine = OcrEngine.try_create_from_language(Language("en-US"))
    except Exception:
        engine = None
    engine = engine or OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise RuntimeError("no OCR language installed")
    return engine


def _language_of(engine) -> str | None:
    try:
        return str(engine.recognizer_language.language_tag)
    except Exception:  # noqa: BLE001
        return None


def _max_side(engine) -> int:
    """The largest image side the OCR takes (10 000 px on current Windows)."""
    try:
        return int(type(engine).max_image_dimension)
    except Exception:  # noqa: BLE001
        return 4000


LINES_FROM = {"how": None, "why": None}     # how the last read got its lines: "words", or "engine" and why


async def _recognize(engine, pixels: bytes, w: int, h: int) -> str:
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap  # type: ignore
    from winrt.windows.security.cryptography import CryptographicBuffer  # type: ignore

    buf = CryptographicBuffer.create_from_byte_array(pixels)
    # A screen capture has no alpha: its fourth byte is unused and often 0, which must not
    # be read as "fully transparent".
    bmp = SoftwareBitmap.create_copy_from_buffer(buf, BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.IGNORE)
    result = await engine.recognize_async(bmp)
    try:
        words = []
        for line in result.lines:
            for word in line.words:
                box = word.bounding_rect
                words.append((float(box.x), float(box.y), float(box.width), float(box.height), str(word.text)))
        LINES_FROM.update(how="words", why=None)
        return "\n".join(_lines_from_words(words))
    except Exception as e:  # noqa: BLE001  (the words could not be had: the OCR's own lines will do)
        LINES_FROM.update(how="engine", why=f"{type(e).__name__}: {e}"[:160])
        return "\n".join(line.text for line in result.lines)


# ---------------------------------------------------------------- 7HillsLink.exe --screen-test [screenshot]

RE_PLACE_LINE = re.compile(r"z[o0]ne|\bp[o0]s\b|player|l[o0]cati[o0]n|\bLZ\b|planet|container|system", re.I)
RE_DIGITS = re.compile(r"[0-9øØ]")       # Windows reads a slashed zero as "ø"


def _no_numbers(line: str) -> str:
    """A read line without its numbers: every word that holds a decimal point or is made of
    digits becomes "#", and long runs of digits inside a name too. The words are what a
    test needs; the numbers in the debug block are positions."""
    out = []
    for word in line.split():
        if (RE_DIGITS.search(word) and re.search(r"[.,]", word)) or re.fullmatch(r"\W*[0-9øØ]{3,}[A-Za-z]{0,2}\W*", word):
            out.append("#")
        else:
            out.append(re.sub(r"\d{4,}", "#", word))
    return " ".join(out)[:120]


def _place_lines(text: str, places=None) -> tuple[list[str], int]:
    """(the read lines that bear on the place, numbers taken out; how many other lines).
    A line bears on the place when it has one of the block's own words for it or names a
    place on the list. The other lines of the debug block (session, shard, server, times)
    are nobody's business and are only counted."""
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    kept = [_no_numbers(x) for x in lines if RE_PLACE_LINE.search(x) or (places is not None and places.hint(x)) or any(ship_zone(w) for w in x.split())]
    return kept[:30], len(lines) - len(kept)


def check_screenshot(path: str | None) -> int:
    """Read the debug text exactly as the running client reads the screen (same boxes, same
    preparation, same Windows OCR call, on a worker thread), and say what it found.

    With a picture: a saved screenshot of the game window. For checking text recognition on a
    PC without the game, and for testing the built exe. Without one: the main screen as it is
    right now, whatever is in front (for a look with the game up, apart from the sharing
    setting and the "game window in front" rule).

    The answer is what the client would settle on: the first of WAYS that names a place.
    `matched` says what the matching by shape found (glyphs.py: the numbers of the system
    line, of the planet's line, of the "Radius:" line), which every way then reads with, and
    whether the game server's line and its frames a second were read (serverline.py), never
    what they say;
    `space_ocr` on a way says whether the OCR alone gave a position in space.
    `tried` lists how every way of reading went (both boxes, enlarged two and three times,
    each preparation) and how long it took, so the ways can be chosen from real screens.

    Prints one JSON object and writes the same to screen-test.json in the data folder (a
    windowed exe has no console to print to unless its output is piped). Of what was read
    it holds only the lines that bear on the place, with their numbers taken out, and the
    position worked out from them (body, latitude, longitude, height): no session or
    server name is written down. It goes nowhere.
    Exit code: 0 the text was read (whatever it said), 2 bad file, 3 Windows text recognition
    is not available here, 1 it failed.
    """
    import json

    from .location import Places, Tracker
    from .paths import data_dir

    out: dict = {"ok": False, "source": path or "the main screen"}
    code = 1

    def work() -> None:
        nonlocal code
        try:
            from PIL import Image  # type: ignore
            if path:
                img = Image.open(path).convert("RGB")
            else:
                import mss  # type: ignore
                with mss.mss() as sct:
                    shot = sct.grab(sct.monitors[1])
                    img = Image.frombytes("RGB", shot.size, bytes(shot.bgra), "raw", "BGRX")
                out["captured"] = list(img.size)
        except Exception as e:  # noqa: BLE001
            out["error"] = f"{'could not open the picture' if path else 'capturing the screen failed'}: {type(e).__name__}: {e}"
            code = 2 if path else 1
            return
        try:
            engine = _ocr_engine()
        except Exception as e:  # noqa: BLE001
            out["error"] = f"Windows text recognition is not available: {type(e).__name__}: {e}"
            code = 3
            return
        out["language"] = _language_of(engine)
        loop = asyncio.new_event_loop()
        limit = _max_side(engine)
        places = Places.load()
        reader = ScreenReader(Tracker(places), places)
        # The numbers matched by shape (glyphs.py), as the running client does once a look.
        began = time.perf_counter()
        corner = img.crop(_box(0, 0, *img.size, "box"))
        found = numbers_in(corner.tobytes("raw", "BGRX"), corner.width, corner.height, search=True)
        out["matched"] = {"ms": round((time.perf_counter() - began) * 1000), "system": bool(found and found["system"]),
                          "planet": bool(found and found["planet"]), "radius": bool(found and found["radius"]), "edge": _EDGE["px"],
                          "trouble": glyphs.TROUBLE["why"]}
        began = time.perf_counter()
        server = server_in(corner.tobytes("raw", "BGRX"), corner.width, corner.height)
        out["matched"].update(server=bool(server), server_fps=bool(server and server["fps"] is not None),
                              server_ms=round((time.perf_counter() - began) * 1000))

        def read(which: str, scale: int, prep: str) -> dict:
            crop = img.crop(_box(0, 0, *img.size, which))
            began = time.perf_counter()
            px, w2, h2, used = _enlarge(crop.tobytes("raw", "BGRX"), crop.width, crop.height, limit, scale, prep)   # what a screen capture hands over
            text = loop.run_until_complete(_recognize(engine, px, w2, h2))
            ms = round((time.perf_counter() - began) * 1000)
            ocr_space = bool(read_debug_text(text)["block"] and position.system_position(text))
            text, lines_matched = _with_numbers(text, found, places)
            text, named = with_names(text, found, places)
            lines_matched += named
            seen = read_debug_text(text)
            pos = position.body_position(text, places) if seen["block"] else None
            space = position.system_position(text) if seen["block"] else None
            return {"box": which, "scale": used, "prepared": prep, "ms": ms, "size": [w2, h2], "space": bool(space),
                    "space_ocr": ocr_space,      # ... and whether the OCR alone gave it, without the numbers matched by shape
                    "matched": lines_matched,
                    "position": {k: pos[k] for k in ("body", "lat", "lon", "alt", "checked")} if pos else None,
                    "lines": len([x for x in text.splitlines() if x.strip()]), "block": seen["block"], "zones": seen["zones"][:6],
                    "location": seen["location"] or seen["lz"], "place": reader.place_of(seen, pos) if seen["block"] else None, "text": text}

        try:
            looks = [read(*way) for way in WAYS]
        except Exception as e:  # noqa: BLE001
            out["error"] = f"reading the text failed: {type(e).__name__}: {e}"
            return
        out["lines_from"] = (LINES_FROM["how"] or "?") + (f" ({LINES_FROM['why']})" if LINES_FROM["why"] else "")
        # What the client settles on: the first way that names a place and reads numbers, else
        # the first that names a place, else the first that finds the block.
        best = (next((x for x in looks if x["place"] and (x["position"] or x["space"])), None)
                or next((x for x in looks if x["place"]), None) or next((x for x in looks if x["block"]), looks[0]))
        for _ in range(2):      # a place counts after two readings that agree
            reader.look(best["text"], size=tuple(best["size"]), scale=best["scale"], ms=best["ms"], prep=best["prepared"], matched=best["matched"])
        snap = reader.tracker.snapshot()
        kept, others = _place_lines(best["text"], places)
        # The exact position: what this way of reading gave, and how many of the ways gave one.
        out["position"] = best["position"]
        out["position_ways"] = sum(1 for x in looks if x["position"])
        out["ship"] = reader.ship          # the ship whose zone the text shows, when you are inside one
        import os
        if os.environ.get("SEVENHILLS_SCREEN_DEBUG") == "1":   # the build only: every line of a drawn picture
            every = [x for x in best["text"].splitlines() if x.strip()]
            out["debug_lines"] = every[:3] + ["..."] + every[-10:]
        out.update({"ok": True, **{k: best[k] for k in ("box", "scale", "prepared", "ms", "size", "lines", "block", "zones", "location", "place")},
                    "place_name": places.name_of(best["place"]) if best["place"] else None,
                    "confidence": snap["confidence"] if snap else None, "read": kept, "other_lines": others})
        code = 0
        # Every way of reading, for choosing among them: the reader's own first, then the rest.
        tried = [{k: v for k, v in x.items() if k not in ("text", "size", "block")} for x in looks]
        for which in ("box", "corner"):
            for scale in (2, 3):
                for prep in PREPS:
                    if (which, scale, prep) in WAYS:
                        continue
                    try:
                        x = read(which, scale, prep)
                    except Exception as e:  # noqa: BLE001
                        tried.append({"box": which, "scale": scale, "prepared": prep, "error": f"{type(e).__name__}: {e}"[:120]})
                        continue
                    if x["scale"] == scale:        # else: too large for the OCR at this size
                        tried.append({k: v for k, v in x.items() if k not in ("text", "size", "block")})
        out["tried"] = tried

    t = threading.Thread(target=work, name="screen-test")
    t.start()
    t.join()
    text = json.dumps(out, indent=1)
    try:
        (data_dir() / "screen-test.json").write_text(text, encoding="utf-8")
    except OSError:
        pass
    try:
        print(text, flush=True)
    except Exception:  # noqa: BLE001  (no console and no pipe)
        pass
    return code
