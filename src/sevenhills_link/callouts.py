"""Voice callouts: when to say what, from the game's telemetry. No sound here (voice.py).

    engine = Engine()
    engine.configure({"missile": {"repeat_s": 2}, "shields_down": {}, ...})
    for key, priority in engine.feed(frame, events, now):
        ...                      # say it

WHEN a callout is given is this file. Everything else is 7Net's (/admin/callouts): the
words and the voice, the numbers each rule uses (`params`) and whether members get a
callout at all. `configure` takes only the callouts that are published AND switched on by
the member; a key that is not in it is never said, so withdrawing one on 7Net silences it
here without a new client version. The keys match lib/callout-catalog.mjs on 7Net.

How the rules stay quiet:
  * A rule speaks on a CHANGE (a light coming on, a level crossing a line), never on the
    first frame it sees: sitting down in a ship with the gear down says nothing.
  * Levels have a margin: "Shields low" at 25 % is said again only after the shields have
    been back over 35 %.
  * Everything is forgotten when the ship or the seat changes.
  * A missing field is 0 or false: that is how the game sends its values.

Shields are spoken of only in SCM (in NAV they are off, and 0 is normal there).
Shields, hull and master mode exist from 5.0; on 4.x those rules simply never fire.
"""

from __future__ import annotations

from .situation import NO_ALTITUDE

# Priorities. The player (voice.py) lets 90 and up cut off what is being said.
URGENT = 100
HIGH = 80
NORMAL = 50
LOW = 20

FLIGHT_ONLY_BELOW_M = 20000.0   # terrain rules: no "pull up" from orbit
HYST = 0.10                     # a level must rise this far over its line before the line counts again
EMPTY = 0.005                   # a shield at or under this is down
INOP_AFTER_S = 3.0              # a powered weapon not ready for this long is out of action


def _tail(value) -> str:
    return str(value or "").upper()


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    return float(v)


def _light(value) -> str | None:
    """A warning light: 'major', 'minor' or None (nominal or off)."""
    s = _tail(value)
    return "major" if "MAJOR" in s else "minor" if "MINOR" in s else None


def _gauge(g) -> float | None:
    """A Gauge {current, max} as a share 0..1, or None when it has no max."""
    if not isinstance(g, dict):
        return None
    cur, mx = _num(g.get("current")), _num(g.get("max"))
    if cur is None or not mx or mx <= 0:
        return None
    return max(0.0, min(1.0, cur / mx))


class Engine:
    def __init__(self) -> None:
        self.cfg: dict[str, dict] = {}
        self._out: list[tuple[str, int]] = []
        self._now = 0.0
        self._reset()

    # ------------------------------------------------------------ setup
    def configure(self, cfg: dict[str, dict]) -> None:
        """The callouts that may be said now: {key: params}."""
        self.cfg = {str(k): dict(v or {}) for k, v in (cfg or {}).items()}

    def _reset(self) -> None:
        self._prev: dict[str, object] = {}     # last value seen, by name (for changes)
        self._armed: dict[str, bool] = {}      # level lines that may fire
        self._said: dict[str, float] = {}      # when a key was last said
        self._since: dict[str, float] = {}     # when a condition started
        self._where: tuple | None = None
        self._alt: tuple[float, float] | None = None
        self._sink = 0.0
        self._shield_dropped = False

    # ------------------------------------------------------------ helpers
    def _p(self, key: str, name: str, default: float) -> float:
        v = _num(self.cfg.get(key, {}).get(name))
        return default if v is None else v

    def _say(self, key: str, priority: int = NORMAL) -> bool:
        if key not in self.cfg:
            return False
        self._said[key] = self._now
        self._out.append((key, priority))
        return True

    def _quiet(self, key: str, seconds: float) -> bool:
        """True when `key` was not said in the last `seconds`."""
        return self._now - self._said.get(key, -1e9) >= seconds

    def _changed(self, name: str, value):
        """(changed, previous). The first value seen is not a change."""
        had = name in self._prev
        prev = self._prev.get(name)
        self._prev[name] = value
        return (had and prev != value), prev

    def _rose(self, name: str, on: bool) -> bool:
        changed, _ = self._changed(name, bool(on))
        return changed and bool(on)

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

    # ------------------------------------------------------------ one frame
    def feed(self, frame: dict | None, events: list[str] | None, now: float) -> list[tuple[str, int]]:
        """The callouts this frame gives, most urgent first."""
        self._out = []
        self._now = now
        if not frame or not self.cfg:
            if not frame:
                self._reset()
            return []
        actor = frame.get("actor") or {}
        st = actor.get("state") or {}
        vs = (frame.get("vehicle") or {}).get("state") or {}
        loco = _tail(st.get("locomotion"))
        seated = "SEATED" in loco and bool(vs.get("class_name"))
        where = (vs.get("name") or vs.get("class_name"), st.get("seat_name")) if seated else ("foot",)
        if where != self._where:
            said = self._said
            self._reset()
            self._said = said          # quiet spells carry over a seat change
            self._where = where
        for ev in events or []:
            if "ACTOR_DOWNED" in _tail(ev) and self._quiet("downed", 20):
                self._say("downed", HIGH)
        self._body(actor, on_foot=not seated and ("ON_FOOT" in loco or "EVA" in loco))
        if seated:
            self._flight(vs, frame.get("weapons") or {})
        self._out.sort(key=lambda kp: -kp[1])
        return self._out

    # ------------------------------------------------------------ flight
    def _flight(self, vs: dict, weapons: dict) -> None:
        fl = vs.get("flight") or {}
        fstate = fl.get("state") or {}
        inst = fl.get("instruments") or {}
        ann = vs.get("annunciators") or {}
        mm = vs.get("master_mode") or {}
        mode = _tail(mm.get("mode"))
        scm, nav = "SCM" in mode, "NAV" in mode
        landed = fstate.get("is_landed") is True
        gear = _tail(fstate.get("gear"))
        gear_up, gear_down = "RETRACTED" in gear, gear.endswith("DEPLOYED")

        # Missile: the MISL light.
        misl = _light(ann.get("misl")) == "major"
        changed, _ = self._changed("misl", misl)
        if misl and changed:
            self._say("missile_tone", URGENT)
            self._say("missile", URGENT)
        elif misl and self._quiet("missile", self._p("missile", "repeat_s", 2)):
            self._say("missile", URGENT)
        elif changed and not misl:
            self._say("missile_clear", NORMAL)

        self._terrain(inst, landed, gear_up, gear_down)

        # Modes.
        if mode:
            changed, _ = self._changed("mode", "SCM" if scm else "NAV" if nav else mode)
            if changed and scm:
                self._say("scm", LOW)
                self._armed = {k: v for k, v in self._armed.items() if not k.startswith("sh")}
                self._prev["charging"] = True
                self._shield_dropped = False
            elif changed and nav:
                self._say("nav", LOW)
        if self._rose("spooled", nav and mm.get("spooled") is True):
            self._say("quantum_ready", LOW)
        coupled = ((fl.get("settings") or {}).get("ifcs_coupled") or {}).get("active")
        if isinstance(coupled, bool):
            changed, _ = self._changed("coupled", coupled)
            if changed:
                self._say("coupled" if coupled else "decoupled", LOW)
        if gear_up or gear_down:
            changed, _ = self._changed("gear", "up" if gear_up else "down")
            if changed:
                self._say("gear_up" if gear_up else "gear_down", LOW)
        prox = _light(ann.get("prox")) == "major" and not landed and gear_up
        if (self._rose("prox", prox) or prox) and self._quiet("proximity", self._p("proximity", "repeat_s", 8)):
            self._say("proximity", NORMAL)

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

        # Damaged systems: a warning light going to MAJOR.
        for field, key in (("pwr", "power_damaged"), ("thr", "thrusters_damaged"), ("wpn", "weapons_damaged"),
                           ("cool", "cooler_damaged"), ("qdrv", "quantum_damaged"), ("radr", "radar_damaged")):
            if self._rose("ann_" + field, _light(ann.get(field)) == "major"):
                self._say(key, NORMAL)
        if self._rose("ann_shld", scm and _light(ann.get("shld")) == "major"):
            self._say("shield_generator_damaged", NORMAL)

        # Fuel, boost and G.
        boost = inst.get("boost") or {}
        if self._rose("boost_crit", boost.get("critical") is True) and self._quiet("boost_critical", self._p("boost_critical", "quiet_s", 20)):
            self._say("boost_critical", NORMAL)
        for field, key in (("hydrogen_fuel", "bingo_fuel"), ("quantum_fuel", "quantum_fuel_low")):
            v = _num(inst.get(field))
            # Only a share 0..1 can be judged; a tank in other units is left alone.
            if v is not None and 0 <= v <= 1 and self._fell_below("fuel_" + field, v, self._p(key, "below_pct", 20) / 100):
                self._say(key, NORMAL)
        g = _gauge(inst.get("g_meter"))
        if g is not None and g >= self._p("over_g", "above_pct", 90) / 100 and self._quiet("over_g", self._p("over_g", "quiet_s", 10)):
            self._say("over_g", NORMAL)

    def _terrain(self, inst: dict, landed: bool, gear_up: bool, gear_down: bool) -> None:
        alt = _num(inst.get("radar_altitude"))
        if alt is None or alt <= 0:
            alt = _num(inst.get("altitude"))
        if alt is None or alt >= NO_ALTITUDE or alt > FLIGHT_ONLY_BELOW_M or alt < 0 or landed:
            self._alt = None
            self._sink = 0.0
            self._prev.pop("pull", None)
            return
        prev = self._alt
        # The sink rate is worked out from the height itself, a few times a second, so it
        # does not rest on the sign or unit of the game's own vertical speed.
        if prev is None:
            self._alt = (alt, self._now)
            return
        dt = self._now - prev[1]
        if dt < 0.15:
            return
        rate = (prev[0] - alt) / dt            # m/s, positive when sinking
        if dt > 3 or abs(rate) > 2000:         # a gap or a jump (quantum, respawn): start over
            self._alt, self._sink = (alt, self._now), 0.0
            return
        self._sink = 0.6 * self._sink + 0.4 * rate
        self._alt = (alt, self._now)
        sink = self._sink

        pulling = False
        if gear_up and sink > self._p("pull_up", "min_sink", 5) and alt / sink < self._p("pull_up", "seconds_to_ground", 5):
            pulling = True
            first = self._rose("pull", True)
            if first:
                self._say("pull_up_tone", URGENT - 5)
            if first or self._quiet("pull_up", self._p("pull_up", "repeat_s", 1.5)):
                self._say("pull_up", URGENT - 5)
        else:
            self._prev["pull"] = False
        if (not pulling and gear_up and sink > 0.5 and alt < self._p("too_low_gear", "altitude_m", 50)
                and self._quiet("too_low_gear", self._p("too_low_gear", "repeat_s", 6))):
            self._say("too_low_gear", HIGH)

        # Landing heights, gear down and sinking: said as the height is passed, once a descent.
        for key in ("alt_100", "alt_50", "alt_30", "alt_10"):
            h = self._p(key, "altitude_m", float(key[4:]))
            if alt > h * 1.3:
                self._armed[key] = True
            elif gear_down and sink > 0.3 and prev[0] > h >= alt and self._armed.get(key):
                self._armed[key] = False
                self._say(key, NORMAL)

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
        if not used:
            return
        if noise + decoy == 0:
            self._say("countermeasures_out", HIGH)
            return
        said = False
        if ch_n and noise < int(prev_n):
            left = self._p("bingo_chaff", "left", 4)
            if noise <= left < int(prev_n):
                said = self._say("bingo_chaff", NORMAL) or said
        if ch_d and decoy < int(prev_d):
            left = self._p("bingo_flares", "left", 4)
            if decoy <= left < int(prev_d):
                said = self._say("bingo_flares", NORMAL) or said
        if not said and self._quiet("chaff_flares", self._p("chaff_flares", "quiet_s", 4)):
            self._say("chaff_flares", LOW)

    def _weapons(self, weapons: list) -> None:
        if "weapon_inop" not in self.cfg:
            return
        names = set()
        out = False
        for w in weapons:
            if not isinstance(w, dict) or not w.get("name"):
                continue
            name = str(w["name"])
            names.add(name)
            bad = w.get("is_powered") is True and w.get("ready_to_fire") is not True
            if not bad:
                self._since.pop("w_" + name, None)
                self._prev["wr_" + name] = False
            else:
                start = self._since.setdefault("w_" + name, self._now)
                if self._now - start >= INOP_AFTER_S and not self._prev.get("wr_" + name):
                    self._prev["wr_" + name] = True
                    out = True
        before = self._prev.get("w_names")
        self._prev["w_names"] = names
        if isinstance(before, set) and before - names:
            out = True                       # a weapon left the list while we sat in the same seat
        if out and self._quiet("weapon_inop", self._p("weapon_inop", "quiet_s", 10)):
            self._say("weapon_inop", NORMAL)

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
        if self._fell_below("oxygen", _gauge(vit.get("oxygen")), self._p("oxygen_low", "below_pct", 25) / 100):
            self._say("oxygen_low", HIGH)
        if self._fell_below("thirst", _gauge(vit.get("thirst")), self._p("hydration_low", "below_pct", 25) / 100):
            self._say("hydration_low", LOW)
        if self._fell_below("hunger", _gauge(vit.get("hunger")), self._p("nutrition_low", "below_pct", 25) / 100):
            self._say("nutrition_low", LOW)
        env = actor.get("environment")
        if isinstance(env, dict):
            if self._rose("unbreathable", env.get("breathable_atmosphere") is False) and self._quiet("unbreathable", self._p("unbreathable", "quiet_s", 60)):
                self._say("unbreathable", NORMAL)
            rad = _num(env.get("ambient_radiation_rate")) or 0.0
            if self._rose("radiation", rad > self._p("radiation", "above", 0)) and self._quiet("radiation", self._p("radiation", "quiet_s", 60)):
                self._say("radiation", NORMAL)
        hr = _num(vit.get("heart_rate"))
        if hr is not None and self._rose("heart", hr > self._p("heart_rate_high", "bpm", 150)) and self._quiet("heart_rate_high", self._p("heart_rate_high", "quiet_s", 60)):
            self._say("heart_rate_high", LOW)
