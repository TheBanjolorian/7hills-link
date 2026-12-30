"""Where is the player? Read from the game's Game.log, turned into one place.

The game writes Game.log next to its exe (for example ...\\StarCitizen\\LIVE\\Game.log).
These lines say where you are:

  <Join PU> ... shard[...]                      the shard you joined (a new session)
  <Update Inventory Location> ... Landing [a] -> [b]. Location [c] -> [d]
                                                the game's own number for the place you
                                                are in, written at login and every time
                                                you cross into another one; b is the
                                                landing area you stand in, or 0
  <RequestLocationInventory> ... Location[RR_P6_LEO]
                                                that landing area by its own name
  <Calculate Route> ... Projected Start Location is Daymar for route to ...
                                                where the ship you plot a route on is
  planet cells: 152 ... name: OOC_Stanton_2b_Daymar
                                                every ten minutes: the planet or moon
                                                whose ground is loaded around you
  Added notification "Entered X Jurisdiction"   a planet company's space, or none
  Added notification "Entering/Leaving Armistice Zone"
  <Planet CPU Maps Loaded> Planet '...'         a planet or moon being loaded (not in
  ATC '..._Port_Lawful-Orison'                  every build): alone it means you are
                                                close to it; a port's ATC waking up

The location number is the backbone. A number is the same place on every shard, so
data/location_ids.json lists the ones seen so far, and every pair the log itself
gives (a number with a landing area's name, or with a route's start location) is
remembered in locations.json in the client's data folder. A number nobody has named
yet keeps the planet or system you came from: you only reach another planet through
the system's open space, which has a number of its own.

From these the tracker keeps one place, from most to least precise: the landing
area you stand in (city, station, rest stop, gateway), the planet, moon or belt you
are at, a planet company's jurisdiction, the system.

Travel: Game.log says which target you plotted on a ship and when that ship
arrived, both with the ship's id. It has no line for the jump itself, so what is
sent is the route ("plotted a route to Crusader on the ship I fly"), never "in
quantum now": 7Net takes that from the ship's telemetry. The "Quantum Travel
Calibration ..." notices are not used: they go to the whole party wherever each
member is, and the arrival lines of other ships nearby are ignored.

Only the place id from places.json is sent to 7Net, with how sure it is, the shard,
the game's location number, the jurisdiction's name, the route's two ends as place
ids and one short line about the newest event. Never log lines, never another
player's name. The exact position on a planet or moon (position.py, read from the
screen) goes with it only when the member turned on "Share exact position". While the
debug text is on screen, the game server's number, the players on it and on the shard and
its frames a second go too (serverline.py).
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from collections import Counter as _count
from datetime import datetime, timezone
from pathlib import Path

from .log import log
from .paths import data_dir, resource
from .wording import Words

BURST_S = 3.0           # planets loaded this close together are streaming, not where you are
PORT_HINT_S = 600.0     # an ATC hint counts for this long when you then land or enter armistice
ROUTE_FORGET_S = 900.0  # a plotted route with no arrival is forgotten after this long
LEFT_NEAR_S = 120.0     # "just outside the station you left" counts for this long
POS_STALE_S = 15.0      # an exact position read from the screen counts for this long
# Radio shadow (0.12.2): when the debug text can no longer be read, the last position is sent
# on, with when it was read, for this long. 7Net draws it as "radio shadow · last known".
POS_KEEP_S = 300.0      # on a planet or moon
SPACE_KEEP_S = 120.0    # in open space, where a ship is far away after two minutes
# The game server (serverline.py). The numbers on its line are new at every look, and each change
# would be an upload of its own: on the same server they are sent on this often.
SERVER_EVERY_S = 30.0
SERVER_KEEP_S = 600.0   # how long the last reading counts once the line can no longer be read; its age goes with it

RE_TS = re.compile(r"^<(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z>")
RE_JOIN = re.compile(r"<Join PU>.*?shard\[([^\]]+)\]")
RE_PLANET = re.compile(r"<Planet CPU Maps Loaded> Planet '([^']+)'")
RE_NOTICE = re.compile(r'<SHUDEvent_OnNotification> Added notification "([^"]*)')
RE_ATC = re.compile(r"<ATC_Reset_VehiclesBeingStoredCleared> ATC '([^']+)'")
RE_INV = re.compile(r"<Update Inventory Location>.*?Landing \[(\d+)\] -> \[(\d+)\]\. Location \[(\d+)\] -> \[(\d+)\]")
RE_JURIS = re.compile(r"^Entered (.+?) Jurisdiction", re.I)
RE_LOCINV = re.compile(r"<RequestLocationInventory> Player\[[^\]]*\] requested inventory for Location\[([^\]]+)\]")
# A ship's navigation: "| NOT AUTH | AEGS_Idris_M_900000000001[900000000001]|CSCItemNavigation::CalculateRoute|text".
RE_NAV = re.compile(r"\|\s*([A-Za-z0-9_]+)\[\d+\]\|CSCItemNavigation::(\w+)\|(.*)$")
RE_NAV_SELECT = re.compile(r"selected point (\S+) as their destination")
# Leaving the pilot seat (0.42.0): "CVehicleMovementBase::ClearDriver: Local client node [204710975110]
# releasing control token for 'AEGS_Idris_M_1010460158846' [1010460158846]". Checked against the
# telemetry's own seat events on 2026-12-20: 9 of 9 came about 2.5 s before the pilot seat was left;
# other seats write nothing, and Game.log has no line at all when a player sits down.
RE_CLEAR_DRIVER = re.compile(r"CVehicleMovementBase::ClearDriver: Local client node \[\d+\] releasing control token for '([A-Za-z0-9_]+)'")
# The player's own navigation in a ship: only these name the ship they are in. Other lines
# (OnQuantumDriveArrived, route data) can be about ships nearby.
NAV_OWN = ("OnPlayerSelectedQuantumTarget", "OnPlayerRequestFuelToQuantumTarget")
LOG_SHIP_KEEP_S = 2700.0   # the ship from Game.log counts this long after the last line about it
RE_NAV_START = re.compile(r"Projected Start Location is (.+?) for route to destination (\S+)")
RE_CELLS = re.compile(r"planet cells:\s*(\d+)\s.*?name:\s*(\S+)")
# Gateway stations and jump-point quantum targets: RR_JP_PyroStanton, rs_ext_pyro-stan_jp1.
RE_RR_JP = re.compile(r"^RR_JP_([A-Z][a-z]+)([A-Z][a-z]+)")
RE_EXT_JP = re.compile(r"^rs_ext_([a-z]+)-([a-z]+)_jp", re.I)
SYSTEMS = ("stanton", "pyro", "nyx", "castra", "magnus", "terra")

# Jurisdiction notice → the planet whose company it is.
JURISDICTION = {
    "hurston dynamics": "Hurston",
    "crusader industries": "Crusader",
    "arccorp": "ArcCorp",
    "microtech": "microTech",
}
# Jurisdictions that only exist in one system (seen in real sessions). "UEE" and
# "Ungoverned" exist in several, so they say nothing about the system.
JURISDICTION_SYSTEM = {
    "rough & ready": "pyro",
    "people's alliance": "nyx",
}

# One spot you stand in or at, as opposed to a planet, a moon, a belt or a whole system.
SPOT_KINDS = frozenset({"city", "station", "jump", "landingzone", "outpost", "settlement", "facility", "shelter",
                        "landmark", "bunker", "cave", "wreck", "derelict"})
AREA_KINDS = frozenset({"system", "planet", "moon", "belt", "cloud", "cluster"})


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


_LOOSE = str.maketrans("01l", "oii")


def _loose(s: str) -> str:
    """_norm with the characters a screen reading mixes up made the same: o and 0, and l, 1
    and I. Windows text recognition reads the zone "pyro6" as "pyr06"."""
    return _norm(s).translate(_LOOSE)


# A ship or ground vehicle as the game names one of them: maker, model, the entity's number
# (AEGS_Gladius_955474563856). Game.log, the game telemetry and the debug text's zone line all
# use this same name for the same ship.
RE_ENTITY = re.compile(r"(?<![A-Za-z0-9_])([A-Z]{3,5}(?:_[A-Za-z0-9]+)+?_(\d{9,15}))(?![A-Za-z0-9_])")
ENTITIES_MAX = 4000
_DIGITS = str.maketrans("OoQDlIiSsBZz", "000011155822")


def ship_zone(zone: str) -> tuple[str, str] | None:
    """(name, number) when a zone line of the debug text names a ship: "AEGS Gladius
    955474563856" (the reading often loses the underscores) → ("AEGS_Gladius_955474563856",
    "955474563856"). Letters the reading put among the digits are put right. None for any
    other zone (a planet, an object container, the solar system, Root)."""
    parts = [p for p in re.split(r"[\s_]+", (zone or "").strip()) if p]
    if len(parts) < 3 or not re.fullmatch(r"[A-Z]{3,5}", parts[0]):
        return None
    number = parts[-1].translate(_DIGITS)
    if not re.fullmatch(r"\d{9,15}", number) or not all(re.fullmatch(r"[A-Za-z0-9]+", p) for p in parts[1:-1]):
        return None
    return "_".join([*parts[:-1], number])[:80], number


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _plain(name: str) -> str:
    """A game name for a landing area we have no place for: Outpost_OLP_Stanton2b_Lamina → Outpost OLP Stanton2b Lamina."""
    return re.sub(r"[_]+", " ", name).strip()[:60]


def _ts(line: str) -> float | None:
    m = RE_TS.match(line)
    if not m:
        return None
    try:
        return datetime.fromisoformat(m.group(1) + "+00:00").timestamp()
    except ValueError:
        return None


class Places:
    """The place list (data/places.json, the same file 7Net uses)."""

    def __init__(self, places: list[dict]) -> None:
        # Every spot with a point on its planet or moon, named or not, by body: for telling which
        # spot an exact position stands at (nearest_spot). An unnamed one (a cave, a bunker) is
        # kept here only so that a point next to it is not put at a named outpost further off.
        self.geo_spots: dict[str, list[tuple[str | None, float, float]]] = {}
        for p in places:
            geo = p.get("geo")
            if p.get("parent") and isinstance(geo, list) and len(geo) == 2 and p["kind"] in SPOT_KINDS:
                self.geo_spots.setdefault(p["parent"], []).append((None if p.get("unnamed") else p["id"], float(geo[0]), float(geo[1])))
        # The list also holds spots the game files place but do not name (hundreds of "Cave",
        # `unnamed` on the place). They are for 7Net's map only: nothing here can tell one
        # from another, so they are never reported.
        places = [p for p in places if not p.get("unnamed")]
        self.by_id = {p["id"]: p for p in places}
        # Planets and moons match the name the game uses for them exactly
        # (OOC_Stanton_2a_Cellin, pyro5a, Nyx1, ...).
        self.bodies: dict[str, str] = {}
        # Ports match as part of a longer name (ATC_DataManager_Port_Lawful-Orison):
        # cities, stations and rest stops, longest first, at least 5 letters.
        ports: list[tuple[str, str]] = []
        named_ports: list[tuple[str, str]] = []
        for p in places:
            keys = [_norm(k) for k in p.get("match", [])]
            if p["kind"] in ("planet", "moon"):
                for k in keys:
                    self.bodies.setdefault(k, p["id"])
            if p["kind"] in ("city", "station") or (p["kind"] == "lpoint" and p.get("station")):
                for k in keys:
                    if len(k) >= 5:
                        ports.append((k, p["id"]))
                    if len(k) >= 4:
                        named_ports.append((k, p["id"]))
        # The same names as a misread shows them (_loose). A reading that could be two bodies
        # names neither.
        loose: dict[str, set[str]] = {}
        for k, pid in self.bodies.items():
            if len(k) >= 4:
                loose.setdefault(_loose(k), set()).add(pid)
        self.loose_bodies = {k: next(iter(v)) for k, v in loose.items() if len(v) == 1}
        self.ports = sorted(ports, key=lambda kv: -len(kv[0]))
        # Landing-area names are short and exact (RR_P6_LEO): the 4-letter keys count there.
        self.named_ports = sorted(named_ports, key=lambda kv: -len(kv[0]))
        self.planets_by_name = {_norm(p["name"]): p["id"] for p in places if p["kind"] == "planet"}
        # Any place by its name or a match key ("Daymar", "Ruin Station", "Nyx System").
        # A name several places share ("Derelict Outpost") names none of them. (Places with
        # match keys of their own, such as the two Pyro Gateways, are told apart by those.)
        shared = {n for n, c in _count(_norm(p["name"]) for p in places if not p.get("match")).items() if c > 1}
        self.by_name: dict[str, str] = {}
        for p in places:
            for k in [p["name"], *p.get("match", [])]:
                if _norm(k) in shared and k == p["name"] or p["kind"] == "jump" and k not in p.get("match", []):
                    continue
                self.by_name.setdefault(_norm(k), p["id"])
        # Two systems have a gateway of the same name (5.0: "Nyx Gateway" stands in Stanton and in Pyro). By its name alone
        # it is the one that has the name as a match key; named() takes the system one is in.
        self.gateways: dict[tuple[str, str], str] = {}
        for p in places:
            if p["kind"] == "jump":
                self.by_name.setdefault(_norm(p["name"]), p["id"])
                self.gateways[(p["id"].split("/", 1)[0], _norm(p["name"]))] = p["id"]
        # A belt by the first word of its name ("Keeger" in AsteroidClusterBase_Nyx_Social_Keeger_004).
        words: dict[str, list[str]] = {}
        for p in places:
            if p["kind"] in ("belt", "cloud", "cluster"):
                w = _norm(p["name"].split()[0]) if p["name"].split() else ""
                if len(w) >= 5:
                    words.setdefault(w, []).append(p["id"])
        self.words = {w: ids[0] for w, ids in words.items() if len(ids) == 1}
        self.systems = {_norm(p["name"]): p["id"] for p in places if p["kind"] == "system"}

    @classmethod
    def load(cls, path: Path | None = None) -> "Places":
        path = path or resource("data", "places.json")
        return cls(json.loads(Path(path).read_text(encoding="utf-8"))["places"])

    def body(self, game_name: str) -> str | None:
        return self.bodies.get(_norm(game_name))

    def misread_body(self, text: str) -> str | None:
        """The planet or moon a misread name stands for ("pyr06" → Terminus), when only one fits."""
        return self.loose_bodies.get(_loose(text))

    def port(self, text: str) -> str | None:
        t = _norm(text)
        return next((pid for k, pid in self.ports if k in t), None)

    def gateway(self, text: str) -> str | None:
        """RR_JP_PyroStanton (the station in Pyro towards Stanton) or rs_ext_pyro-stan_jp1 → pyro/jump-stanton."""
        m = RE_RR_JP.match(text) or RE_EXT_JP.match(text)
        if not m:
            return None
        a, b = (s.lower() for s in m.groups())
        here = next((s for s in SYSTEMS if s.startswith(a)), None)
        there = next((s for s in SYSTEMS if s.startswith(b)), None)
        pid = f"{here}/jump-{there}" if here and there else None
        return pid if pid in self.by_id else None

    def named(self, text: str, system: str | None = None) -> str | None:
        """A place from a name the game writes: a gateway, a port inside a longer name, a planet or moon, any place name.
        system: the one the player is in, for a gateway whose name two systems have."""
        text = text.strip()
        if not text:
            return None
        n = _norm(text)
        if n.endswith("system") and n[:-6] in self.by_id:
            return n[:-6]
        port = next((pid for k, pid in self.named_ports if k in n), None)
        return self.gateway(text) or port or self.gateways.get((system or "", n)) or self.bodies.get(n) or self.by_name.get(n) or self.misread_body(n)

    def hint(self, name: str) -> str | None:
        """The moon, planet, belt or system a longer game name sits in.

        Outpost_OLP_Stanton2b_Lamina → Daymar, AsteroidClusterBase_Nyx_Social_Keeger_004 →
        Keeger Belt, Nyx_TSG_QVExtractionStation_038 → Nyx, "OOC Stanton 2c Yela" (the
        screen, underscores lost) → Yela. The deepest place wins.
        """
        tokens = [t for t in re.split(r"[^A-Za-z0-9]+", name or "") if t]
        best: str | None = None
        for t in tokens + [a + b for a, b in zip(tokens, tokens[1:])]:
            n = _norm(t)
            pid = self.bodies.get(n) or self.words.get(n) or self.systems.get(n)
            if not pid and len(n) >= 4:
                q = self.by_name.get(n)
                if q and self.by_id[q]["kind"] in AREA_KINDS:
                    pid = q
            if pid and (best is None or pid.count("/") > best.count("/")):
                best = pid
        if best is None:
            # Nothing fits as written: the same words as a screen reading may have misread them.
            for t in tokens + [a + b for a, b in zip(tokens, tokens[1:])]:
                pid = self.misread_body(t)
                if pid and (best is None or pid.count("/") > best.count("/")):
                    best = pid
        return best

    def outpost(self, name: str) -> str | None:
        """An outpost from its landing-area name: Stanton2b_ShubinMining_SCD1 → Shubin Mining
        Facility SCD-1 on Daymar. The moon or planet comes from the name (hint); the outpost
        is the one place on it whose name holds every other word of the landing name. None
        unless exactly one fits and the words are telling enough (6 letters together, one of
        them 4 or more), not counting words that no place on the body has in its name."""
        body = self.hint(name)
        if not body or self.kind(body) not in ("planet", "moon"):
            return None
        tokens = []
        for t in re.split(r"[^A-Za-z0-9]+", name or ""):
            n = _norm(t)
            if not n or n in ("outpost", "olp", "paf") or self.bodies.get(n) or self.systems.get(n):
                continue
            # "ShubinMining" is two words run together.
            tokens += [_norm(w) for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", t)] if re.search(r"[a-z][A-Z]", t) else [n]
        tokens = [t for t in tokens if t]
        spots = [p for p in self.by_id.values() if p.get("parent") == body and self.is_spot(p["id"])]
        # A word no place on the body has in its name is the game's word for the kind of place
        # ("IndyMiner" in Stanton2a_IndyMiner_TramMyers): it says nothing about which one.
        telling = [t for t in tokens if any(t in _norm(p["name"]) for p in spots)]
        if sum(len(t) for t in telling) < 6 or not any(len(t) >= 4 for t in telling):
            return None
        fits = [p["id"] for p in spots if all(t in _norm(p["name"]) for t in telling)]
        return fits[0] if len(fits) == 1 else None

    def nearest_spot(self, body: str, lat: float, lon: float, radius_m: float, within_m: float) -> str | None:
        """The named spot an exact position on a planet or moon stands at: the spot on that body
        nearest to it, when that one is named and no further than `within_m` along the ground.
        None when the nearest is a spot without a name (a cave, a bunker) or nothing is that near.

        For a landing area the game names in a way the place list does not know (0.30.1: on
        LIVE 4.10 the location line at Canard View on Terminus reads "Pyro6 Outpost col m trdpst
        indy 001", the game's own name for the building, no English name at all)."""
        best: tuple[float, str | None] | None = None
        la = math.radians(lat)
        for pid, plat, plon in self.geo_spots.get(body, ()):
            lb = math.radians(plat)
            c = math.sin(la) * math.sin(lb) + math.cos(la) * math.cos(lb) * math.cos(math.radians(lon - plon))
            d = math.acos(max(-1.0, min(1.0, c))) * radius_m
            if best is None or d < best[0]:
                best = (d, pid)
        return best[1] if best and best[0] <= within_m else None

    def kind(self, pid: str | None) -> str | None:
        p = self.by_id.get(pid) if pid else None
        return p["kind"] if p else None

    def is_spot(self, pid: str | None) -> bool:
        """A landing area (city, station, rest stop, gateway, outpost ...), not a planet, moon, belt or system."""
        p = self.by_id.get(pid) if pid else None
        return bool(p and (p["kind"] in SPOT_KINDS or (p["kind"] == "lpoint" and p.get("station"))))

    def name_of(self, pid: str | None) -> str | None:
        p = self.by_id.get(pid) if pid else None
        return p["name"] if p else None

    def system_of(self, pid: str | None) -> str | None:
        return pid.split("/", 1)[0] if pid else None

    def within(self, pid: str | None, area: str | None) -> bool:
        return bool(pid and area and (pid == area or pid.startswith(area + "/")))

    def path_names(self, pid: str | None) -> list[str]:
        out = []
        while pid:
            p = self.by_id.get(pid)
            if not p:
                break
            out.insert(0, p["name"])
            pid = p.get("parent")
        return out


class LocationTable:
    """The game's location numbers and the place each one is.

    `seed` ships with the client (data/location_ids.json). `learnt` is what this PC's
    own Game.log has shown, kept in locations.json in the data folder: a landing
    area's number with its name (certain, and it wins over the seed), or the number
    you were in when a route's start location named a planet, moon or a system's
    open space (used only for numbers nothing else names).

    An entry is {"place": id} plus "near": true for the space around a station and
    "name" for a landing area that is not on the place list (its place is then the
    moon, belt or system it sits in).
    """

    MAX_LEARNT = 3000
    MAX_SHARED = 20000
    SHARED_MIN_MEMBERS = 2

    def __init__(self, seed: dict | None = None, learnt: dict | None = None, path: Path | None = None,
                 shared: dict | None = None, shared_path: Path | None = None) -> None:
        self.seed: dict[str, dict] = dict(seed or {})
        self.learnt: dict[str, dict] = dict(learnt or {})
        self.path = path
        # What every member's client learnt, merged by 7Net (0.15.0): {"generation", "revision", "ids"}.
        sh = shared or {}
        self.shared: dict[str, dict] = {str(k): v for k, v in (sh.get("ids") or {}).items() if isinstance(v, dict) and isinstance(v.get("place"), str)}
        self.shared_gen: int | None = sh.get("generation") if isinstance(sh.get("generation"), int) else None
        self.shared_rev: int | None = sh.get("revision") if isinstance(sh.get("revision"), int) else None
        self.shared_path = shared_path
        # Learnt numbers not yet reported to 7Net (all of them after a start or a reset).
        self.unsent: set[str] = set(self.learnt)
        self._lock = threading.RLock()

    @classmethod
    def load(cls, path: Path | None = None) -> "LocationTable":
        """The shipped numbers plus what this PC has learnt (path: locations.json in the data folder)."""
        try:
            seed = json.loads(resource("data", "location_ids.json").read_text(encoding="utf-8")).get("ids") or {}
        except (OSError, ValueError, AttributeError):
            seed = {}
        path = path or (data_dir() / "locations.json")
        try:
            learnt = json.loads(Path(path).read_text(encoding="utf-8")).get("ids") or {}
        except (OSError, ValueError, AttributeError):
            learnt = {}
        ok = {str(k): v for k, v in learnt.items() if isinstance(v, dict) and isinstance(v.get("place"), str)}
        shared_path = Path(path).with_name("shared-locations.json")
        try:
            shared = json.loads(shared_path.read_text(encoding="utf-8"))
            shared = shared if isinstance(shared, dict) else {}
        except (OSError, ValueError):
            shared = {}
        return cls({str(k): v for k, v in seed.items() if isinstance(v, dict)}, ok, Path(path), shared, shared_path)

    def keep_known(self, places: Places) -> None:
        """Drop entries whose place is not on the place list (an older or newer list)."""
        self.seed = {k: v for k, v in self.seed.items() if v.get("place") in places.by_id}
        self.learnt = {k: v for k, v in self.learnt.items() if v.get("place") in places.by_id}
        self.shared = {k: v for k, v in self.shared.items() if v.get("place") in places.by_id}
        self._places = places

    def get(self, number: str | None) -> dict | None:
        if not number:
            return None
        mine = self.learnt.get(number)
        if mine and (mine.get("by") == "landing" or mine.get("over")):
            return mine
        # A landing area two or more members' clients saw beats the shipped list, which is
        # older. One member alone does not: a single odd client must not change the place
        # for everyone. Anything else shared comes after the shipped list, this PC's own
        # guess from a route last.
        theirs = self.shared.get(number)
        if theirs and theirs.get("by") == "landing" and theirs.get("members", 0) >= self.SHARED_MIN_MEMBERS:
            return theirs
        return self.seed.get(number) or theirs or mine

    def learn(self, number: str | None, place: str, *, name: str | None = None, by: str = "landing", force: bool = False) -> bool:
        """Remember number → place. Returns True when it was new.

        `force`: the log named a place for this number that cannot be the one listed (a
        different planet, another system), so the game has changed the number: what the log
        says now replaces the shipped entry on this PC.
        """
        if not number or number == "0" or not place:
            return False
        old = self.learnt.get(number)
        if by != "landing" and not force and (number in self.seed or (old and old.get("by") == "landing")):
            return False        # a route's start location never replaces something better
        entry: dict = {"place": place, "by": by}
        if name:
            entry["name"] = name[:60]
        if force and by != "landing":
            entry["over"] = True
        if old == entry:
            return False
        with self._lock:
            self.learnt.pop(number, None)
            self.learnt[number] = entry
            self.unsent.add(number)
            while len(self.learnt) > self.MAX_LEARNT:
                gone = next(iter(self.learnt))
                self.learnt.pop(gone)
                self.unsent.discard(gone)
        self._save()
        return True

    # ------------------------------------------------------------ shared with 7Net (0.15.0)

    def pending(self, limit: int = 500) -> list[dict]:
        """Learnt pairs 7Net has not had yet, as the sync sends them."""
        with self._lock:
            out = []
            for n in list(self.unsent)[:limit]:
                e = self.learnt.get(n)
                if not e:
                    self.unsent.discard(n)
                    continue
                pair = {"n": n, "place": e["place"], "by": "landing" if e.get("by") == "landing" else "route"}
                if e.get("name"):
                    pair["name"] = e["name"]
                out.append(pair)
            return out

    def mark_sent(self, pairs: list[dict]) -> None:
        with self._lock:
            for p in pairs:
                self.unsent.discard(p.get("n"))

    def sync_state(self) -> dict:
        """What the sync tells 7Net it holds."""
        return {"generation": self.shared_gen, "revision": self.shared_rev}

    def apply_shared(self, answer: dict) -> bool:
        """7Net's answer to a sync. Returns True when anything changed.

        Another generation than the one held means an admin reset the shared table: the copy
        held here goes, and every learnt pair is sent again. wipe_local: the admin also asked
        every PC to forget what its own Game.log taught it; 7Net says so once.
        """
        gen, rev = answer.get("generation"), answer.get("revision")
        if not isinstance(gen, int) or isinstance(gen, bool):
            return False
        changed = False
        with self._lock:
            if answer.get("wipe_local") is True and self.learnt:
                self.learnt = {}
                self.unsent = set()
                self._save()
                changed = True
            if gen != self.shared_gen:
                if self.shared_gen is not None:
                    self.unsent = set(self.learnt)          # the reset emptied 7Net's side too
                self.shared, self.shared_gen, self.shared_rev = {}, gen, None
                changed = True
            ids = answer.get("ids")
            if isinstance(ids, dict):
                places = getattr(self, "_places", None)
                fresh = {}
                for k, v in list(ids.items())[: self.MAX_SHARED]:
                    if not isinstance(v, dict) or not isinstance(v.get("place"), str):
                        continue
                    if places is not None and v["place"] not in places.by_id:
                        continue
                    m = v.get("members")
                    e = {"place": v["place"], "by": "landing" if v.get("by") == "landing" else "route",
                         "members": m if isinstance(m, int) and not isinstance(m, bool) and m > 0 else 1}
                    if isinstance(v.get("name"), str):
                        e["name"] = v["name"][:60]
                    fresh[str(k)] = e
                if fresh != self.shared:
                    self.shared = fresh
                    changed = True
                # The revision is kept only with the table it belongs to.
                if isinstance(rev, int) and not isinstance(rev, bool) and rev != self.shared_rev:
                    self.shared_rev = rev
                    changed = True
        if changed:
            self._save_shared()
        return changed

    def _save_shared(self) -> None:
        if not self.shared_path:
            return
        try:
            tmp = self.shared_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": 1, "generation": self.shared_gen, "revision": self.shared_rev, "ids": self.shared}), encoding="utf-8")
            tmp.replace(self.shared_path)
        except OSError:
            pass

    def _save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": 1, "ids": self.learnt}, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass


class Tracker:
    """Keeps the best guess of where the player is, fed one Game.log line at a time."""

    def __init__(self, places: Places, table: LocationTable | None = None) -> None:
        self.places = places
        self.table = table if table is not None else LocationTable()
        self.table.keep_known(places)
        self._lock = threading.Lock()
        # The member's "Share exact position" switch, set by core.py. A setting, not something
        # the session knows: it is kept here and not in reset(), which runs when the client
        # finds Game.log, when the game starts a new one and at every <Join PU>. Up to 0.10.0
        # reset() switched it off, so the position stopped being sent at the first server join
        # while the window still said "shared".
        self.share_position = False
        self.reset()

    def reset(self) -> None:
        self.shard: str | None = None
        self.system: str | None = None
        self.jur_area: str | None = None      # planet id from the last planet company's jurisdiction notice
        self.body: str | None = None          # the place you are at or next to without standing in its landing area
        self.port: str | None = None          # the landing area you stand in: city, station, rest stop, gateway
        self.armistice = False
        self.landing: str | None = None       # the game's landing-area number while inside one
        self.landing_name: str | None = None  # ... and its own name, once the log gave it
        self.raw_id: str | None = None        # the game's location number
        # What the last location number was: 'system' (open space), 'body', 'spot' (a station
        # or the space around it), 'site' (a number nobody has named, reached from open space).
        self._level: str | None = None
        self._hops = 0                        # location numbers in a row that nobody has named
        self._body_by: str | None = None      # which signal set `body`: number, learnt, name, route, cells, load, arrival, left
        self._port_hint: tuple[float, str] | None = None
        self._landing_ports: dict[str, str] = {}   # landing-area number -> port, from an ATC hint this session
        self._pending: tuple[float, str, float] | None = None   # (log time, body, wall time)
        self._burst_until = 0.0
        self._cells: tuple[int, str] | None = None   # most cells in the physics block being read: (cells, body id)
        self.jurisdiction: str | None = None  # "UEE", "Ungoverned", "Crusader Industries" ...
        # The route plotted on the ship the player flies: {"ship", "target", "from", "to", "to_label", "since", "wall"}.
        self.route: dict | None = None
        # The ship Game.log says the player is in (0.42.0): {"name", "at" (log time), "pilot_left"}.
        # From their own navigation in it, and from leaving its pilot seat. Without telemetry this
        # is what puts a member aboard a ship for 7Net; seat or on foot is never known from it.
        self.log_ship: dict | None = None
        self.event: tuple[float, str] | None = None   # (log time, short text): the newest thing that happened
        self._left_at: float | None = None    # when `body` became "the station you left"
        self.clock = time.time                # the time now (tests set their own)
        self._screen_kept: tuple[str, str | None] | None = None   # (the last place the screen named, what Game.log knew then)
        self.screen: dict | None = None       # set by screen.py: {"place_id", "at"} while the screen shows a known place
        # The exact position on a planet or moon, read from the screen (position.py):
        # {"body", "lat", "lon", "alt", "hdg", "r", "at"}. Sent only while share_position is on,
        # which core.py sets from the member's "Share exact position" switch on the main view.
        self.screen_pos: dict | None = None
        # The position in the solar system's own frame, read from the screen (position.system_position):
        # {"x", "y", "z" (km), "at"}. It is what places a member in open space. Sent under the same
        # switch as the exact position, and only while it is fresh.
        self.screen_space: dict | None = None
        # The last of each that was read, kept for the radio shadow with what Game.log said
        # then: (the reading, Game.log's state). Set by the screen_pos / screen_space setters;
        # a server join or a new Game.log forgets them.
        self._pos_kept: tuple[dict, str | None] | None = None
        self._space_kept: tuple[dict, str | None] | None = None
        self._log_pid: str | None = None       # what Game.log last said, and since when (see snapshot)
        self._log_pid_at: float = 0.0
        self._screen_live_at: float = 0.0      # when the screen last named a place itself
        # The ship whose zone the debug text shows (screen.py): {"name", "number", "at"}. You are
        # inside it, seated or on foot. Sent with the place so 7Net can tell who is aboard the
        # same ship also when the game sends no telemetry.
        self.screen_ship: dict | None = None
        # The game server the debug text shows (serverline.py): {"n", "shard", "srv", "fps", "at"}.
        # A shard is run by many of them, and Game.log never says which one you are on.
        self.server: dict | None = None
        # Ships Game.log has named this run, by entity number: the log's spelling is the one
        # sent, a reading of the screen can have a letter of the name wrong.
        self._entities: dict[str, str] = {}
        self._last_ts = 0.0

    # ------------------------------------------------------------ feeding

    def feed(self, line: str) -> None:
        ts = _ts(line)
        if ts is None:
            return
        line = line.rstrip("\r\n")
        with self._lock:
            if "_" in line:
                for m in RE_ENTITY.finditer(line):
                    if "_Seat_" in m.group(1) or "SCItem" in m.group(1):
                        continue
                    self._entities.pop(m.group(2), None)
                    self._entities[m.group(2)] = m.group(1)[:80]
                while len(self._entities) > ENTITIES_MAX:
                    self._entities.pop(next(iter(self._entities)))
            self._settle(ts)
            self._last_ts = ts
            if self.route and ts - self.route["since"] > ROUTE_FORGET_S:
                self.route = None
            if "<Join PU>" in line:
                m = RE_JOIN.search(line)
                if m:
                    self.reset()
                    self.shard = m.group(1)[:64]
                    self._event(ts, "Joined a server")
                return
            if "<Update Inventory Location>" in line:
                m = RE_INV.search(line)
                if m:
                    self._moved(ts, m.group(2), m.group(4))
                return
            if "<RequestLocationInventory>" in line:
                m = RE_LOCINV.search(line)
                if m:
                    self._landed_at(ts, m.group(1))
                    self.log_ship = None      # at a station's or outpost's inventory: not aboard as far as the log knows
                return
            if "CSCItemNavigation::" in line:
                m = RE_NAV.search(line)
                if m:
                    if m.group(2) in NAV_OWN:
                        self.log_ship = {"name": m.group(1)[:80], "at": ts, "pilot_left": False}
                    self._nav(ts, *m.groups())
                return
            if "ClearDriver" in line:
                m = RE_CLEAR_DRIVER.search(line)
                if m:
                    # Out of the pilot seat, still aboard.
                    self.log_ship = {"name": m.group(1)[:80], "at": ts, "pilot_left": True}
                return
            if "<SHUDEvent_OnNotification>" in line:
                m = RE_NOTICE.search(line)
                if m:
                    self._notice(ts, m.group(1))
                return
            if "planet cells:" in line:
                m = RE_CELLS.search(line)
                if m and int(m.group(1)) > 0:
                    pid = self.places.body(m.group(2))
                    if pid and (not self._cells or int(m.group(1)) > self._cells[0]):
                        self._cells = (int(m.group(1)), pid)
                return
            if "PHYSICS INSTANCE STATS" in line:
                if "BEGIN" in line:
                    self._cells = None
                elif "END" in line:
                    self._ground(self._cells[1] if self._cells else None)
                    self._cells = None
                return
            if "<Planet CPU Maps Loaded>" in line:
                m = RE_PLANET.search(line)
                pid = self.places.body(m.group(1)) if m else None
                if pid:
                    self._planet(ts, pid)
                return
            if "<ATC_Reset_VehiclesBeingStoredCleared>" in line:
                m = RE_ATC.search(line)
                pid = self.places.port(m.group(1)) if m else None
                if pid:
                    self._port_hint = (ts, pid)
                    if self.landing:
                        self._landing_ports.setdefault(self.landing, pid)
                    # A hint only: it never replaces a port the number or the landing area's name gave.
                    if (self.armistice or self.landing) and not self.port:
                        self._set_port(pid)

    def tick(self) -> None:
        """Settle a lone planet load, and forget an old route, once nothing came for a while (wall clock)."""
        with self._lock:
            if self._pending and time.time() - self._pending[2] >= BURST_S:
                self._set_body(self._pending[1], "load")
            if self.route and time.time() - self.route["wall"] > ROUTE_FORGET_S:
                self.route = None

    # ------------------------------------------------------------ the location number

    def _moved(self, ts: float, landing_to: str, loc_to: str) -> None:
        """<Update Inventory Location>: a new location number, inside a landing area or not."""
        number = loc_to if loc_to != "0" else None
        self.raw_id = number
        was_port, was_level = self.port, self._level
        landed = landing_to != "0"
        if landed:
            self.landing = landing_to
        else:
            if self.landing:
                left = self.places.name_of(self.port) if self.port else (_plain(self.landing_name) if self.landing_name else None)
                if left:
                    self._event(ts, "Left " + left)
            self.landing, self.landing_name = None, None
        entry = self.table.get(number)
        if entry:
            self._hops = 0
            pid = entry["place"]
            if landed and not entry.get("near") and self.places.is_spot(pid):
                self._set_port(pid)          # the landing area by its number; its name line follows
                self._level = "spot"
            else:
                # A pair learnt from a route's start location is a good guess, not a certainty.
                self._at(pid, sure=entry.get("by") != "route")
                if landed and self._level == "system":
                    self._level = "spot"     # a landing area that is not on the list, in open space
        elif landed:
            # A landing area whose number nobody has named: the port whose ATC woke up shortly
            # before, or the one this number belonged to earlier. Its own name follows.
            self._hops = 0
            pid = self._landing_ports.get(landing_to) or self._fresh_hint(ts)
            if pid:
                self._landing_ports[landing_to] = pid
                self._set_port(pid)
                self._level = "spot"
        else:
            # A number nobody has named, outside any landing area. One step from a known place
            # keeps it: the space just outside the station you left, or a spot on the moon you
            # are on. A second unnamed number in a row means you have moved on (you leave a
            # moon through open space, and that may be a number nobody has named yet).
            self._hops += 1
            if not self.armistice:
                self.port = None
            if was_level == "system" or self._hops >= 2:
                if self._body_by != "cells":
                    self.body, self._body_by = None, None
                self._level = "site"
            elif was_port and not self.armistice and not self.places.within(was_port, self.body):
                # Just outside the station you left (a city keeps its planet instead).
                self.body, self._body_by = was_port, "left"
                self._left_at = ts
        # Some trips end without an arrival line (a jump to a party member does). With a known
        # target the route ends when its number is reached; without one it ends when open space
        # gives way to any place, which can be half a minute early when the jump crosses a
        # planet's space on its way.
        r = self.route
        if r and ts - r["since"] >= 20:
            if r["to"]:
                if self.places.within(self.port or self.body, r["to"]):
                    self._event(ts, "Arrived at " + (self.places.name_of(r["to"]) or "the target"))
                    self.route = None
            elif was_level == "system" and self._level != "system":
                self.route = None

    def _at(self, pid: str, sure: bool = True) -> None:
        """The location number names this place, and you are not inside a landing area the list knows."""
        self.port = None
        if self.places.kind(pid) == "system":
            self.system = pid
            self.body, self._body_by = None, None
            self._level = "system"
        else:
            self.system = self.places.system_of(pid)
            self.body, self._body_by = pid, "number" if sure else "learnt"
            self._level = "spot" if self.places.is_spot(pid) else "body"

    def _landed_at(self, ts: float, name: str) -> None:
        """<RequestLocationInventory>: the landing area's own name. It follows the number when you
        arrive, and comes again each time you open the inventory there."""
        again = self.landing_name == name
        self.landing_name = name
        self._hops = 0
        pid = self.places.named(name)
        if not (pid and self.places.is_spot(pid)):
            pid = self.places.outpost(name) or pid
        if pid and self.places.is_spot(pid):
            self._set_port(pid)
            self._level = "spot"
            if self.landing:
                self._landing_ports[self.landing] = pid
                self.table.learn(self.landing, pid, by="landing")
            label = self.places.name_of(pid) or _plain(name)
        else:
            # A landing area that is not on the place list: the moon, belt or system in its name.
            area = pid or self.places.hint(name)
            label = _plain(name)
            if area:
                self.port = None
                if self.places.kind(area) == "system":
                    if self.system != area:
                        self.system = area
                        self.body, self._body_by = None, None
                    self._level = "spot"
                else:
                    self.system = self.places.system_of(area)
                    self.body, self._body_by = area, "name"
                    self._level = "body"
                if self.landing:
                    self.table.learn(self.landing, area, name=label, by="landing")
        self.route = None
        if not again:
            # "Arrived", not "landed": the game writes this line on entering the landing area's
            # zone, also from a ship still in the air.
            self._event(ts, "Arrived at " + label)

    # ------------------------------------------------------------ the ship's navigation

    def _nav(self, ts: float, ship: str, what: str, text: str) -> None:
        if what == "OnPlayerSelectedQuantumTarget":
            m = RE_NAV_SELECT.search(text)
            if m:
                self._plotted(ts, ship, m.group(1))
        elif what == "CalculateRoute":
            m = RE_NAV_START.search(text)
            if m:
                self._route_start(ship, m.group(1).strip(), m.group(2))
        elif what == "OnQuantumDriveArrived":
            r = self.route
            if r and r["ship"] == ship:      # other ships arriving nearby write the same line
                to = r["to"]
                self._event(ts, "Arrived" + (" at " + (self.places.name_of(to) or "the target") if to else ""))
                # Next to the planet, moon or belt it flew to, unless the location number says where.
                if to and self.places.kind(to) in AREA_KINDS - {"system"} and (self._level == "system" or not self._named_number()):
                    self._set_body(to, "arrival")
                self.route = None

    def _plotted(self, ts: float, ship: str, target: str) -> None:
        """The player picked a quantum target on this ship's starmap."""
        r = self.route
        if r and r["ship"] == ship and r["target"] == target:
            return            # the game repeats the selection
        to = self.places.named(target, self.system) or self.places.hint(target)
        label = None if to else ("a party member" if target.startswith("PartyMemberMarker") else
                                 "a mission marker" if target.startswith("MISSION_") else None)
        self.route = {"ship": ship, "target": target, "from": self.port or self.body or self.system, "to": to,
                      "to_label": label, "since": ts, "wall": time.time()}
        self._event(ts, "Plotted a route to " + (self.places.name_of(to) or label or "a point in space"))

    def _route_start(self, ship: str, start: str, target: str) -> None:
        """"Projected Start Location is Daymar": where the ship the player plots on is right now."""
        pid = self.places.named(start)
        if not pid:
            return
        kind = self.places.kind(pid)
        # What the location number already says about where this is (not while standing in a
        # landing area: its number belongs to the landing area, not to the body around it).
        entry = None if self.landing else self.table.get(self.raw_id)
        known = entry["place"] if entry else None
        clash = bool(known) and not (self.places.within(known, pid) or self.places.within(pid, known))
        if kind == "system":
            if _norm(start).endswith("system"):
                # "Stanton System": the system's open space, which has a location number of its own.
                if not self.landing and (not known or clash):
                    self._at(pid)
                    self._hops = 0
                    self.table.learn(self.raw_id, pid, by="route", force=clash)
            elif self.system != pid:
                # "Nyx": somewhere in that system the starmap has no name for.
                self.port = None
                self.system = pid
                self.body, self._body_by = None, None
        elif self.places.is_spot(pid):
            if self.landing:
                self._set_port(pid)
            elif not self.port:
                self.system = self.places.system_of(pid)
                self.body, self._body_by = pid, "route"
        elif not (known and not clash and self.places.within(known, pid)):
            # A planet, a moon or a belt, and the number does not already say that or more.
            self.system = self.places.system_of(pid)
            if not self.places.within(self.port, pid):
                self.port = None
            if not (self.body and self.body != pid and self.places.within(self.body, pid)):
                self.body, self._body_by = pid, "route"
            if not self.landing:
                self._level = "body"
                self._hops = 0
                if not known or clash:
                    self.table.learn(self.raw_id, pid, by="route", force=clash)
        r = self.route
        if r and r["ship"] == ship and r["target"] == target:
            r["from"] = self.port or self.body or pid

    # ------------------------------------------------------------ other signals

    def _settle(self, ts: float) -> None:
        if self._pending and ts - self._pending[0] >= BURST_S:
            self._set_body(self._pending[1], "load")

    def _named_number(self) -> bool:
        """Does the location number you are in have a place? Then it outranks the softer signals."""
        return self.table.get(self.raw_id) is not None

    def _set_body(self, pid: str, by: str) -> None:
        self._pending = None
        # A location number with a place is better than a planet seen loading (you can see
        # the next moon load from where you are).
        if by == "load" and self._named_number():
            return
        self.body, self._body_by = pid, by
        self.system = self.places.system_of(pid)

    def _planet(self, ts: float, pid: str) -> None:
        # Only a lone load says where you are; the batches at join load planets
        # of every system, so they set neither the body nor the system.
        if ts < self._burst_until:
            self._burst_until = ts + BURST_S
            return
        if self._pending and ts - self._pending[0] < BURST_S:
            self._pending = None
            self._burst_until = ts + BURST_S
            return
        self._pending = (ts, pid, time.time())

    def _ground(self, pid: str | None) -> None:
        """The physics block every ten minutes: the planet or moon whose ground is loaded, or none."""
        if pid:
            if self.body and self._body_by == "number":
                return        # the location number already says where
            if self.port and not self.landing and not self.places.within(self.port, pid):
                self.port = None
            if not (self.body and self.places.within(self.body, pid)):
                self.body, self._body_by = pid, "cells"
            self.system = self.places.system_of(pid)
        elif self._body_by == "cells":
            self.body, self._body_by = None, None

    def _notice(self, ts: float, text: str) -> None:
        text = text.strip()
        m = RE_JURIS.match(text)
        if m:
            who = m.group(1).strip()
            self.jurisdiction = who[:40]
            self._event(ts, "Entered " + self.jurisdiction + " jurisdiction")
            planet = self.places.planets_by_name.get(_norm(JURISDICTION.get(who.lower(), "")))
            if planet:
                self.jur_area = planet
                self.system = self.places.system_of(planet)
                if self.body and not self.places.within(self.body, planet) and not self._named_number():
                    self.body, self._body_by = None, None
            else:
                # UEE, Ungoverned or a gang's space: no planet company's area any more.
                self.jur_area = None
                home = JURISDICTION_SYSTEM.get(who.lower())
                if home and self.system != home:
                    self.system = home
                    self.port = None
                    self.body, self._body_by = None, None
                    self._level = None
            return
        low = text.lower()
        if low.startswith("entering armistice zone"):
            self.armistice = True
            self._event(ts, "Entered armistice zone")
            pid = (self._landing_ports.get(self.landing) if self.landing else None) or self._fresh_hint(ts)
            if pid and not self.port:
                self._set_port(pid)
        elif low.startswith("leaving armistice zone"):
            self.armistice = False
            self._event(ts, "Left armistice zone")
            # Still inside the landing area (flying around the city): keep the port.
            if not self.landing:
                self.port = None

    def _event(self, ts: float, text: str) -> None:
        self.event = (ts, text[:80])

    def _fresh_hint(self, ts: float) -> str | None:
        if self._port_hint and ts - self._port_hint[0] <= PORT_HINT_S:
            return self._port_hint[1]
        return None

    def _set_port(self, pid: str) -> None:
        self.port = pid
        self.system = self.places.system_of(pid)

    # ------------------------------------------------------------ reading

    def _confidence(self, pid: str) -> str:
        if self.places.is_spot(pid):
            return "exact"
        return "system" if self.places.kind(pid) == "system" else "near"

    def snapshot(self) -> dict | None:
        """What goes to 7Net: the best place and how sure it is, or None."""
        with self._lock:
            left = self.body and self._body_by == "left" and not self.port
            if self.port:
                pid, conf, src = self.port, "exact", "port"
            elif left and self.clock() - (self._left_at or 0) > LEFT_NEAR_S:
                # Long since you left that station, and nothing has said where you went: the
                # planet or moon it circles, else its system.
                up = self.places.by_id.get(self.body, {}).get("parent")
                if up and self.places.kind(up) == "system":
                    pid, conf, src = up, "system", "system"
                else:
                    pid, conf, src = up or self.body, "near", "planet"
            elif self.body:
                pid, conf, src = self.body, "near", "planet"
            elif self.jur_area:
                pid, conf, src = self.jur_area, "area", "jurisdiction"
            elif self.system:
                pid, conf, src = self.system, "system", "system"
            else:
                pid, conf, src = None, None, None
            # The screen (screen.py) decides unless Game.log already has a spot inside the
            # place the screen names: the debug text often shows only the moon's zone while
            # the log knows the station on it.
            # A station you only left is not such a spot: the screen then says where you are now.
            log_pid = "|".join(str(x) for x in (self.port, self.body, self._body_by, self.system))
            # How long the place Game.log gives has stood without the log saying anything new (0.9.1).
            # In Pyro and Nyx the log names no place, so the last one it gave can be hours old and in
            # another system. Sent as `age_s` when the screen is not what places you, so 7Net can
            # call it "last known" instead of where you are.
            if log_pid != self._log_pid:
                self._log_pid, self._log_pid_at = log_pid, self.clock()
            scr = self.screen.get("place_id") if self.screen else None
            if scr and scr not in self.places.by_id:
                scr, self._screen_kept = None, None
            scr_live = bool(scr)
            if scr:
                self._screen_kept = (scr, log_pid)
                self._screen_live_at = self.clock()
            elif self._screen_kept and self._screen_kept[1] == log_pid and self._screen_kept[0] in self.places.by_id:
                # The debug text is gone (the game is in the background, or it was switched
                # off) and Game.log has said nothing new since: the place it last showed stands.
                scr = self._screen_kept[0]
            else:
                self._screen_kept = None
            if scr and not (pid and pid != scr and not left and self.places.within(pid, scr)):
                pid, conf, src = scr, self._confidence(scr), "screen"
            if not pid:
                return None
            r = self.route
            transit = None
            if r:
                transit = {"from": r["from"], "to": r["to"], "to_label": r["to_label"], "state": "route",
                           "since": _iso(r["since"])}
            out = {"place_id": pid, "confidence": conf, "source": src, "armistice": self.armistice,
                   "shard": self.shard, "raw_id": self.raw_id,
                   "jurisdiction": self.jurisdiction, "transit": transit,
                   "event": {"text": self.event[1], "at": _iso(self.event[0])} if self.event else None}
            if src != "screen":
                out["age_s"] = int(max(0.0, self.clock() - self._log_pid_at))
            elif not scr_live:
                # The place the screen last showed, kept while the debug text is gone.
                out["age_s"] = int(max(0.0, self.clock() - self._screen_live_at))
            # The exact position: only when the member shares it, it is fresh, and it is on the
            # body the place is on. Absent otherwise, which clears it on 7Net.
            # Radio shadow (0.12.2): a position no longer read carries `read_at`, the time it
            # was read (this PC's clock); core.py turns it into its age when it is sent.
            sp, kept = self._fresh_or_kept(self.screen_pos, self._pos_kept, log_pid, POS_KEEP_S)
            if (self.share_position and sp
                    and (pid == sp["body"] or self.places.within(pid, sp["body"]))):
                out["pos"] = {"body": sp["body"], "lat": sp["lat"], "lon": sp["lon"], "alt": sp["alt"],
                              "hdg": None if kept else sp.get("hdg"), "r": sp.get("r"), "agl": sp.get("agl")}
                if kept:
                    out["pos"]["read_at"] = round(sp["at"], 1)
            # Where in the solar system (0.9.0): what places you in open space. Same switch, same freshness.
            sx, kept = self._fresh_or_kept(self.screen_space, self._space_kept, log_pid, SPACE_KEEP_S)
            if self.share_position and sx:
                out["space"] = {"sys": sx["sys"], "x": sx["x"], "y": sx["y"], "z": sx["z"]}
                if kept:
                    out["space"]["read_at"] = round(sx["at"], 1)
            # The ship you are inside, while the screen shows its zone. Else the one Game.log names
            # (0.42.0): weaker, so the screen wins whenever it reads one.
            ss = self.screen_ship
            ls = self.log_ship
            if ss and time.time() - ss["at"] <= POS_STALE_S:
                out["ship"] = self._entities.get(ss["number"]) or ss["name"]
                out["ship_src"] = "screen"
            elif ls and self.clock() - ls["at"] <= LOG_SHIP_KEEP_S and RE_ENTITY.fullmatch(ls["name"]):
                out["ship"] = ls["name"]
                out["ship_src"] = "log"
            # The game server, with when its line was read: core.py turns that into its age.
            sv = self.server
            if sv and time.time() - sv["at"] <= SERVER_KEEP_S:
                out["server"] = {"n": sv["n"], "shard": sv["shard"], "srv": sv["srv"], "fps": sv["fps"], "read_at": round(sv["at"], 1)}
            return out

    def seen_server(self, got: dict, now: float | None = None) -> None:
        """The game server the screen shows, once two looks agree on it (screen.py). Another
        server counts at once, new numbers for the same one every SERVER_EVERY_S. A reading
        without the frames a second waits twice as long before it takes the place of one that
        has them: that line has a colour of its own and is now and then the harder one to read."""
        now = time.time() if now is None else now
        with self._lock:
            was = self.server
            if was and was["n"] == got["n"]:
                poorer = got.get("fps") is None and was["fps"] is not None
                if now - was["at"] < SERVER_EVERY_S * (2 if poorer else 1):
                    return
            self.server = {"n": got["n"], "shard": got["shard"], "srv": got["srv"], "fps": got.get("fps"), "at": now}

    # The screen (screen.py) sets these. Each reading is also kept for the radio shadow.
    @property
    def screen_pos(self) -> dict | None:
        return self._screen_pos

    @screen_pos.setter
    def screen_pos(self, v: dict | None) -> None:
        self._screen_pos = v
        if v:
            self._pos_kept = (dict(v), getattr(self, "_log_pid", None))

    @property
    def screen_space(self) -> dict | None:
        return self._screen_space

    @screen_space.setter
    def screen_space(self, v: dict | None) -> None:
        self._screen_space = v
        if v:
            self._space_kept = (dict(v), getattr(self, "_log_pid", None))

    def forget_kept(self) -> None:
        """No radio shadow and no server: the member switched screen reading off."""
        with self._lock:
            self._pos_kept = self._space_kept = None
            self.server = None

    def _fresh_or_kept(self, now_value: dict | None, kept: tuple[dict, str | None] | None,
                       log_pid: str, keep_s: float) -> tuple[dict | None, bool]:
        """The position to send and whether it is the kept one (radio shadow): the fresh one
        while it is fresh, else the last one read, for `keep_s`, as long as Game.log has not
        said anything new since (a new place, a landing, another system)."""
        now = time.time()
        if now_value and now - now_value["at"] <= POS_STALE_S:
            return now_value, False
        if kept and kept[1] == log_pid and now - kept[0]["at"] <= keep_s:
            return kept[0], True
        return None, False

    def describe(self) -> str | None:
        snap = self.snapshot()
        if not snap:
            return None
        return " › ".join(self.places.path_names(snap["place_id"]))


class GameLogFollower:
    """Reads Game.log from the start, then follows it; starts over when the game makes a new one."""

    def __init__(self, path: Path, tracker: Tracker, poll: float = 1.0, listeners: list | None = None) -> None:
        self.path = Path(path)
        self.tracker = tracker
        # Others that read the same lines (the black box, blackbox.py). Each gets every line.
        self.listeners = list(listeners or [])
        self.poll = poll
        self.error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._logged: str | None = None
        self.words = Words()        # a game in another language: its notices in English

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="gamelog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _feed(self, line: str) -> None:
        """One line to the tracker. A line it cannot handle must never end this thread:
        the place would then freeze until the client is restarted."""
        line = self.words.english(line)
        for listen in self.listeners:
            try:
                listen(line)
            except Exception:  # noqa: BLE001
                pass
        try:
            self.tracker.feed(line)
        except Exception as e:  # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"
            if msg != self._logged:      # once per kind of error, not once per line
                self._logged = msg
                log.warning("Game.log line not understood (%s)", msg, exc_info=True)

    def _run(self) -> None:
        pos = 0
        ident = None
        buf = b""
        while not self._stop.is_set():
            try:
                st = self.path.stat()
            except OSError:
                self.error = "no Game.log yet"
                self._stop.wait(self.poll * 5)
                continue
            now_ident = getattr(st, "st_birthtime", None) or st.st_ctime
            if ident is None or now_ident != ident or st.st_size < pos:
                # A new game start writes a new Game.log.
                if ident is not None:
                    self.tracker.reset()
                    # Listeners that keep a session of their own (contracts.py) start over too.
                    for listen in self.listeners:
                        restart = getattr(getattr(listen, "__self__", None), "on_new_log", None)
                        if callable(restart):
                            try:
                                restart()
                            except Exception:  # noqa: BLE001
                                pass
                ident, pos, buf = now_ident, 0, b""
                try:
                    self.words.load(self.path.parent)
                except Exception:  # noqa: BLE001
                    log.warning("language files not read", exc_info=True)
            if st.st_size > pos:
                try:
                    with open(self.path, "rb") as f:
                        f.seek(pos)
                        data = f.read(8 * 1024 * 1024)
                    pos += len(data)
                    buf += data
                    *lines, buf = buf.split(b"\n")
                    for raw in lines:
                        self._feed(raw.decode("utf-8", errors="replace"))
                    self.error = None
                except OSError as e:
                    self.error = str(e)[:200]
            try:
                self.tracker.tick()
            except Exception:  # noqa: BLE001
                log.warning("place tracker tick failed", exc_info=True)
            self._stop.wait(self.poll)
