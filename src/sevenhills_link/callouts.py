"""Voice callouts: when to say what, from the game's telemetry. No sound here (voice.py).

    engine = Engine()
    engine.configure({"missile": {"repeat_s": 2}, "shields_down": {}, ...})
    engine.set_ships({"anvl_lightning_f8c": "small", ...})
    for key, priority in engine.feed(frame, events, now):
        ...                      # say it
    engine.loop                  # the warning tone that should loop now, or None
    engine.detail                # extra facts about what this frame said (the lost gun's class)

WHEN a callout is given is this file. Everything else is 7Net's (/admin/callouts): the
words and the voice, the numbers each rule uses (`params`) and whether members get a
callout at all. `configure` takes only the callouts that are published AND switched on by
the member; a key that is not in it is never said, so withdrawing one on 7Net silences it
here without a new client version. The keys match lib/callout-catalog.mjs on 7Net, and the
same rules run on 7Net for the black box replay (lib/callout-rules.mjs): a change here is
made there too, and tests/data/callout_cases.json (tools/make_callout_cases.py) checks both.

Two layers (0.32.0). A warning that lasts has a tone that loops for as long as it lasts
(`loop`: pull up, missile, lock); everything else is a line said once over it. Which tone
loops is worked out again every frame, so it stops the frame the danger is over.

How the rules stay quiet:
  * A rule speaks on a CHANGE (a light coming on, a level crossing a line), never on the
    first frame it sees: sitting down in a ship with the gear down says nothing.
  * Levels have a margin: "Shields low" at 25 % is said again only after the shields have
    been back over 35 %.
  * Lights and switches must hold a moment before they count (HOLD), so a flicker says nothing.
  * Everything is forgotten when the ship or the seat changes.
  * A missing field is 0 or false: that is how the game sends its values.

Two kinds of memory (0.38.0). What belongs to the seat (lights, levels, modes) is forgotten
when the ship or the seat changes. What belongs to the person (air, place, crime stat, tracked
contract, connection) is kept across that, and learned again only after the game stopped
sending the player for a moment: a respawn or a move sends a few empty frames and then values
that are still loading, so nothing is said for GAP_QUIET_S after such a gap.

Air (measured on PTU 5.0, 2026-12-18): pressure and oxygen were only ever 1 or (about) 0.
Pressure falls first, the moment the cabin or the suit opens to vacuum. With the helmet on the
oxygen stays at 1 without pressure; with it off the oxygen is 0 in the same frame and health
falls about 6 a second. So: "Pressure lost" once, then "suffocating" while the oxygen is gone.

Shields are spoken of only in SCM (in NAV they are off, and 0 is normal there).
Shields, hull and master mode exist from 5.0; on 4.x those rules simply never fire.

What the game does, measured on LIVE 4.10 (SC Betty's test flights, 2026-11-25 to 12-08):
  * MISL light: MINOR = someone has a lock on you, MAJOR = a missile is in the air.
  * ifcs_*.enabled is the pilot's setting; ifcs_*.active is what the flight computer does.
    Quantum travel forces coupled, G-safe and ESP active off and on, the settings stay.
  * In a quantum jump the THR light can sit on MAJOR (no damage); the QDRV light is lit
    (NOMINAL) while quantum mode is on and OFF otherwise.
  * Radar altitude can jump for a moment (2179 -> 338 -> 2163 m in 0.3 s): filtered.
  * The Idris-P's pilot seat reports role UNSPECIFIED: only GUNNER and CREW are not the pilot.

Reported from PTU 5.0 (members, 2026-12-20; not measured by us):
  * The warning lights go to MAJOR while a system starts or is switched: at flight ready
    (shields, thrusters or another part, by ship) and the RADR light at SCM -> NAV.
  * The SHLD light is on MAJOR while the shields are shot down, with a sound generator.
  So a light that comes on around a switch, and the SHLD light with empty shields, is not damage.
"""

from __future__ import annotations

import math
import re

from .situation import NO_ALTITUDE

# Priorities. The player (voice.py) lets 90 and up cut off what is being said.
URGENT = 100
HIGH = 80
NORMAL = 50
LOW = 20

FLIGHT_ONLY_BELOW_M = 20000.0   # terrain rules: no "pull up" from orbit
HYST = 0.10                     # a level must rise this far over its line before the line counts again
EMPTY = 0.005                   # a shield at or under this is down
INOP_AFTER_S = 5.0              # a powered weapon not ready for this long is out of action
SETTLE_S = 3.0                  # status callouts (VTOL, atmosphere, quantum ...) wait this long after sitting down
SYSTEMS_SETTLE_S = 1.0          # power switches: a quick power-up after sitting down still counts
GROUP_GAP_S = 0.7               # power switches closer than this are one group
GROUP_MIN = 3                   # this many switching the same way = "All systems online/offline"
QUANTUM_QUIET_S = 8.0           # after quantum mode or a jump changes: no thruster damage, no coupled
MODE_QUIET_S = 3.0              # around quantum mode or SCM/NAV: shield and weapon switches are the game's
SWITCH_QUIET_S = 6.0            # a warning light that comes on this soon after a switch is the switch, not damage
SHIELD_FAULT_ABOVE = 0.5        # the SHLD light means a fault only with the shields over this (and no face
SHIELD_FACE_ABOVE = 0.25        # under this): it also lights when the shields are just empty
LANDING_SPEED = 40.0            # gear down and slower than this (m/s): landing, the ground rules are quiet
NEAR_PLANET_S = 60.0            # an altitude seen this recently = near a planet or moon
AIR = 0.0005                    # air density above this = in an atmosphere (space is exactly 0)
BRAKE_WINDOW_S = 0.7            # how far back the descent braking is measured
BRAKING_MARGIN = 0.8            # braking out = would stop with 20 % of the height to spare
MIN_BRAKING = 2.0               # m/s per s of descent slowing that counts as braking

# Held this long (s) before it counts.
HOLD = {"pull_up": 0.2, "terrain": 0.2, "sink_rate": 0.4, "lock": 0.4, "prox": 1.0, "light": 1.0, "thr": 1.5,
        "coupled": 1.0, "atmo": 2.0, "landed": 1.0, "boost_ready": 1.0}
CLEAR_S = 0.4                   # a fast ground warning must be gone this long before it is over
GAP_QUIET_S = 3.0               # after frames without the player (respawn, move): learn, say nothing
PRESSURE_QUIET_S = 3.0          # "Unbreathable" is not said this soon after "Pressure lost"
HELMET_S = 10.0                 # oxygen back this soon after Link pressed the helmet button = "Helmet on"
PLACE_HOLD_S = 2.0              # system and jurisdiction must hold this long (they load one after the other)
ARMISTICE_HOLD_S = 1.0
TRAVEL_QUIET_S = 3.0            # calibration reads 1 for a moment after a jump: not "complete"
ETA_ARM = 1.15                  # an ETA line counts once the ETA has been this far over it in the same jump
# 0.41.0: the quantum altitude (7Net's star map) must hold this long before it is called
QT_HOLD_S = 1.0
DIVE_HOLD_S = 1.0               # a dive must last this long before the impact lines count (0.39.0)
DIVE_CLEAR_S = 1.0              # ... and be over this long before they can be said again
# The impact lines, by seconds to the ground: the countdown, and the short way with two calls.
IMPACT_LINES = (("impact_15", 15.0), ("impact_10", 10.0), ("impact_5", 5.0), ("dive_low", 10.0), ("dive_pull_up", 5.0))
EPS = 1e-6                      # frames 0.2 s apart: 0.4 s of them must count as 0.4 s

# Pull up / sink rate per ship size: seconds of warning before the height the ship needs to stop
# (`small_s` ... on 7Net), and how hard each size brakes a descent (m/s^2; F8C 27-77, Corsair ~19).
SIZES = ("small", "medium", "heavy")
BRAKING = {"small": 35.0, "medium": 25.0, "heavy": 18.0}
PULL_UP_S = {"small": 1.5, "medium": 2.0, "heavy": 2.5}
SINK_RATE_S = {"small": 3.0, "medium": 4.0, "heavy": 5.0}

# The warning tones that loop, most urgent first (catalog kind 'tone', loop).
LOOPS = ("pull_up_loop", "missile_loop", "lock_loop")

# Power switches -> the start of their keys ("engines_online", "power_plant_offline" ...).
SYSTEMS = {"powerplants": "power_plant", "engines": "engines", "shield_generators": "shields", "weapons": "weapons",
           "life_support": "life_support", "sensors": "sensors", "coolers": "coolers"}

# Operator modes that are said (the others have their own callouts: SCM/NAV, quantum).
MODES = {"MISSILE": "mode_missile", "SCANNING": "mode_scanning", "MINING": "mode_mining", "SALVAGE": "mode_salvage",
         "REFUEL": "mode_refuel", "TURRET": "mode_turret"}
JURISDICTIONS = {"prison": "incarcerated", "ungoverned": "space_ungoverned", "uee": "space_uee", "monitored": "space_monitored"}

_INSTANCE = re.compile(r"_\d+$")


def _qt_key(name) -> str:
    """A planet or moon name as 7Net keys it: lower case, letters and digits only ("Pyro V" -> "pyrov")."""
    return re.sub(r"[^a-z0-9]+", "", str(name or "").lower())


def _tail(value) -> str:
    return str(value or "").upper()


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    return float(v)


def _whole(v) -> int | None:
    """A whole number; the game's 64-bit ones come as text ("1797602244851")."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and v == v:
        return int(v)
    if isinstance(v, str) and v.strip().lstrip("-").isdigit():
        return int(v.strip())
    return None


def _light(value) -> str | None:
    """A warning light: 'major', 'minor' or None (nominal or off)."""
    s = _tail(value)
    return "major" if "MAJOR" in s else "minor" if "MINOR" in s else None


def _deployed(value) -> bool | None:
    """Gear, VTOL, wings: True deployed or deploying, False retracted or retracting, None unknown."""
    s = _tail(value)
    if s.endswith("DEPLOYED") or s.endswith("DEPLOYING"):
        return True
    if s.endswith("RETRACTED") or s.endswith("RETRACTING"):
        return False
    return None


def _role(value) -> str:
    s = _tail(value)
    return s.rsplit("ROLE_", 1)[-1] if "ROLE_" in s else s


def _gauge(g) -> float | None:
    """A Gauge {current, max} as a share 0..1, or None when it has no max."""
    if not isinstance(g, dict):
        return None
    cur, mx = _num(g.get("current")), _num(g.get("max"))
    if cur is None or not mx or mx <= 0:
        return None
    return max(0.0, min(1.0, cur / mx))


def weapon_class(name) -> str:
    """'BEHR_LaserCannon_S4_12057' -> 'BEHR_LaserCannon_S4' (the game adds the item's number)."""
    return _INSTANCE.sub("", str(name or ""))


def ship_class(name) -> str:
    return _INSTANCE.sub("", str(name or "")).lower()


class SpikeFilter:
    """Radar altitude without its glitches. A reading far from the last few (more than half and
    more than 20 m) is held back until the new level has lasted 0.5 s: a cliff edge is real and
    is taken after that; a 0.3 s blip never is."""

    def __init__(self, window: int = 5, jump_pct: float = 50.0, jump_m: float = 20.0, accept_s: float = 0.5) -> None:
        self.window, self.jump_pct, self.jump_m, self.accept_s = window, jump_pct, jump_m, accept_s
        self.history: list[float] = []
        self.candidate: list[float] = []
        self.since: float | None = None
        self.value: float | None = None

    @staticmethod
    def _median(xs: list[float]) -> float:
        s = sorted(xs)
        n = len(s)
        return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2

    def _jump(self, v: float, ref: float) -> bool:
        d = abs(v - ref)
        return d > self.jump_m and d / max(abs(ref), 1.0) * 100 > self.jump_pct

    def _accept(self, v: float) -> float:
        self.history = (self.history + [v])[-self.window:]
        self.candidate, self.since, self.value = [], None, v
        return v

    def update(self, v: float | None, t: float) -> float | None:
        if v is None:
            self.history, self.candidate, self.since, self.value = [], [], None, None
            return None
        if not self.history or not self._jump(v, self._median(self.history)):
            return self._accept(v)
        if self.candidate and not self._jump(v, self._median(self.candidate)):
            self.candidate.append(v)
        else:
            self.candidate, self.since = [v], t
        if t - (self.since or t) >= self.accept_s:
            keep = self.candidate[-self.window:]
            self.history, self.candidate, self.since, self.value = keep, [], None, v
            return v
        return self.value


class Engine:
    def __init__(self) -> None:
        self.cfg: dict[str, dict] = {}
        self.ships: dict[str, str] = {}
        self.qt_altitudes: dict[str, float] = {}
        self._qt_names: list[str] = []         # the game's location, system first (5.0), for the quantum altitude
        self._out: list[tuple[str, int]] = []
        self._now = 0.0
        self.loop: str | None = None
        self.detail: dict[str, str] = {}
        self._said: dict[str, float] = {}
        self._mute = False
        self._helmet_at = -1e9                 # when Link pressed the helmet button (assist.py)
        self._last_seat = None                 # the last seated frame's ship and role, for _left_seat
        # Known across a respawn too: dying is how one gets to prison, and often to another system.
        self._system: str | None = None
        self._prison: bool | None = None
        self._reset()
        self._reset_me()

    # ------------------------------------------------------------ setup
    def configure(self, cfg: dict[str, dict]) -> None:
        """The callouts that may be said now: {key: params}."""
        self.cfg = {str(k): dict(v or {}) for k, v in (cfg or {}).items()}

    def set_ships(self, ships: dict | None) -> None:
        """Ship class name (lower case, no item number) -> small | medium | heavy | ground, from 7Net."""
        self.ships = {str(k).lower(): str(v) for k, v in (ships or {}).items() if v in SIZES + ("ground",)}

    def set_qt_altitudes(self, table: dict | None) -> None:
        """Planet or moon name -> metres above its radius where a quantum jump can start, from 7Net (0.41.0)."""
        self.qt_altitudes = {}
        for k, v in (table or {}).items():
            n = _num(v)
            if n is not None and n > 0:
                self.qt_altitudes[_qt_key(k)] = n

    def _reset(self) -> None:
        self._prev: dict[str, object] = {}     # last value seen, by name (for changes)
        self._armed: dict[str, bool] = {}      # level lines that may fire
        self._since: dict[str, float] = {}     # when a condition started
        self._where: tuple | None = None
        self._seat_at = self._now
        self._alt: tuple[float, float] | None = None
        self._sink = 0.0
        self._shield_dropped = False
        self._spike = SpikeFilter()
        self._vs_hist: list[tuple[float, float]] = []
        self._cm_max: dict[str, int] = {}
        self._pending: list[tuple[float, str, bool]] = []   # power switches waiting to be grouped
        self._quantum_at = -1e9                # last change of quantum mode or of a jump
        self._mode_at = -1e9                   # last change of quantum mode or SCM/NAV
        self._power_at = -1e9                  # last power switch (any system on or off)
        self._jump_since: float | None = None
        self._planet_at = -1e9
        self._active: dict[str, bool] = {}     # held conditions that are on now (fast ground warnings)

    def _reset_me(self) -> None:
        """What belongs to the person, not the seat: kept when the seat changes."""
        self._me_prev: dict[str, object] = {}
        self._me_armed: dict[str, bool] = {}
        self._me_since: dict[str, float] = {}
        self._me_valid_at: float | None = -1e9   # None while the game sends no player
        self._gone = False                        # the oxygen is gone now

    def note_helmet(self, now: float) -> None:
        """Link pressed the helmet button now: oxygen coming back soon after is "Helmet on"."""
        self._helmet_at = now

    # ------------------------------------------------------------ helpers
    def _p(self, key: str, name: str, default: float) -> float:
        v = _num(self.cfg.get(key, {}).get(name))
        return default if v is None else v

    def _say(self, key: str, priority: int = NORMAL) -> bool:
        if key not in self.cfg or self._mute:
            return False
        self._said[key] = self._now
        self._out.append((key, priority))
        return True

    def _quiet(self, key: str, seconds: float) -> bool:
        """True when `key` was not said in the last `seconds`."""
        return self._now - self._said.get(key, -1e9) >= seconds - EPS

    def _changed(self, name: str, value):
        """(changed, previous). The first value seen is not a change."""
        had = name in self._prev
        prev = self._prev.get(name)
        self._prev[name] = value
        return (had and prev != value), prev

    def _rose(self, name: str, on: bool) -> bool:
        changed, _ = self._changed(name, bool(on))
        return changed and bool(on)

    def _held(self, name: str, on: bool, seconds: float) -> bool:
        """True while `on` has been true for at least `seconds`."""
        if not on:
            self._since.pop("held_" + name, None)
            return False
        start = self._since.setdefault("held_" + name, self._now)
        return self._now - start >= seconds - EPS

    def _lamp(self, name: str, on: bool, excused: bool) -> bool:
        """True once when a warning light counts as damage. A light that comes on while `excused`
        (around a switch, or the shields empty) says nothing, also if it stays on afterwards:
        it must go out and come on again."""
        return self._rose("ann_" + name, on) and not excused

    def _settled(self, seconds: float = SETTLE_S) -> bool:
        return self._now - self._seat_at >= seconds

    def _steady(self, name: str, value, seconds: float):
        """A value that must hold `seconds` before it counts as changed. Returns (changed, new)
        once when a new value has held; the first value seen is learned, not a change."""
        if value is None:
            return False, None
        if "st_" + name not in self._prev:
            self._prev["st_" + name] = value
            return False, value
        if value == self._prev["st_" + name]:
            self._since.pop("st_" + name, None)
            self._prev.pop("cand_" + name, None)
            return False, value
        if self._prev.get("cand_" + name) != value:
            self._prev["cand_" + name] = value
            self._since["st_" + name] = self._now
        if self._now - self._since.get("st_" + name, self._now) >= seconds - EPS:
            self._prev["st_" + name] = value
            self._prev.pop("cand_" + name, None)
            self._since.pop("st_" + name, None)
            return True, value
        return False, self._prev["st_" + name]

    def _fell_below(self, name: str, value: float | None, line: float) -> bool:
        """True once when `value` goes under `line`; again only after it has been over line + HYST.
        A value that starts under the line says nothing until it has been over it."""
        if value is None:
            return False
        if value > min(1.0, line + HYST) or (line + HYST >= 1.0 and value >= 0.995):
            self._armed[name] = True
            return False
        if value < line and self._armed.get(name):
            self._armed[name] = False
            return True
        return False

    def _size(self, vs: dict) -> str:
        name = ship_class(vs.get("class_name") or vs.get("name"))
        return self.ships.get(name, "medium")

    # ------------------------------------------------------------ one frame
    def feed(self, frame: dict | None, events: list[str] | None, now: float) -> list[tuple[str, int]]:
        """The callouts this frame gives, most urgent first. Sets `loop` and `detail` too."""
        self._out = []
        self._now = now
        self.detail = {}
        self.loop = None
        if not frame or not self.cfg:
            if not frame:
                self._reset()
                self._reset_me()
                self._system = self._prison = None
                self._qt_names = []
            return []
        actor = frame.get("actor") or {}
        st = actor.get("state") or {}
        vs = (frame.get("vehicle") or {}).get("state") or {}
        loco = _tail(st.get("locomotion"))
        seated = "SEATED" in loco and bool(vs.get("class_name"))
        where = (vs.get("name") or vs.get("class_name"), st.get("seat_name")) if seated else ("foot",)
        if where != self._where:
            left = self._last_seat if len(self._where or ()) == 2 and not seated and ("ON_FOOT" in loco or "EVA" in loco) else None
            self._reset()               # quiet spells (_said) carry over a seat change
            self._where = where
            self._seat_at = now
            if left:
                self._left_seat(*left)
        for ev in events or []:
            if "ACTOR_DOWNED" in _tail(ev) and self._quiet("downed", 20):
                self._say("downed", HIGH)
        self._person(frame, actor, st, any(x in loco for x in ("ON_FOOT", "EVA", "SEATED")))
        self._body(actor, on_foot=not seated and ("ON_FOOT" in loco or "EVA" in loco))
        if seated:
            self._flight(vs, frame.get("weapons") or {}, _role(st.get("crew_role")), st.get("operator_mode"))
            self._last_seat = (vs, _role(st.get("crew_role")))
        self._out.sort(key=lambda kp: -kp[1])
        return self._out

    # ------------------------------------------------------------ flight
    def _flight(self, vs: dict, weapons: dict, role: str, operator_mode=None) -> None:
        fl = vs.get("flight") or {}
        fstate = fl.get("state") or {}
        inst = fl.get("instruments") or {}
        sett = fl.get("settings") or {}
        ann = vs.get("annunciators") or {}
        mm = vs.get("master_mode") or {}
        mode = _tail(mm.get("mode"))
        scm, nav = "SCM" in mode, "NAV" in mode
        landed = fstate.get("is_landed") is True
        gear = _tail(fstate.get("gear"))
        gear_up, gear_down = "RETRACTED" in gear, gear.endswith("DEPLOYED")
        gear_out = _deployed(fstate.get("gear")) is True
        speed = _num(inst.get("speed"))

        self._quantum(ann, sett, fstate)
        if isinstance(vs.get("quantum_travel"), dict):
            self._quantum_state(vs["quantum_travel"])
        self._qt_altitude(inst, role)
        op = _tail(operator_mode).rsplit("MODE_", 1)[-1]
        if op:
            changed, _ = self._changed("opmode", op)
            if changed and op in MODES and self._settled():
                self._say(MODES[op], LOW)
        quantum_quiet = bool(self._prev.get("q_on")) or self._now - self._quantum_at < QUANTUM_QUIET_S

        # Missile and lock: the MISL light. MAJOR = a missile in the air, MINOR = locked on.
        misl = _light(ann.get("misl"))
        missile = misl == "major"
        changed, _ = self._changed("misl", missile)
        looping = "missile_loop" in self.cfg
        if missile and changed:
            if not looping:
                self._say("missile_tone", URGENT)
            self._say("missile", URGENT)
        elif missile and not looping and self._quiet("missile", self._p("missile", "repeat_s", 2)):
            self._say("missile", URGENT)
        elif changed and not missile:
            self._say("missile_clear", NORMAL)
        lock = self._held("lock", misl == "minor", HOLD["lock"])

        ground = self._terrain(vs, inst, fstate, ann, landed, gear_up, gear_down, gear_out, speed, role)

        # The tone that loops now: the most urgent of the warnings that last.
        for key, on in (("pull_up_loop", ground), ("missile_loop", missile), ("lock_loop", lock)):
            if on and key in self.cfg:
                self.loop = key
                break

        # Modes.
        if mode:
            changed, _ = self._changed("mode", "SCM" if scm else "NAV" if nav else mode)
            if changed:
                self._mode_at = self._now
            if changed and scm:
                self._say("scm", LOW)
                self._armed = {k: v for k, v in self._armed.items() if not k.startswith("sh")}
                self._prev["charging"] = True
                self._shield_dropped = False
            elif changed and nav:
                self._say("nav", LOW)
        if self._rose("spooled", nav and mm.get("spooled") is True):
            self._say("quantum_ready", LOW)
        # Coupled: the pilot's setting (enabled), held 1 s; quantum travel moves only `active`.
        coupled = (sett.get("ifcs_coupled") or {}).get("enabled")
        if isinstance(coupled, bool):
            changed, _ = self._steady("coupled", coupled, HOLD["coupled"])
            if changed and not quantum_quiet and not landed:
                self._say("coupled" if coupled else "decoupled", LOW)
        if gear_up or gear_down:
            changed, _ = self._changed("gear", "up" if gear_up else "down")
            if changed:
                self._say("gear_up" if gear_up else "gear_down", LOW)
        self._status(fstate, inst)

        # Hits: the HIT light.
        hit = _light(ann.get("hit")) is not None
        rose = self._rose("hit", hit)
        if hit and nav:
            if self._quiet("under_fire_nav", self._p("under_fire_nav", "repeat_s", 10)):
                self._say("under_fire_nav", HIGH)
        elif rose and self._now - self._since.get("hit_seen", -1e9) >= self._p("taking_hits", "quiet_s", 15):
            self._say("taking_hits", NORMAL)
        if hit:
            self._since["hit_seen"] = self._now

        if scm:
            self._shields(vs.get("shields") or {})
        self._hull(_num(vs.get("health")))
        self._countermeasures(weapons.get("countermeasures") or [])
        self._weapons(weapons.get("weapons") or [])
        self._systems(vs.get("power"))
        self._dive(inst, landed, speed, role, vs)
        self._power_checks(vs.get("power"), scm)

        # Damaged systems: a warning light going to MAJOR and staying there a moment. The THR
        # light counts at MINOR too (that is what hits give), but never in or right after quantum.
        # The lights also come on while a system starts or is switched (flight ready, SCM/NAV,
        # sitting down in a cold ship): a light that comes on then is not damage.
        switched = self._now - max(self._seat_at, self._mode_at, self._power_at) <= SWITCH_QUIET_S
        for field, key in (("pwr", "power_damaged"), ("wpn", "weapons_damaged"), ("cool", "cooler_damaged"),
                           ("qdrv", "quantum_damaged"), ("radr", "radar_damaged")):
            if self._lamp(field, self._held(field, _light(ann.get(field)) == "major", HOLD["light"]), switched):
                self._say(key, NORMAL)
        thr = _light(ann.get("thr")) is not None and not quantum_quiet
        if self._lamp("thr", self._held("thr", thr, HOLD["thr"]), switched):
            self._say("thrusters_damaged", NORMAL)
        # The SHLD light is also on MAJOR while the shields are shot down or charging from empty.
        sh = vs.get("shields") if isinstance(vs.get("shields"), dict) else {}
        level = _num(sh.get("level"))
        faces = [f for f in (_num(x) for x in sh.get("faces") or []) if f is not None]
        empty = level is None or level < SHIELD_FAULT_ABOVE or any(f < SHIELD_FACE_ABOVE for f in faces)
        if self._lamp("shld", scm and self._held("shld", _light(ann.get("shld")) == "major", HOLD["light"]),
                      switched or empty):
            self._say("shield_generator_damaged", NORMAL)

        # Fuel, boost and G.
        boost = inst.get("boost") or {}
        crit = boost.get("critical")
        if self._rose("boost_crit", crit is True) and self._quiet("boost_critical", self._p("boost_critical", "quiet_s", 20)):
            self._say("boost_critical", NORMAL)
        if crit is True:
            self._prev["boost_was_low"] = True
        if self._held("boost_ok", crit is False and bool(self._prev.get("boost_was_low")), HOLD["boost_ready"]):
            self._prev["boost_was_low"] = False
            self._say("boost_ready", LOW)
        for field, key in (("hydrogen_fuel", "bingo_fuel"), ("quantum_fuel", "quantum_fuel_low")):
            v = _num(inst.get(field))
            # Only a share 0..1 can be judged; a tank in other units is left alone.
            if v is not None and 0 <= v <= 1 and self._fell_below("fuel_" + field, v, self._p(key, "below_pct", 20) / 100):
                self._say(key, NORMAL)
        g = _gauge(inst.get("g_meter"))
        if g is not None and g >= self._p("over_g", "above_pct", 90) / 100 and self._quiet("over_g", self._p("over_g", "quiet_s", 10)):
            self._say("over_g", NORMAL)

    def _quantum(self, ann: dict, sett: dict, fstate: dict) -> None:
        """Quantum mode (QDRV light lit) and the jump (the game forces G-safe and ESP off for
        it), said like the ship's own voice: engaged, jump, travel complete, disengaged."""
        q = _tail(ann.get("qdrv"))
        if not q:
            return
        on = any(x in q for x in ("NOMINAL", "MINOR", "MAJOR"))     # lit; OFF when quantum mode is off
        changed, _ = self._changed("q_on", on)
        if changed:
            self._quantum_at = self._mode_at = self._now
            if self._settled():
                self._say("quantum_engaged" if on else "quantum_disengaged", LOW)
        forced = []
        for name in ("ifcs_g_safe", "ifcs_esp"):
            s = sett.get(name) or {}
            if s.get("enabled") is True:
                forced.append(s.get("active") is False)
        jumping = on and (all(forced) if forced else _light(ann.get("thr")) == "major")
        if jumping and self._jump_since is None:
            self._jump_since = self._now
            self._quantum_at = self._now
            if self._settled():
                self._say("quantum_jump", LOW)
        elif not jumping and self._jump_since is not None:
            if self._settled() and self._now - self._jump_since >= 1.0:
                self._say("quantum_complete", LOW)
            self._jump_since = None
            self._quantum_at = self._now

    def _quantum_state(self, qt: dict) -> None:
        """The quantum drive's own state (5.0): aligning, calibration, cooldown, the ETA lines and a
        destination set before the drive is engaged. The jump itself is _quantum's."""
        state = _tail(qt.get("state")).rsplit("STATE_", 1)[-1]
        settled = self._settled()
        changed, _ = self._changed("qt_state", state)
        aligning = changed and state == "ALIGNING"
        if changed and settled:
            if aligning:
                self._say("quantum_aligning", LOW)
            elif state == "COOLDOWN":
                self._say("quantum_cooldown", LOW)
        if state == "TRAVELING":
            self._since["qt_travel"] = self._now
        cal = _num(qt.get("calibration_ratio")) or 0.0
        if self._rose("qt_cal", cal >= 0.995 and state in ("IDLE", "ALIGNING")):
            if settled and not aligning and self._now - self._since.get("qt_travel", -1e9) > TRAVEL_QUIET_S:
                self._say("quantum_calibrated", LOW)
        eta = _num(qt.get("eta_seconds"))
        for key, default in (("quantum_eta_30", 30), ("quantum_eta_10", 10)):
            if state != "TRAVELING" or eta is None or eta <= 0:
                self._armed.pop("eta_" + key, None)
                continue
            line = self._p(key, "seconds_left", default)
            if eta > line * ETA_ARM:
                self._armed["eta_" + key] = True
            elif eta <= line and self._armed.get("eta_" + key):
                self._armed["eta_" + key] = False
                self._say(key, LOW)
        dest = qt.get("destination") if isinstance(qt.get("destination"), dict) else {}
        name = str(dest.get("display_name") or dest.get("id") or "")
        changed, _ = self._changed("qt_dest", name)
        if changed and name and state in ("IDLE", "OFF") and settled:
            self._say("destination_set", LOW)

    def _status(self, fstate: dict, inst: dict) -> None:
        """Said once when it changes, after the first seconds in a seat: VTOL, wings,
        touchdown and takeoff, entering and leaving an atmosphere."""
        settled = self._settled()
        for field, on_key, off_key in (("vtol", "vtol_on", "vtol_off"), ("transformation", "wings_out", "wings_in")):
            d = _deployed(fstate.get(field))
            if d is not None:
                changed, _ = self._changed("dep_" + field, d)
                if changed and settled:
                    self._say(on_key if d else off_key, LOW)
        landed = fstate.get("is_landed")
        if isinstance(landed, bool):
            changed, _ = self._steady("landed", landed, HOLD["landed"])
            if changed and settled:
                self._say("touchdown" if landed else "takeoff", LOW)
        for field in ("radar_altitude", "altitude"):
            v = _num(inst.get(field))
            if v is not None and 0 < v < NO_ALTITUDE:
                self._planet_at = self._now
        d = _num(inst.get("atmospheric_density"))
        if d is not None:
            changed, air = self._steady("air", d > AIR, HOLD["atmo"])
            # Around planets and moons only: a station hangar has air too.
            if changed and settled and self._now - self._planet_at <= NEAR_PLANET_S:
                self._say("entering_atmosphere" if air else "leaving_atmosphere", LOW)

    def _terrain(self, vs: dict, inst: dict, fstate: dict, ann: dict, landed: bool, gear_up: bool, gear_down: bool,
                 gear_out: bool, speed: float | None, role: str) -> bool:
        """Pull up, sink rate, terrain, too low gear, proximity and the landing heights.
        Returns whether the pull up warning is on (its tone loops while it is)."""
        raw = _num(inst.get("radar_altitude"))
        if raw is None or raw < 0 or raw >= NO_ALTITUDE or raw > FLIGHT_ONLY_BELOW_M:
            raw = None
        radar = self._spike.update(raw, self._now)
        # Vertical speed from the game (m/s, + climbing); worked out from the height when it is missing.
        vsi = _num(inst.get("vertical_speed_indicator"))
        self._derive_sink(raw, landed)
        descent = -vsi if vsi is not None else self._sink
        self._vs_hist = [(t, v) for t, v in self._vs_hist if self._now - t <= BRAKE_WINDOW_S] + [(self._now, -descent)]
        t0, v0 = self._vs_hist[0]
        braking = (-descent - v0) / (self._now - t0) if self._now - t0 >= 0.3 else 0.0   # + = descent slowing

        # Not the pilot's business, or not flying: the ground rules are off.
        vtype = _tail(vs.get("type"))
        size = self._size(vs)
        off = (role in ("GUNNER", "CREW") or any(x in vtype for x in ("GROUND", "GRAVLEV", "BOAT")) or size == "ground"
               or radar is None or landed)
        mute = landed or (gear_out and speed is not None and speed < LANDING_SPEED)
        if size not in SIZES:
            size = "medium"

        def too_close(key: str, seconds: float, min_descent: float) -> bool:
            if off or mute or radar is None or descent <= min_descent:
                return False
            height = descent * seconds + descent * descent / (2.0 * BRAKING[size])
            if radar >= height:
                return False
            # Already braking out hard enough to stop before the ground: quiet.
            return not (braking >= MIN_BRAKING and descent * descent / (2 * braking) < radar * BRAKING_MARGIN)

        pull = self._fast("pull_up", too_close("pull_up", self._p("pull_up", size + "_s", PULL_UP_S[size]),
                                                 self._p("pull_up", "min_sink", 50)), HOLD["pull_up"])
        if pull:
            first = self._rose("pull", True)
            if first and "pull_up_loop" not in self.cfg:
                self._say("pull_up_tone", URGENT - 5)
            if first or self._quiet("pull_up", self._p("pull_up", "repeat_s", 1.5)):
                self._say("pull_up", URGENT - 5)
        else:
            self._prev["pull"] = False

        angle = math.degrees(math.asin(max(-1.0, min(1.0, descent / speed)))) if speed and speed >= 1 else 0.0
        sink = self._fast("sink_rate", too_close("sink_rate", self._p("sink_rate", size + "_s", SINK_RATE_S[size]),
                                                   self._p("sink_rate", "min_sink", 60))
                          and angle >= self._p("sink_rate", "min_angle", 30), HOLD["sink_rate"])
        if sink and not pull and self._quiet("sink_rate", self._p("sink_rate", "repeat_s", 3)):
            self._say("sink_rate", HIGH)

        prox = _light(ann.get("prox")) is not None
        terrain = self._fast("terrain", not off and not mute and prox and radar is not None
                             and radar < self._p("terrain", "altitude_m", 200)
                             and (speed or 0) > self._p("terrain", "min_speed", 80)
                             and descent >= self._p("terrain", "min_sink", 10), HOLD["terrain"])
        if terrain and not pull and self._quiet("terrain", self._p("terrain", "repeat_s", 3)):
            self._say("terrain", HIGH)

        if (not off and not pull and gear_up and radar is not None and descent > 1.0
                and radar < self._p("too_low_gear", "altitude_m", 50)
                and (speed if speed is not None else 0) < self._p("too_low_gear", "max_speed", 60)
                and self._quiet("too_low_gear", self._p("too_low_gear", "repeat_s", 6))):
            self._say("too_low_gear", HIGH)

        # Proximity: the PROX light for a second, when the ground is not the reason (another ship, a station).
        near = self._held("prox", _light(ann.get("prox")) == "major" and not mute
                          and (radar is None or (radar >= 200 and descent < 10)), HOLD["prox"])
        if near and self._quiet("proximity", self._p("proximity", "repeat_s", 8)):
            self._say("proximity", NORMAL)

        # Landing heights, gear down and sinking: said as the height is passed, once a descent.
        prev = self._prev.get("lh_alt")
        self._prev["lh_alt"] = raw
        if raw is not None and isinstance(prev, float) and not off:
            for key in ("alt_100", "alt_50", "alt_30", "alt_10"):
                h = self._p(key, "altitude_m", float(key[4:]))
                if raw > h * 1.3:
                    self._armed[key] = True
                elif gear_down and descent > 0.3 and prev > h >= raw and self._armed.get(key):
                    self._armed[key] = False
                    self._say(key, NORMAL)
        return pull

    def _fast(self, name: str, on: bool, hold: float) -> bool:
        """A fast ground warning: on after `hold` seconds of its condition, off after CLEAR_S without it."""
        if on:
            self._since.pop("clear_" + name, None)
            if self._held(name, True, hold):
                self._active[name] = True
        elif self._active.get(name):
            start = self._since.setdefault("clear_" + name, self._now)
            if self._now - start >= CLEAR_S - EPS:
                self._active[name] = False
                self._since.pop("clear_" + name, None)
                self._held(name, False, hold)
        else:
            self._held(name, False, hold)
        return bool(self._active.get(name))

    def _derive_sink(self, alt: float | None, landed: bool) -> None:
        """The sink rate worked out from the height itself (m/s, + sinking), for a game that does
        not send its vertical speed."""
        if alt is None or landed:
            self._alt, self._sink = None, 0.0
            return
        prev = self._alt
        if prev is None:
            self._alt = (alt, self._now)
            return
        dt = self._now - prev[1]
        if dt < 0.15:
            return
        rate = (prev[0] - alt) / dt
        if dt > 3 or abs(rate) > 2000:         # a gap or a jump (quantum, respawn): start over
            self._alt, self._sink = (alt, self._now), 0.0
            return
        self._sink = 0.6 * self._sink + 0.4 * rate
        self._alt = (alt, self._now)

    def _shields(self, sh: dict) -> None:
        level = _num(sh.get("level")) or 0.0
        # After switching to SCM the shields charge from 0: nothing is said until they are full.
        if self._prev.get("charging") and level >= 0.98:
            self._prev["charging"] = False
            self._say("shields_up", LOW)
        if level > EMPTY + HYST:
            self._armed["sh_down"] = True
        elif level <= EMPTY and self._armed.get("sh_down"):
            self._armed["sh_down"] = False
            self._shield_dropped = True
            self._say("shields_down", HIGH)
        down = bool(self._out) and self._out[-1][0] == "shields_down"
        low = self._fell_below("sh_low", level, self._p("shields_low", "below_pct", 25) / 100)
        half = self._fell_below("sh_half", level, self._p("shields_half", "below_pct", 50) / 100)
        if low:
            self._shield_dropped = True
        if not down:                      # one line for one drop: the worst one
            if low:
                self._say("shields_low", NORMAL)
            elif half:
                self._say("shields_half", NORMAL)
        if self._shield_dropped and level >= self._p("shields_restored", "above_pct", 90) / 100:
            self._shield_dropped = False
            self._say("shields_restored", LOW)
        # Faces, on ships that have several. Which number is which side is set on 7Net.
        faces = sh.get("faces") if isinstance(sh.get("faces"), list) else []
        if len(faces) >= 2:
            for key in ("front_shield_down", "rear_shield_down", "port_shield_down", "starboard_shield_down"):
                if key not in self.cfg:
                    continue
                i = int(self._p(key, "face_index", -1))
                v = _num(faces[i]) if 0 <= i < len(faces) else None
                if v is None:
                    continue
                if v > EMPTY + HYST:
                    self._armed["sh_" + key] = True
                elif v <= EMPTY and self._armed.get("sh_" + key):
                    self._armed["sh_" + key] = False
                    self._say(key, HIGH)

    def _hull(self, health: float | None) -> None:
        if health is None or not 0 <= health <= 1:
            return
        prev = self._prev.get("hull")
        self._prev["hull"] = health
        if prev is None:
            if health <= 0:            # never seen above 0: no hull data (4.x), not a dead ship
                self._prev.pop("hull")
            for key, default in (("hull_25", 25), ("hull_50", 50), ("hull_75", 75)):
                self._fell_below(key, health, self._p(key, "below_pct", default) / 100)   # only arms the lines
            return
        if health < float(prev) - 0.002 and self._quiet("hull_hit", self._p("hull_hit", "quiet_s", 30)):
            self._say("hull_hit", NORMAL)
        crit = self._p("hull_critical", "below_pct", 10) / 100
        if health < crit and health > 0:
            if self._quiet("hull_critical", self._p("hull_critical", "repeat_s", 10)):
                self._say("hull_critical", HIGH)
            return
        # Every line is checked (so each is used up), and only the lowest one passed is said.
        fell = [key for key, default in (("hull_25", 25), ("hull_50", 50), ("hull_75", 75))
                if self._fell_below(key, health, self._p(key, "below_pct", default) / 100)]
        if fell:
            self._say(fell[0], HIGH if fell[0] == "hull_25" else NORMAL)

    def _countermeasures(self, cms: list) -> None:
        noise = decoy = 0
        seen = False
        for c in cms:
            if not isinstance(c, dict):
                continue
            seen = True
            n = int(_num(c.get("amount")) or 0)
            if "NOISE" in _tail(c.get("type")):
                noise += n
            else:
                decoy += n
        if not seen:
            return
        (ch_n, prev_n), (ch_d, prev_d) = self._changed("cm_noise", noise), self._changed("cm_decoy", decoy)
        used = (ch_n and noise < int(prev_n)) or (ch_d and decoy < int(prev_d))
        self._cm_max["noise"] = max(self._cm_max.get("noise", 0), noise)
        self._cm_max["decoy"] = max(self._cm_max.get("decoy", 0), decoy)
        if not used:
            return
        if noise + decoy == 0:
            self._say("countermeasures_out", HIGH)
            return
        said = False
        for kind, n, ch, before, bingo, low in (("noise", noise, ch_n, prev_n, "bingo_chaff", "chaff_low"),
                                                ("decoy", decoy, ch_d, prev_d, "bingo_flares", "flares_low")):
            if not (ch and n < int(before)):
                continue
            left = self._p(bingo, "left", 4)
            if n <= left < int(before):
                said = self._say(bingo, NORMAL) or said
                continue
            # Low: under a share of what this ship had, while still above the bingo count.
            line = self._p(low, "below_pct", 25) / 100 * self._cm_max[kind]
            if n > left and n < line <= int(before):
                said = self._say(low, NORMAL) or said
        if not said and self._quiet("chaff_flares", self._p("chaff_flares", "quiet_s", 4)):
            self._say("chaff_flares", LOW)

    def _weapons(self, weapons: list) -> None:
        if "weapon_inop" not in self.cfg:
            return
        names = set()
        ready = 0
        lost: list[str] = []
        for w in weapons:
            if not isinstance(w, dict) or not w.get("name"):
                continue
            name = str(w["name"])
            names.add(name)
            if w.get("is_powered") is True and w.get("ready_to_fire") is True:
                ready += 1
            bad = w.get("is_powered") is True and w.get("ready_to_fire") is not True
            if not bad:
                self._since.pop("w_" + name, None)
                self._prev["wr_" + name] = False
            else:
                start = self._since.setdefault("w_" + name, self._now)
                if self._now - start >= INOP_AFTER_S - EPS and not self._prev.get("wr_" + name):
                    self._prev["wr_" + name] = True
                    lost.append(name)
        before = self._prev.get("w_names")
        self._prev["w_names"] = names
        if isinstance(before, set) and before - names:
            lost += sorted(before - names)   # a weapon left the list while we sat in the same seat
        # Only while another gun still works: all of them going at once is a power cut, not a loss.
        if lost and ready > 0 and self._quiet("weapon_inop", self._p("weapon_inop", "quiet_s", 10)):
            if self._say("weapon_inop", NORMAL):
                self.detail["weapon_inop"] = weapon_class(lost[0])

    def _systems(self, power) -> None:
        """Power switches, like the ship's own voice: one line for several at once ("All systems
        online"), else one per system ("Engines offline"). Shield and weapon switches around a
        change of quantum mode or SCM/NAV are the game's doing and are not said."""
        if not isinstance(power, dict):
            return
        now = {k: power.get(k) is True for k in SYSTEMS}
        before = self._prev.get("power")
        self._prev["power"] = now
        flags = {k: v for k, v in power.items() if isinstance(v, bool)}
        if flags != self._prev.get("power_flags", flags):
            self._power_at = self._now
        self._prev["power_flags"] = flags
        if isinstance(before, dict) and self._settled(SYSTEMS_SETTLE_S):
            for k, name in SYSTEMS.items():
                if now[k] == before.get(k):
                    continue
                if k in ("shield_generators", "weapons") and self._now - self._mode_at <= MODE_QUIET_S:
                    continue
                self._pending.append((self._now, name, now[k]))
        if self._pending and self._now - self._pending[-1][0] > GROUP_GAP_S:
            group, self._pending = self._pending, []
            ways = {on for _, _, on in group}
            if len(group) >= GROUP_MIN and len(ways) == 1:
                self._say("systems_online" if ways.pop() else "systems_offline", LOW)
                return
            for _, name, on in group:
                self._say(name + ("_online" if on else "_offline"), LOW)

    # ------------------------------------------------------------ on foot
    def _body(self, actor: dict, on_foot: bool) -> None:
        vit = actor.get("vitals") or {}
        health = _gauge(vit.get("health"))
        low = self._fell_below("health_25", health, self._p("health_25", "below_pct", 25) / 100)
        half = self._fell_below("health_50", health, self._p("health_50", "below_pct", 50) / 100)
        if low:
            self._say("health_25", HIGH)
        elif half:
            self._say("health_50", NORMAL)
        if not on_foot:
            return
        if self._fell_below("thirst", _gauge(vit.get("thirst")), self._p("hydration_low", "below_pct", 25) / 100):
            self._say("hydration_low", LOW)
        if self._fell_below("hunger", _gauge(vit.get("hunger")), self._p("nutrition_low", "below_pct", 25) / 100):
            self._say("nutrition_low", LOW)
        env = actor.get("environment")
        if isinstance(env, dict):
            rad = _num(env.get("ambient_radiation_rate")) or 0.0
            if self._rose("radiation", rad > self._p("radiation", "above", 0)) and self._quiet("radiation", self._p("radiation", "quiet_s", 60)):
                self._say("radiation", NORMAL)
        hr = _num(vit.get("heart_rate"))
        if hr is not None and self._rose("heart", hr > self._p("heart_rate_high", "bpm", 150)) and self._quiet("heart_rate_high", self._p("heart_rate_high", "quiet_s", 60)):
            self._say("heart_rate_high", LOW)

    # ------------------------------------------------------------ 0.39.0: dive, power checks, leaving the seat
    def _dive(self, inst: dict, landed: bool, speed: float | None, role: str, vs: dict) -> None:
        """Seconds to the ground in a steep, fast dive: the countdown ("Impact, fifteen", "ten",
        "Pull up") or the short way ("Low altitude", "Pull up"); the member switches on one. Also
        in SCM. Quiet in level flight and in small corrections: the dive must be steeper than
        min_angle, faster down than min_sink, and last DIVE_HOLD_S. Levelling out ends it."""
        alt = self._spike.value                # the filtered height (_terrain ran first): a 0.3 s blip never counts
        vsi = _num(inst.get("vertical_speed_indicator"))
        vtype = _tail(vs.get("type"))
        sink = -vsi if vsi is not None else 0.0
        ok = (alt is not None and 0 < alt < FLIGHT_ONLY_BELOW_M and not landed and role not in ("GUNNER", "CREW")
              and not any(x in vtype for x in ("GROUND", "GRAVLEV", "BOAT")) and speed is not None and speed > 0)
        key0 = "impact_15" if "impact_15" in self.cfg else "dive_low"
        steep = ok and sink >= self._p(key0, "min_sink", 50) and \
            math.degrees(math.asin(min(1.0, sink / speed))) >= self._p(key0, "min_angle", 30)
        held = self._held("dive", steep, DIVE_HOLD_S)
        if not steep:
            if self._held("dive_over", True, DIVE_CLEAR_S):
                for key, _ in IMPACT_LINES:
                    self._armed.pop("imp_" + key, None)
            return
        self._since.pop("held_dive_over", None)
        if not held:
            return
        left = alt / sink
        for group in (IMPACT_LINES[:3], IMPACT_LINES[3:]):
            due = []
            for key, default in group:
                line = self._p(key, "seconds_left", default)
                if key in self.cfg and left <= line and not self._armed.get("imp_" + key):
                    self._armed["imp_" + key] = True      # said, or passed already when the dive began
                    due.append((line, key))
            if due:                                       # only the nearest line that is due
                line, key = min(due)
                self._say(key, URGENT if line <= 5 else HIGH)

    def _power_checks(self, power, scm: bool) -> None:
        """Life support off while the ship runs, and guns without power when SCM comes on. Around
        the change itself the game switches the guns: nothing counts for MODE_QUIET_S."""
        if not isinstance(power, dict):
            return
        running = power.get("powerplants") is True
        if self._rose("ls_off", self._held("ls_off", running and power.get("life_support") is not True, 3.0)):
            if self._settled() and self._quiet("life_support_off", self._p("life_support_off", "quiet_s", 120)):
                self._say("life_support_off", NORMAL)
        if self._rose("scm_cold", self._held("scm_cold", scm and running and power.get("weapons") is not True
                                                 and self._now - self._mode_at >= MODE_QUIET_S, 1.0)):
            if self._settled() and self._quiet("weapons_unpowered", self._p("weapons_unpowered", "quiet_s", 20)):
                self._say("weapons_unpowered", NORMAL)

    def _left_seat(self, vs: dict, role: str) -> None:
        """You got up from the pilot seat of a landed ship: unlocked, open or still running."""
        fstate = (vs.get("flight") or {}).get("state") or {}
        if role in ("GUNNER", "CREW") or fstate.get("is_landed") is not True:
            return
        doors = vs.get("doors") if isinstance(vs.get("doors"), dict) else {}
        if _tail(doors.get("open_state")).endswith("OPENED"):
            self._say("ship_open", LOW)
        elif _tail(doors.get("lock_state")).endswith("UNLOCKED"):
            self._say("ship_unlocked", LOW)
        power = vs.get("power") if isinstance(vs.get("power"), dict) else {}
        if power.get("engines") is True:
            self._say("ship_powered", LOW)

    # ------------------------------------------------------------ the person (0.38.0)
    def _person(self, frame: dict, actor: dict, st: dict, valid: bool) -> None:
        """Air, place, crime stat, tracked contract and connection: in a seat and on foot alike,
        remembered across a change of seat. `valid` is False while the game sends no player."""
        if not valid:
            self._me_valid_at = None
            return
        if self._me_valid_at is None:
            self._reset_me()
            self._me_valid_at = self._now
        seat = (self._prev, self._armed, self._since)
        self._prev, self._armed, self._since = self._me_prev, self._me_armed, self._me_since
        self._mute = self._now - self._me_valid_at < GAP_QUIET_S - EPS
        try:
            self._air(actor)
            self._place(st)
            self._crime(st)
            self._contract(st, frame)
            self._connection(frame)
        finally:
            self._prev, self._armed, self._since = seat
            self._mute = False

    def _air(self, actor: dict) -> None:
        vit = actor.get("vitals") or {}
        pressure = _num(vit.get("pressure"))
        if pressure is not None and self._fell_below("pressure", pressure, self._p("pressure_lost", "below_pct", 50) / 100):
            self._say("pressure_lost", HIGH)
        ox = _gauge(vit.get("oxygen"))
        low = self._fell_below("oxygen", ox, self._p("oxygen_low", "below_pct", 25) / 100)
        gone = ox is not None and ox <= EMPTY
        if ox is not None and ox > 0.5:
            self._armed["ox_gone"] = True       # oxygen that starts at 0 says nothing until it has been there
        if gone and self._armed.get("ox_gone"):
            if not self._gone:
                self._gone = True
                self._say("suffocating", URGENT)
            elif self._quiet("suffocating", self._p("suffocating", "repeat_s", 5)):
                self._say("suffocating", URGENT)
        elif self._gone and ox is not None and ox > 0.5:
            self._gone = False
            if not (self._now - self._helmet_at <= HELMET_S and self._say("helmet_on", NORMAL)):
                self._say("oxygen_restored", LOW)
        if low and not (gone and "suffocating" in self.cfg):
            self._say("oxygen_low", HIGH)
        env = actor.get("environment")
        if isinstance(env, dict) and self._rose("unbreathable", env.get("breathable_atmosphere") is False):
            if self._quiet("unbreathable", self._p("unbreathable", "quiet_s", 60)) and self._quiet("pressure_lost", PRESSURE_QUIET_S):
                self._say("unbreathable", NORMAL)

    def _qt_altitude(self, inst: dict, role: str) -> None:
        """Quantum altitude (0.41.0): climbing through the height where a quantum jump can start on the
        planet or moon the location names, held a second; once per climb, armed again below it."""
        if "quantum_altitude" not in self.cfg or role in ("GUNNER", "CREW"):
            return
        line = None
        for name in reversed(self._qt_names):
            line = self.qt_altitudes.get(_qt_key(name))
            if line is not None:
                break
        alt = _num(inst.get("altitude"))
        if line is None or alt is None or alt >= NO_ALTITUDE:
            self._held("qt_alt", False, QT_HOLD_S)
            return
        above = self._held("qt_alt", alt >= line, QT_HOLD_S)
        if alt < line * (1.0 - self._p("quantum_altitude", "rearm_pct", 5) / 100.0):
            self._armed["qt_alt"] = True
        elif above and self._armed.get("qt_alt"):
            self._armed["qt_alt"] = False
            self._say("quantum_altitude", LOW)

    def _place(self, st: dict) -> None:
        loc = st.get("location")
        if not isinstance(loc, dict):
            return
        chain = loc.get("hierarchy") if isinstance(loc.get("hierarchy"), list) else []
        self._qt_names = [str(h.get("display_name") or h.get("id") or "") for h in chain if isinstance(h, dict)]
        first = chain[0] if chain and isinstance(chain[0], dict) else {}
        system = re.sub(r"solarsystem$", "", str(first.get("id") or "").lower())
        if system:
            _, held = self._steady("system", system, PLACE_HOLD_S)
            if held and held != self._system and not self._mute:
                if self._system is not None:
                    self._say("system_" + held, LOW)
                self._system = held
        changed, inside = self._steady("armistice", loc.get("armistice_zone") is True, ARMISTICE_HOLD_S)
        if changed:
            self._say("armistice_enter" if inside else "armistice_leave", LOW)
        jur = loc.get("jurisdiction") if isinstance(loc.get("jurisdiction"), dict) else {}
        jid, name = str(jur.get("id") or ""), str(jur.get("display_name") or "")
        if jid or name:
            both = (jid + " " + name).lower()
            kind = "prison" if "prison" in both or "klescher" in both else \
                "ungoverned" if jid == "UnclaimedSpace" or name.lower() == "ungoverned" else \
                "uee" if "UEE" in (jid.upper(), name.upper()) else "monitored"
            changed, _ = self._steady("jurisdiction", kind, PLACE_HOLD_S)
            if changed and kind != "prison":
                self._say(JURISDICTIONS[kind], LOW)
            if not self._mute:
                if kind == "prison" and self._prison is False:
                    self._say("incarcerated", NORMAL)
                self._prison = kind == "prison"

    def _crime(self, st: dict) -> None:
        if "crime_stat" not in st:
            return
        level = _whole(st.get("crime_stat")) or 0
        changed, before = self._changed("crime", level)
        if not changed or not isinstance(before, int):
            return
        if level == 0:
            self._say("crimestat_cleared", LOW)
        elif before == 0:
            self._say("crimestat_gained", NORMAL)
        elif level > before:
            self._say("crimestat_up", NORMAL)

    def _contract(self, st: dict, frame: dict) -> None:
        """The tracked contract. The game sends its details once per revision; stream.py keeps
        them on the frames after, so every frame here carries them."""
        tc = st.get("tracked_contract")
        d = tc.get("details") if isinstance(tc, dict) and isinstance(tc.get("details"), dict) else None
        if not d or not d.get("contract_id"):
            self._prev.pop("contract", None)
            return
        cid = str(d["contract_id"])
        obj = d.get("current_objective") if isinstance(d.get("current_objective"), dict) else {}
        now = (cid, str(obj.get("text") or ""), _whole(d.get("objectives_completed")) or 0)
        before = self._prev.get("contract")
        self._prev["contract"] = now
        if isinstance(before, tuple) and before[0] == cid:
            if now[2] > before[2]:
                self._say("objective_complete", NORMAL)
            elif now[1] and now[1] != before[1]:
                self._say("objective_updated", LOW)
        ends = _whole(d.get("ends_at_unix_ms"))
        clock = _whole((frame.get("header") or {}).get("game_time_unix_ms"))
        if not ends or not clock:
            return
        left = (ends - clock) / 1000.0
        for key, default in (("contract_time_5", 300), ("contract_time_1", 60)):
            line = self._p(key, "seconds_left", default)
            name = "ct_" + key + "_" + cid
            if left > line + 10:
                self._armed[name] = True
            elif 0 < left <= line and self._armed.get(name):
                self._armed[name] = False
                self._say(key, NORMAL)

    def _connection(self, frame: dict) -> None:
        """Ping, packet loss and the server's frame rate. Only while the game sends them
        (Game Telemetry Debug Info on)."""
        dbg = (frame.get("game") or {}).get("debug") if isinstance(frame.get("game"), dict) else None
        if not isinstance(dbg, dict):
            return
        net = dbg.get("network") if isinstance(dbg.get("network"), dict) else {}
        srv = dbg.get("server") if isinstance(dbg.get("server"), dict) else {}
        ping, loss, fps = _num(net.get("ping_ms")), _num(net.get("packet_loss_percent")), _num(srv.get("fps"))
        for key, on, hold in (
            ("ping_high", ping is not None and ping > self._p("ping_high", "above", 250), self._p("ping_high", "hold_s", 5)),
            ("packet_loss", loss is not None and loss > self._p("packet_loss", "above", 5), self._p("packet_loss", "hold_s", 5)),
            ("server_degraded", fps is not None and 0 < fps < self._p("server_degraded", "below", 10), self._p("server_degraded", "hold_s", 10)),
        ):
            if self._rose("net_" + key, self._held("net_" + key, on, hold)) and self._quiet(key, self._p(key, "quiet_s", 120)):
                self._say(key, LOW)
