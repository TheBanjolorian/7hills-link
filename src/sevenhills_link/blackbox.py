"""The black box: the last minutes of telemetry, sent to 7Net when the player dies, goes down
or loses the ship they fly, or presses "Save black box".

Link keeps a ring buffer of 5 minutes at 5 samples a second (the same pace as the voice
callouts) in memory. Nothing is sent while playing. On a trigger it cuts the last 2 minutes,
gzips them and posts them to 7Net (POST /api/link/blackbox). When 7Net cannot be reached the
recording waits in a queue folder and is sent later.

Key moments ("shields down", "thrusters damaged" ...) come from the voice callouts' own rules:
a second, silent callouts.Engine runs on the same frames with every published flight rule, so
the markers say what the voice would have said, whether or not the member has voice on.

What 7Net does with a recording: docs/wiki/black-box.md in the 7Net repo.
"""

from __future__ import annotations

import base64
import gzip
import json
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import __version__
from .callouts import Engine
from .situation import NO_ALTITUDE

HZ = 5
KEEP_S = 300          # ring buffer
SEND_S = 120          # sent per recording
AFTER_S = 2           # seconds kept after the moment of the trigger
DEDUPE_S = 45         # a second trigger this close to a recording's end is the same incident
CORPSE_DELAY_S = 30   # the corpse line comes about 30 s after the death (measured in Game.log)
QUEUE_MAX = 20
QUEUE_DAYS = 7
RETRY_S = 120

# Flight rules that become markers. Modes, gear, altitude calls, every chaff/flare use and
# the missile tone are left out: they are not moments anyone looks for afterwards.
MARK_KEYS = {
    "missile", "missile_clear", "shields_half", "shields_low", "shields_down", "shields_restored",
    "front_shield_down", "rear_shield_down", "port_shield_down", "starboard_shield_down",
    "taking_hits", "under_fire_nav", "hull_hit", "hull_75", "hull_50", "hull_25", "hull_critical",
    "bingo_chaff", "bingo_flares", "countermeasures_out", "weapon_inop",
    "power_damaged", "thrusters_damaged", "weapons_damaged", "shield_generator_damaged",
    "cooler_damaged", "quantum_damaged", "radar_damaged", "boost_critical", "over_g", "pull_up", "proximity",
    "sink_rate", "terrain",
}
FACE_DEFAULTS = {"front_shield_down": {"face_index": 0}, "rear_shield_down": {"face_index": 1},
                 "port_shield_down": {"face_index": 2}, "starboard_shield_down": {"face_index": 3}}
LIGHTS = ("pwr", "wpn", "thr", "shld", "cool", "qdrv", "radr", "prox", "hit", "misl")
POWER = ("powerplants", "engines", "weapons", "coolers", "life_support", "sensors", "shield_generators", "shield_emitters")

_TS = re.compile(r"^<(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z?>")
_ATTACH = re.compile(r"<AttachmentReceived> Player\[([^\]]+)\] Attachment\[body_[A-Za-z0-9_]*?_(\d+), .*Port\[Body_ItemPort\]")
_CORPSE = re.compile(r"CSCActorCorpseUtils.*Item 'body_[A-Za-z0-9_]*?_(\d+) - Class")
_DEAD = re.compile(r"<\[ActorState\] Dead>.*Actor '([^']+)'")
_CRASH = re.compile(r"<FatalCollision>.*PlayerPilot: 1\]")


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _r(v: float | None, n: int) -> float | None:
    return None if v is None else round(v, n)


def _metres(v) -> int | None:
    """An altitude in whole metres, or None: missing, or in space (the game sends FLT_MAX there)."""
    x = _num(v)
    if x is None or x != x or x >= NO_ALTITUDE:
        return None
    return round(x)


def _tail(v) -> str:
    return v.rsplit("_", 1)[-1] if isinstance(v, str) else ""


def _light(v) -> int | None:
    if not isinstance(v, str) or not v:
        return None
    return 2 if "MAJOR" in v else 1 if "MINOR" in v else 0


def _bool01(v) -> int | None:
    return None if not isinstance(v, bool) else int(v)


def _ratio(pair) -> float | None:
    if not isinstance(pair, dict):
        return None
    cur, mx = _num(pair.get("current")), _num(pair.get("max"))
    if cur is None or not mx:
        return None
    return round(cur / mx, 3)


def sample(frame: dict | None) -> dict | None:
    """The few values the black box keeps from one telemetry frame. None without a frame."""
    if not isinstance(frame, dict):
        return None
    actor = frame.get("actor") if isinstance(frame.get("actor"), dict) else {}
    st = actor.get("state") if isinstance(actor.get("state"), dict) else {}
    vit = actor.get("vitals") if isinstance(actor.get("vitals"), dict) else {}
    env = actor.get("environment") if isinstance(actor.get("environment"), dict) else {}
    veh = frame.get("vehicle") if isinstance(frame.get("vehicle"), dict) else {}
    vs = veh.get("state") if isinstance(veh.get("state"), dict) else None
    s: dict = {
        "loco": _tail(st.get("locomotion")) or None,
        "seat": st.get("seat_name") if isinstance(st.get("seat_name"), str) else None,
        "role": _tail(st.get("crew_role")) or None,
        "hp": _ratio(vit.get("health")),
        "o2": _ratio(vit.get("oxygen")),
        # Pressure where the member is, in atm: aboard that is the cabin, so a breach shows as a drop.
        "pr": _r(_num(vit.get("pressure")), 2),
        "rad": _r(_num(env.get("ambient_radiation_rate")), 3),
        "veh": None, "cls": None,
    }
    if vs:
        fl = vs.get("flight") if isinstance(vs.get("flight"), dict) else {}
        ins = fl.get("instruments") if isinstance(fl.get("instruments"), dict) else {}
        boost = ins.get("boost") if isinstance(ins.get("boost"), dict) else {}
        sh = vs.get("shields") if isinstance(vs.get("shields"), dict) else {}
        faces = sh.get("faces")
        ann = vs.get("annunciators") if isinstance(vs.get("annunciators"), dict) else {}
        pw = vs.get("power") if isinstance(vs.get("power"), dict) else {}
        mm = vs.get("master_mode") if isinstance(vs.get("master_mode"), dict) else {}
        fst = fl.get("state") if isinstance(fl.get("state"), dict) else {}
        sett = fl.get("settings") if isinstance(fl.get("settings"), dict) else {}

        def ifcs(name: str, part: str) -> int | None:
            v = sett.get(name)
            return _bool01(v.get(part)) if isinstance(v, dict) else None
        qdrv = ann.get("qdrv")
        s.update({
            "veh": vs.get("name") if isinstance(vs.get("name"), str) else None,
            "cls": vs.get("class_name") if isinstance(vs.get("class_name"), str) else None,
            # From 0.32.0, what the callout rules read, so 7Net can replay a recording through them
            # (/admin/callouts): gear, VTOL, landed, vertical speed, the IFCS settings, air, G, fuel.
            "vtype": _tail(vs.get("type")) or None,
            "gear": _tail(fst.get("gear")) or None,
            "vtol": _tail(fst.get("vtol")) or None,
            "land": _bool01(fst.get("is_landed")),
            "vsi": _r(_num(ins.get("vertical_speed_indicator")), 1),
            "cpl": ifcs("ifcs_coupled", "enabled"),
            "gs_e": ifcs("ifcs_g_safe", "enabled"), "gs_a": ifcs("ifcs_g_safe", "active"),
            "esp_e": ifcs("ifcs_esp", "enabled"), "esp_a": ifcs("ifcs_esp", "active"),
            "dens": _r(_num(ins.get("atmospheric_density")), 4),
            "g": _ratio(ins.get("g_meter")),
            "h2": _r(_num(ins.get("hydrogen_fuel")), 3),
            # Quantum mode: the QDRV light is lit (even NOMINAL) while it is on, OFF otherwise.
            "qmode": None if not isinstance(qdrv, str) or not qdrv else int(any(x in qdrv.upper() for x in ("NOMINAL", "MINOR", "MAJOR"))),
            "shield": _r(_num(sh.get("level")), 3),
            "faces": [_r(_num(x), 3) for x in faces[:12]] if isinstance(faces, list) and faces else None,
            "hull": _r(_num(vs.get("health")), 3),
            "mode": _tail(mm.get("mode")) or None,
            "speed": _r(_num(ins.get("speed")), 1),
            # The same two values as the ship card on 7Net's /live: Altitude and Radar alt.
            "alt": _metres(ins.get("altitude")),
            "ralt": _metres(ins.get("radar_altitude")),
            "boost": _bool01(boost.get("engaged")),
            "boost_crit": _bool01(boost.get("critical")),
        })
        for k in LIGHTS:
            s["l_" + k] = _light(ann.get(k))
        for k in POWER:
            s["p_" + k] = _bool01(pw.get(k))
    wf = frame.get("weapons") if isinstance(frame.get("weapons"), dict) else None
    if wf:
        guns = [w for w in (wf.get("weapons") or []) if isinstance(w, dict)]
        s["guns_on"] = sum(1 for w in guns if w.get("is_powered") is True)
        s["guns_ready"] = sum(1 for w in guns if w.get("is_powered") is True and w.get("ready_to_fire") is True)
        for c in wf.get("countermeasures") or []:
            if isinstance(c, dict):
                kind = "decoy" if "DECOY" in str(c.get("type", "")) else "noise" if "NOISE" in str(c.get("type", "")) else None
                if kind:
                    s[kind] = _num(c.get("amount"))
    return s


def _log_time(line: str) -> float | None:
    m = _TS.match(line)
    if not m:
        return None
    try:
        return datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


class BlackBox:
    """Feed it frames (feed) and Game.log lines (feed_log_line); it sends recordings by itself."""

    def __init__(self, send: Callable[[dict], dict], ready: Callable[[], bool], queue_dir: Path,
                 published: Callable[[], list] = lambda: [], handle: Callable[[], str | None] = lambda: None) -> None:
        self._send = send
        self._ready = ready
        self._published = published
        self._handle = handle
        self.queue_dir = Path(queue_dir)
        self.enabled = True
        self._lock = threading.RLock()
        self._buf: deque = deque(maxlen=KEEP_S * HZ)      # (time, sample)
        self._events: deque = deque(maxlen=200)          # (time, game event)
        self._marks: deque = deque(maxlen=400)           # (time, callout key)
        self._engine = Engine()
        self._engine_cfg: str | None = None
        self._pending: dict | None = None                # {"trigger", "end"}
        self._last_end = 0.0
        self._bodies: set[str] = set()
        self._out: deque = deque()                       # recordings waiting for the sender thread
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._last_retry = 0.0
        self.sent = 0
        self.last: dict | None = None                    # {"at", "trigger", "vehicle", "ok", "error"}
        self.error: str | None = None
        self._thread = threading.Thread(target=self._run, name="blackbox", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def set_enabled(self, on: bool) -> None:
        with self._lock:
            self.enabled = bool(on)
            if not self.enabled:
                self._buf.clear()
                self._events.clear()
                self._marks.clear()
                self._pending = None

    def discard(self) -> None:
        """Throw away what waits to be sent, here and in the queue folder."""
        with self._lock:
            self._out.clear()
        try:
            for f in self.queue_dir.glob("*.json"):
                f.unlink(missing_ok=True)
        except OSError:
            pass

    # ------------------------------------------------------------ input
    def _configure(self) -> None:
        """The silent engine gets every published flight rule with 7Net's numbers."""
        cfg = {}
        for c in self._published() or []:
            key = str(c.get("key", "")) if isinstance(c, dict) else ""
            if key in MARK_KEYS:
                cfg[key] = c.get("params") if isinstance(c.get("params"), dict) else {}
        if not cfg:
            # Nothing from 7Net yet (not linked, or offline since start): the rules' own numbers,
            # with the face numbers from 7Net's catalog (lib/callout-catalog.mjs).
            cfg = {k: dict(FACE_DEFAULTS.get(k, {})) for k in MARK_KEYS}
        sig = json.dumps(cfg, sort_keys=True)
        if sig != self._engine_cfg:
            self._engine.configure(cfg)
            self._engine_cfg = sig

    def feed(self, frame: dict | None, events: list[str], now: float | None = None) -> None:
        """One telemetry frame, five times a second, with the game events since the last one."""
        now = time.time() if now is None else now
        with self._lock:
            if not self.enabled:
                return
            s = sample(frame)
            if s is not None:
                self._buf.append((now, s))
                try:
                    self._configure()
                    for key, _prio in self._engine.feed(frame, events, now=now):
                        if key in MARK_KEYS:
                            self._marks.append((now, key))
                except Exception:
                    pass                      # a marker must never stop the recording
            for ev in events or []:
                name = str(ev)
                self._events.append((now, _tail_event(name)))
                if "ACTOR_DEAD" in name:
                    self._trigger("dead", now)
                elif "ACTOR_DOWNED" in name:
                    self._trigger("downed", now)
            p = self._pending
            if p and now >= p["end"] + AFTER_S:
                self._pending = None
                self._cut(p["trigger"], p["end"])

    def feed_log_line(self, line: str, now: float | None = None) -> None:
        """A Game.log line. Only lines from the last two minutes can trigger: the follower reads
        the whole log at start, and an old death must not send anything."""
        now = time.time() if now is None else now
        with self._lock:
            if not self.enabled:
                return
            m = _ATTACH.search(line)
            if m:
                me = self._handle()
                if not me or m.group(1).lower() == me.lower():
                    self._bodies.add(m.group(2))
                return
            if "CSCActorCorpseUtils" not in line and "<[ActorState] Dead>" not in line and "<FatalCollision>" not in line:
                return
            at = _log_time(line)
            if at is None or now - at > 120:
                return
            if (m := _CORPSE.search(line)) and m.group(1) in self._bodies:
                self._trigger("dead", at - CORPSE_DELAY_S)
            elif (m := _DEAD.search(line)):
                me = self._handle()
                if not me or m.group(1).lower() == me.lower():
                    self._trigger("dead", at)
            elif _CRASH.search(line):
                self._trigger("ship_lost", at)

    def save(self, now: float | None = None) -> bool:
        """The "Save black box" button: the last 2 minutes, now. False when nothing is recorded."""
        now = time.time() if now is None else now
        with self._lock:
            if not self._buf:
                return False
            self._cut("manual", now, force=True)
            return True

    def _trigger(self, trigger: str, at: float) -> None:
        if abs(at - self._last_end) < DEDUPE_S:
            return
        if self._pending:
            if abs(at - self._pending["end"]) < DEDUPE_S:
                # Same incident: a death beats going down, the earliest moment is kept.
                if trigger == "dead":
                    self._pending["trigger"] = "dead"
                self._pending["end"] = min(self._pending["end"], at)
                return
        self._pending = {"trigger": trigger, "end": at}

    # ------------------------------------------------------------ output
    def _cut(self, trigger: str, end: float, force: bool = False) -> None:
        start = end - SEND_S
        rows = [(t, s) for t, s in self._buf if start <= t <= end + AFTER_S]
        if not rows:
            self.last = {"at": time.time(), "trigger": trigger, "vehicle": None, "ok": False, "error": "No telemetry recorded"}
            return
        if not force:
            self._last_end = end
        rec = build(trigger, rows, [(t, e) for t, e in self._events if start <= t <= end + AFTER_S],
                    [(t, k) for t, k in self._marks if start <= t <= end + AFTER_S], end)
        self._out.append(rec)
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(timeout=RETRY_S)
            self._wake.clear()
            while True:
                with self._lock:
                    rec = self._out.popleft() if self._out else None
                if rec is None:
                    break
                self._deliver(rec)
            if time.time() - self._last_retry >= RETRY_S:
                self._last_retry = time.time()
                self._retry_queue()

    def _deliver(self, rec: dict, queued: Path | None = None) -> bool:
        body = {"v": 1, "data": encode(rec)}
        info = {"at": time.time(), "trigger": rec.get("trigger"), "vehicle": rec.get("vehicle_class"), "ok": False, "error": None}
        try:
            if not self._ready():
                raise ConnectionError("not linked")
            self._send(body)
            info["ok"] = True
            self.sent += 1
            self.error = None
            if queued:
                queued.unlink(missing_ok=True)
        except Exception as e:  # noqa: BLE001
            status = getattr(e, "status", 0)
            msg = getattr(e, "message", None) or str(e)
            info["error"] = str(msg)[:160]
            if status and 400 <= status < 500 and status not in (401, 429):
                # 7Net refused this recording (rank, size, format): sending it again changes nothing.
                if queued:
                    queued.unlink(missing_ok=True)
                self.error = info["error"]
            elif not queued:
                self._enqueue(body)
        self.last = info
        return bool(info["ok"])

    def _enqueue(self, body: dict) -> None:
        try:
            self.queue_dir.mkdir(parents=True, exist_ok=True)
            files = sorted(self.queue_dir.glob("*.json"))
            for old in files[: max(0, len(files) - QUEUE_MAX + 1)]:
                old.unlink(missing_ok=True)
            (self.queue_dir / f"{int(time.time() * 1000)}.json").write_text(json.dumps(body), encoding="utf-8")
        except OSError:
            pass

    def _retry_queue(self) -> None:
        try:
            files = sorted(self.queue_dir.glob("*.json"))
        except OSError:
            return
        for f in files:
            try:
                if time.time() - f.stat().st_mtime > QUEUE_DAYS * 86400:
                    f.unlink(missing_ok=True)
                    continue
                body = json.loads(f.read_text(encoding="utf-8"))
                rec = decode(body.get("data", ""))
            except (OSError, ValueError):
                f.unlink(missing_ok=True)
                continue
            if not self._deliver(rec, queued=f):
                break                      # still offline: try the rest next time

    def status(self) -> dict:
        with self._lock:
            secs = round(self._buf[-1][0] - self._buf[0][0]) if len(self._buf) > 1 else 0
            try:
                queued = len(list(self.queue_dir.glob("*.json")))
            except OSError:
                queued = 0
            last = dict(self.last) if self.last else None
            if last:
                last["ago"] = round(time.time() - last.pop("at"))
            return {"on": self.enabled, "seconds": secs, "queued": queued, "sent": self.sent, "last": last, "error": self.error}


def _tail_event(name: str) -> str:
    n = name.upper()
    for k in ("ACTOR_DEAD", "ACTOR_DOWNED", "ACTOR_RESPAWN", "ACTOR_ENTER_SEAT", "ACTOR_LEAVE_SEAT"):
        if k in n:
            return k
    return n.rsplit("EVENT_TYPE_", 1)[-1][:40]


def _common(values: list) -> str | None:
    seen = [v for v in values if v]
    if not seen:
        return None
    return max(set(seen), key=seen.count)


def build(trigger: str, rows: list, events: list, marks: list, end: float) -> dict:
    """The recording as 7Net stores it: one column per value, times in ms from the first sample."""
    t0 = rows[0][0]
    cols: dict[str, list] = {}
    keys: list[str] = []
    for _, s in rows:
        for k in s:
            if k not in cols:
                cols[k] = []
                keys.append(k)
    for _, s in rows:
        for k in keys:
            cols[k].append(s.get(k))
    cols = {k: v for k, v in cols.items() if any(x is not None for x in v)}
    ms = lambda t: int(round((t - t0) * 1000))   # noqa: E731
    return {
        "v": 1, "trigger": trigger, "client_version": __version__, "hz": HZ,
        "start": int(t0 * 1000), "end": int(end * 1000),
        "vehicle_id": _common([s.get("veh") for _, s in rows]),
        "vehicle_class": _common([s.get("cls") for _, s in rows]),
        "seat": _common([s.get("seat") for _, s in rows]),
        "role": _common([s.get("role") for _, s in rows]),
        "t": [ms(t) for t, _ in rows],
        "c": cols,
        "events": [[ms(t), e] for t, e in events],
        "markers": [[ms(t), k] for t, k in marks],
    }


def encode(rec: dict) -> str:
    return base64.b64encode(gzip.compress(json.dumps(rec, separators=(",", ":")).encode())).decode()


def decode(data: str) -> dict:
    return json.loads(gzip.decompress(base64.b64decode(data)))
