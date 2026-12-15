"""Where on a planet or moon the player is, from the `r_displayinfo` text on screen.

Next to the place (screen.py), the debug block gives a position inside each zone:

    Zone: OOC_Stanton_2a_Cellin Pos: -102.1047km -72.5157km -228.7069km
    Zone: SolarSystem_926655998358 Pos: -18987729.9791km -2708970.2118km -228.7069km
    ...
    Planet:OOC_Stanton_2a_Cellin  (Load Complete)
    Radius: 260000.000000 ElevationUnderCam: 748.671875 Altitude 1.714687
    XYPos: -116075.242613 -82437.771268 Page: 5 (-Z)

The line of the planet or moon is a position from that body's middle, in a frame that
turns with the body: the same spot on the ground always has the same numbers. From it
this module works out latitude, longitude and height.

From 0.9.0 the "SolarSystem" line is read too: the position in the solar system's own
frame, in km. It is what says where the player is in open space, away from any planet or
moon, so a bookmark or a waypoint can be saved there (7Net works out the nearest quantum
travel point from it). Session and server names are not read here.

Text recognition can misread a digit, and a wrong digit would put the player somewhere
else entirely. So a position counts only when it checks out against the rest of the
same screen:

  - the distance from the body's middle must equal Radius + ElevationUnderCam +
    Altitude from the "Radius:" line (a misread digit breaks this);
  - the side of the body named on the "XYPos:" line, "(-Z)", must be the side the
    position is on (a lost minus sign on the largest number breaks this);
  - screen.py then wants two readings in a row that lie close together (a lost minus
    sign on one of the smaller numbers breaks this, unless it is lost every time).

The course (which way the player is moving, as a compass bearing) is worked out by
screen.py from two positions at least 20 m apart; standing still keeps the last one.

What leaves the PC, and only while "Share exact position" is on: the body's place id,
latitude and longitude to five decimals (0.33.1; three before, some 5 to 10 m), the height
in metres above the body's radius, the course in whole degrees and the body's radius in km
to the metre (0.33.1; whole km before, so on a body whose radius is not a whole number of km
the radius plus the height could be up to 500 m off the real distance from the middle, which
put a member far off the ground in 7Net's 3D view of a place); and, from 0.9.0, the position
in the solar system's frame as three numbers in km to one decimal (`system_position`).
Nothing is written down on this PC, and 7Net keeps only the latest.
"""

from __future__ import annotations

import math
import re

# A number with its unit, as the block writes it ("-102.1047km", "-2089.02m"). The minus
# sign can come back as another dash; "km" as "krn" or "kn" and "m" as "n"; a zero as "ø"
# or "O"; a space after the decimal point.
_NUM = r"([-−–—~]?)\s?([0-9øØOo]+(?:[.,]\s?[0-9øØOo]+)?)\s?(km|krn|kn|k\s?m|m|n)\b"
RE_ZONE_POS = re.compile(r"Z[o0]ne\s*[^\w\s-]?\s*(\S.*?)\s+P[o0]s\s*[^\w\s-]?\s*(.*)$", re.I)
RE_NUM = re.compile(_NUM, re.I)
RE_DIGIT = re.compile(r"[0-9øØ]")
# What is left of a line after its two whole numbers: one more number with a decimal point,
# then at most three characters of a damaged unit ("k", "kr", "k|") and nothing else.
RE_CUT = re.compile(r"\s*([-−–—~]?)\s?([0-9øØOo]+[.,]\s?[0-9øØOo]+)\s?[^\s0-9]{0,3}\s*$")
_PLAIN = r"([-−–—~]?\s?[0-9øØOo]+(?:[.,][0-9øØOo]+)?)"
# The colon after a word can come back as any mark ("ElevationUnderCam?").
RE_RADIUS = re.compile(r"Radius\s*[^\w\s-]?\s*" + _PLAIN + r".*?Elevati[o0]nUnderCam\s*[^\w\s-]?\s*" + _PLAIN + r".*?Altitude\s*[^\w\s-]?\s*" + _PLAIN, re.I)
RE_CAMPOS = re.compile(r"CamP[o0]s\s+Planet\s+Z[o0]ne\s*[^\w\s-]?\s*" + _PLAIN + r"\s+" + _PLAIN + r"\s+" + _PLAIN, re.I)
CAM_SLACK_M = 100.0      # how far the camera's line may lie from a zone line whose unit was cut off
RE_PAGE = re.compile(r"Page\s*[:;.]?\s*\S+\s*[(\[{]\s*([-+−–—~])\s*([XYZ])\s*[)\]}]?", re.I)

TOLERANCE = 0.002        # the distance check: 0.2 % of the radius (about 500 m on a moon)
MIN_TOLERANCE_M = 150.0
MAX_ALT_FACTOR = 3.0     # further out than this many radii is not "on" the body


def _digits(s: str) -> str:
    return s.replace("ø", "0").replace("Ø", "0").replace("O", "0").replace("o", "0").replace(",", ".")


def _plain(s: str) -> float | None:
    s = _digits(s.replace(" ", ""))
    neg = s[:1] in "-−–—~"
    try:
        v = float(s.lstrip("-−–—~"))
    except ValueError:
        return None
    return -v if neg else v


def _decimals(digits: str) -> int:
    """How many digits stand after the decimal point of a number as it was read."""
    return len(re.sub(r"\s", "", digits).replace(",", ".").partition(".")[2])


def _cut_last(tail: str, found: list) -> tuple[str, str, str] | None:
    """The third number of a zone line whose unit was cut off at the screen's right edge.

    The block is drawn against the right edge, and in windowed mode at the screen's own size
    the window's frame pushes the last character of every line outside it: "25.6973km" is
    then read as "25.6973k", "25.6973kr" or "25.6973". The game writes metres with two
    decimals and kilometres with four, so the number alone says which it is. Anything else
    (a digit lost too) is no number.

    Four decimals can only be kilometres. Two decimals are metres only when no more than the
    unit is gone: a kilometre number that lost two digits as well looks the same and would
    be 1000 times too small. So _zone_lines keeps a "metres" guess only when another line of
    the same block shows four decimals (every line is cut by the same width), and
    body_position also holds a cut line against the "CamPos Planet Zone:" line.
    """
    if len(found) != 2:
        return None
    m = RE_CUT.match(tail[found[1].end():])
    if not m:
        return None
    unit = {2: "m", 4: "km"}.get(_decimals(m.group(2)))
    return (m.group(1), m.group(2), unit) if unit else None


def _zone_lines(text: str | None, unsure: bool = False) -> list[tuple[str, tuple[float, float, float], str | None]]:
    """Every "Zone: NAME Pos: x y z" line that has three numbers, as (name, metres, the unit
    worked out for a last number whose own was cut off: "km", "m" or None for a whole line).
    A "m" guess is left out unless the block shows that only units are cut (see _cut_last);
    `unsure` keeps it, for a caller that has another way to check it."""
    out = []
    for line in (text or "").splitlines():
        m = RE_ZONE_POS.search(line.strip())
        if not m:
            continue
        tail = m.group(2)
        found = list(RE_NUM.finditer(tail))
        nums = [f.groups() for f in found]
        last = _cut_last(tail, found)
        if last:
            nums.append(last)
        if len(nums) != 3:
            continue
        # Nothing but the three numbers may stand after "Pos:" (0.10.4). A number the reader
        # split in two ("-23382 170.5km", or a letter where a digit was) leaves digits over,
        # and its tail alone used to be taken for the number: 170 km where it said
        # -23 382 170 km. The "Root" line is misread the same way, so it did not catch it.
        rest, at = "", 0
        for f in found:
            rest, at = rest + tail[at:f.start()], f.end()
        if not last:
            rest += tail[at:]
        if RE_DIGIT.search(rest):
            continue
        xyz = []
        for sign, digits, unit in nums:
            try:
                v = float(_digits(digits.replace(" ", "")))
            except ValueError:
                break
            metres = unit.lower().replace(" ", "") in ("m", "n")
            # The game writes metres with two decimals and kilometres with four: any other
            # shape is a misread number.
            if _decimals(digits) != (2 if metres else 4):
                break
            if not metres:
                v *= 1000.0
            xyz.append(-v if sign else v)
        if len(xyz) == 3:
            out.append((m.group(1), (xyz[0], xyz[1], xyz[2]), last[2] if last else None))
    if not unsure and not any(cut == "km" for _, _, cut in out):
        out = [line for line in out if line[2] != "m"]
    return out


def zone_positions(text: str | None) -> list[tuple[str, tuple[float, float, float]]]:
    """Every "Zone: NAME Pos: x y z" line that has three numbers, as (name, metres)."""
    return [(name, xyz) for name, xyz, _ in _zone_lines(text)]


def cut_at_edge(text: str | None) -> bool:
    """Whether the block's lines are cut off at the right edge of the screen (a zone line's
    last unit had to be worked out). The window then says so: borderless or fullscreen
    shows the whole text."""
    return any(cut for _, _, cut in _zone_lines(text, unsure=True))


def cam_position(text: str | None) -> tuple[float, float, float] | None:
    """The "CamPos Planet Zone: x y z" line: the same spot as the planet's zone line, in
    metres and without units, so a cut right edge costs it decimals but never a unit."""
    for line in (text or "").splitlines():
        m = RE_CAMPOS.search(line)
        if m:
            vals = [_plain(g) for g in m.groups()]
            if None not in vals:
                return vals[0], vals[1], vals[2]   # type: ignore[return-value]
    return None


def radius_line(text: str | None) -> tuple[float, float, float] | None:
    """(radius, elevation of the ground, height above the ground) in metres, from the "Radius:" line."""
    for line in (text or "").splitlines():
        m = RE_RADIUS.search(line)
        if m:
            vals = [_plain(g) for g in m.groups()]
            if None not in vals and vals[0] and vals[0] > 1000:
                return vals[0], vals[1], vals[2]   # type: ignore[return-value]
    return None


def page_side(text: str | None) -> tuple[int, int] | None:
    """The side of the body the "XYPos:" line names: (axis 0-2, sign +1 or -1)."""
    for line in (text or "").splitlines():
        m = RE_PAGE.search(line)
        if m:
            return "XYZ".index(m.group(2).upper()), 1 if m.group(1) == "+" else -1
    return None


def lat_lon(x: float, y: float, z: float) -> tuple[float, float, float]:
    """(latitude, longitude in degrees, distance from the middle) of a point in the body's frame."""
    r = math.sqrt(x * x + y * y + z * z)
    return math.degrees(math.asin(max(-1.0, min(1.0, z / r)))), math.degrees(math.atan2(y, x)), r


def body_position(text: str | None, places) -> dict | None:
    """The position the debug block gives, or None when it gives none that checks out.

    {"body": place id of the planet or moon, "lat", "lon" (degrees), "alt" (metres above
    the body's radius), "radius" (metres, for comparing two readings; not sent),
    "checked": which checks it passed}. `places` is location.Places.
    """
    rad = radius_line(text)
    if not rad:
        return None
    radius, elevation, altitude = rad
    lines = _zone_lines(text, unsure=True)
    narrow = any(c == "km" for _, _, c in lines)     # only units are cut: a two-decimal number is metres
    cam = cam_position(text)
    for name, (x, y, z), cut in lines:
        pid = places.named(name) or places.hint(name)
        if not pid or places.kind(pid) not in ("planet", "moon"):
            continue
        # The camera's line says the same spot in metres. Where it was read and checks out
        # itself (it lies as far from the middle as the "Radius:" line says), the zone line
        # must agree with it (0.10.4: for every line, before only for a cut one). A camera
        # line that does not check out was misread itself and says nothing.
        tol = max(MIN_TOLERANCE_M, radius * TOLERANCE)
        cam_ok = bool(cam) and abs(math.sqrt(sum(c * c for c in cam)) - (radius + elevation + altitude)) <= tol
        if cam_ok and max(abs(a - b) for a, b in zip((x, y, z), cam)) > CAM_SLACK_M:
            return None
        if cut == "m" and not (cam_ok or narrow):
            # A "metres" guess for a cut unit needs something that confirms it.
            return None
        lat, lon, dist = lat_lon(x, y, z)
        if dist <= 0 or dist > radius * MAX_ALT_FACTOR:
            return None
        if abs(dist - (radius + elevation + altitude)) > max(MIN_TOLERANCE_M, radius * TOLERANCE):
            return None
        checked = ["distance"]
        side = page_side(text)
        if side:
            axis, sign = side
            v = (x, y, z)
            # Only when that axis clearly is the largest: near an edge of a side either may be named.
            others = max(abs(c) for i, c in enumerate(v) if i != axis)
            if abs(v[axis]) > others * 1.05 and (v[axis] > 0) != (sign > 0):
                return None
            if abs(v[axis]) >= others * 0.95:
                checked.append("side")
        # Five decimals (0.33.1): well under a metre, for a member inside a place's 3D map.
        # "agl" (0.34.1): the screen's own Altitude, the height above the ground under you. 7Net's
        # 3D view of a place stands you that high over the place's ground, instead of comparing
        # distances from the body's middle with the game files' height of the place, which the
        # live terrain does not always match (members drawn under the ground at Pyro IV outposts).
        return {"body": pid, "lat": round(lat, 5), "lon": round(lon, 5), "alt": round(dist - radius), "radius": radius, "checked": checked,
                "agl": round(altitude, 1),
                "exact": (lat, lon)}     # unrounded, for the course between two readings; not sent
    return None


RE_SYSTEM = re.compile(r"^S[o0]lar\s?System", re.I)
SYSTEM_MAX_KM = 1e9            # further from the star than this is not a position
ROOT_SLACK_M = 1000.0          # the "Root" line repeats the system line: they must agree


def system_position(text: str | None) -> dict | None:
    """Where the player is in the solar system's own frame, from the "SolarSystem" zone line,
    or None when the block has none that checks out: {"x", "y", "z"} in km to one decimal,
    "checked": which checks it passed, "zone": the digits of the line's name.

    The block usually repeats the same numbers on a "Root" line. When it is there the two
    must agree, which catches a misread digit; screen.py also wants two readings in a row
    that lie close together.
    """
    system = root = zone = None
    for name, xyz in zone_positions(text):
        if RE_SYSTEM.match(name.strip()):
            if system is None:
                system, zone = xyz, name.strip()
        elif name.strip().lower() == "root":
            root = root or xyz
    if not system or max(abs(v) for v in system) / 1000.0 > SYSTEM_MAX_KM:
        return None
    checked = []
    if root is not None:
        if max(abs(a - b) for a, b in zip(system, root)) > ROOT_SLACK_M:
            return None
        checked.append("root")
    # "zone": the line's own name, e.g. SolarSystem_926655998358. Its number differs per system
    # (and per patch), which is how screen.py tells which system the numbers belong to.
    return {"x": round(system[0] / 1000.0, 1), "y": round(system[1] / 1000.0, 1), "z": round(system[2] / 1000.0, 1),
            "checked": checked, "zone": re.sub(r"\D", "", zone or "")}


def space_apart_km(a: dict, b: dict) -> float:
    """Kilometres between two positions in the solar system's frame."""
    return math.sqrt((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2 + (a["z"] - b["z"]) ** 2)


def apart_m(a: dict, b: dict) -> float:
    """Roughly how far apart two positions on the same body are, in metres."""
    radius_m = float(a.get("radius") or b.get("radius") or 300000.0)
    la, lb = math.radians(a["lat"]), math.radians(b["lat"])
    c = math.sin(la) * math.sin(lb) + math.cos(la) * math.cos(lb) * math.cos(math.radians(a["lon"] - b["lon"]))
    ground = math.acos(max(-1.0, min(1.0, c))) * (radius_m + max(0.0, min(a["alt"], b["alt"])))
    return math.hypot(ground, a["alt"] - b["alt"])


def bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    """The compass course from one (lat, lon) to another on the same body, 0-360, 0 = towards
    the body's north pole, 90 = east."""
    la, lb, dl = math.radians(a[0]), math.radians(b[0]), math.radians(b[1] - a[1])
    y = math.sin(dl) * math.cos(lb)
    x = math.cos(la) * math.sin(lb) - math.sin(la) * math.cos(lb) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def ground_m(a: tuple[float, float], b: tuple[float, float], radius_m: float) -> float:
    """Metres along the ground between two (lat, lon) on a body of this radius."""
    la, lb = math.radians(a[0]), math.radians(b[0])
    c = math.sin(la) * math.sin(lb) + math.cos(la) * math.cos(lb) * math.cos(math.radians(a[1] - b[1]))
    return math.acos(max(-1.0, min(1.0, c))) * radius_m
