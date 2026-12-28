"""What the iCUE widget for the Corsair Xeneon Edge reads from 7Hills Link (trial, decided 2026-12-27).

The widget came with 0.58.0 and is not handed out any more; its code is no longer in this repository.
This door stays for those who have it. The widget is a web page inside iCUE. It asks GET /v1/widget on the same
local server as the Stream Deck plugin (deckfeed.py), four times a second, with a key of its own:

- the key is made here, kept in widget.json in the client's data folder and stays the same between
  starts, so a member who had to paste it in the widget pastes it once. "New key" makes another;
- it opens /v1/widget and nothing else. That answer is read-only and made field by field below: no
  passphrase to the game, no key to 7Net, no aUEC, no health of anybody but the member;
- a page on the web is refused by its Origin header, whatever key it has. The widget is no web site:
  iCUE's pages have the origin "null", a file or this PC.

iCUE lets a widget follow a file but tells it only when the file changes, so while no widget asks,
widget.json is written again every few seconds with a new time in it.
"""

from __future__ import annotations

import json
import re
import secrets
import time
import urllib.parse
from pathlib import Path

API = 1
FILE = "widget.json"
KEY = re.compile(r"^[A-Za-z0-9_-]{43}$")
SEEN_S = 5.0             # asked within this: a widget is connected
REWRITE_S = 5.0
LOOPBACK = ("localhost", "127.0.0.1", "::1")
# The game's order of the shield's faces, the same as the callouts use.
FACES = ("front", "back", "left", "right")


def origin_ok(origin: str | None) -> bool:
    """May a page from there read the answer? Never a web site; the key is asked for all the same."""
    if origin is None or origin == "null":
        return True
    try:
        u = urllib.parse.urlsplit(origin)
        host = u.hostname
    except ValueError:
        return False
    if u.scheme in ("http", "https"):
        return host in LOOPBACK
    return bool(u.scheme)


class WidgetKey:
    def __init__(self, folder: Path) -> None:
        self.file = folder / FILE
        self.key = ""
        self.port: int | None = None
        self.asked_at = 0.0
        self.origin: str | None = None
        self._written = 0.0

    def start(self, port: int | None) -> None:
        self.port = port
        try:
            kept = json.loads(self.file.read_text(encoding="utf-8")).get("key")
        except (OSError, ValueError, AttributeError):
            kept = None
        self.key = kept if isinstance(kept, str) and KEY.match(kept) else secrets.token_urlsafe(32)
        self.write()

    def renew(self) -> None:
        self.key, self.asked_at = secrets.token_urlsafe(32), 0.0
        self.write()

    def write(self) -> None:
        # Written in place, not swapped in: a file that is replaced is lost to whoever follows it.
        self._written = time.time()
        try:
            self.file.write_text(json.dumps({"api": API, "port": self.port, "key": self.key, "at": int(self._written)}), encoding="utf-8")
        except OSError:
            pass

    @property
    def connected(self) -> bool:
        return time.time() - self.asked_at < SEEN_S

    def tick(self) -> None:
        if self.key and not self.connected and time.time() - self._written >= REWRITE_S:
            self.write()


# ------------------------------------------------------------------ the answer

def _d(v) -> dict:
    return v if isinstance(v, dict) else {}


def _n(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e12 else None


def _pct(v) -> int | None:
    n = _n(v)
    return None if n is None else round(max(0.0, min(1.0, n)) * 100)


def _gauge(v) -> int | None:
    g = _d(v)
    top = _n(g.get("max"))
    return _pct((_n(g.get("current")) or 0.0) / top) if top else None


def _tail(v, prefix: str) -> str:
    return str(v or "").upper().removeprefix(prefix)


def ship_name(cls) -> str | None:
    """"AEGS_Idris_P" and "Aegis Gladius" as a member says them, without the maker's four letters."""
    words = re.sub(r"_\d{6,}$", "", str(cls or "")).replace("_", " ").split()
    if len(words) > 1 and re.fullmatch(r"[A-Z]{3,4}", words[0]):
        words = words[1:]
    return " ".join(words)[:40] or None


def ship_of(frame: dict | None) -> dict | None:
    vs = _d(_d(_d(frame).get("vehicle")).get("state"))
    if not vs:
        return None
    fl = _d(vs.get("flight"))
    ins, st, sh = _d(fl.get("instruments")), _d(fl.get("state")), _d(vs.get("shields"))
    mode = _tail(_d(vs.get("master_mode")).get("mode"), "VEHICLE_MASTER_MODE_")
    faces = [_pct(f) or 0 for f in sh.get("faces") or []] if isinstance(sh.get("faces"), list) else []
    return {
        "name": ship_name(vs.get("class_name") or vs.get("name")),
        "mode": "NAV" if mode in ("NAV", "NAVIGATION") else mode if mode in ("SCM", "STEALTH") else None,
        "speed": _n(ins.get("speed")) or 0.0,
        # In space the game sends the largest number there is; _n leaves it out.
        "altitude": _n(ins.get("altitude")),
        "g": _n(_d(ins.get("g_meter")).get("current")),
        "heading": _n(ins.get("heading")),
        "gear": {"DEPLOYED": "down", "RETRACTED": "up", "DEPLOYING": "moving", "RETRACTING": "moving"}.get(
            _tail(st.get("gear"), "VEHICLE_COMPONENT_DEPLOYMENT_STATE_")),
        "landed": st.get("is_landed") is True,
        "hull": _pct(vs.get("health")),
        "hydrogen": _pct(ins.get("hydrogen_fuel")),
        "quantum": _pct(ins.get("quantum_fuel")),
        "shield": _pct(sh.get("level")),
        "faces": dict(zip(FACES, faces)) if len(faces) == 4 else None,
    }


def body_of(frame: dict | None) -> dict | None:
    v = _d(_d(_d(frame).get("actor")).get("vitals"))
    if not v:
        return None
    # The game counts hunger and thirst down from full, as the bars on 7Net show them.
    return {"health": _gauge(v.get("health")), "oxygen": _gauge(v.get("oxygen")), "food": _gauge(v.get("hunger")), "water": _gauge(v.get("thirst"))}


def party_of(view: dict | None, place=lambda _id: None) -> dict | None:
    """Who is in the party, and the ship or the place each is in. Health is never passed on."""
    v = _d(view)
    if not _d(v.get("party")):
        return None
    people = []
    for p in v.get("players") or []:
        p = _d(p)
        where = place(_d(p.get("location")).get("place_id"))
        ship = ship_name(p.get("ship_label"))
        seat = str(p.get("seat_name") or p.get("crew_role") or "").replace("_", " ").lower() or None
        if ship:
            text = " · ".join(t for t in (ship, seat or where) if t)
        else:
            text = " · ".join(t for t in ({"foot": "On foot", "eva": "EVA"}.get(p.get("status"), "In game"), where) if t)
        people.append({"name": str(p.get("name") or "?")[:40], "text": text[:80], "me": p.get("user_id") == v.get("me")})
    return {"name": str(v["party"].get("name") or "Party")[:60], "people": people[:40]}


def nav_of(view: dict | None) -> list[dict]:
    keep = ("id", "kind", "name", "body", "body_name", "lat", "lon", "space", "place_id", "qt_name", "at")
    return [{k: t.get(k) for k in keep} for t in _d(view).get("nav") or [] if isinstance(t, dict)][:80]


def voice_of(voice: dict | None) -> dict | None:
    if not isinstance(voice, dict):
        return None
    nets = [{"label": str(n.get("label") or "")[:40], "talking": [str(t)[:40] for t in n.get("talking") or []], "me": bool(n.get("me"))}
            for n in voice.get("nets") or [] if n.get("type") != "send" and n.get("on") is not False]
    talkers = [{"name": str(t.get("name") or "?")[:40], "label": str(t.get("label") or "")[:40]} for t in voice.get("talkers") or []]
    return {"on": bool(voice.get("on")), "muted": bool(voice.get("deaf")), "nets": nets[:20], "talkers": talkers[:6]}


def answer(feed) -> dict:
    """Everything the widget shows. `feed` is the DeckFeed."""
    status, frame, view, where = feed.status_payload(), feed.frame_payload(), feed.view, feed.where_payload()
    places = getattr(getattr(feed.core, "tracker", None), "places", None)

    def place(pid):
        try:
            return places.name_of(pid) if places and pid else None
        except Exception:  # noqa: BLE001 - a place without a name is no reason to answer nothing
            return None

    state = _d(_d(_d(frame).get("actor")).get("state"))
    seated = str(state.get("locomotion") or "").upper().endswith("SEATED")
    return {
        "api": API, "version": status["version"], "game": status["game"], "telemetry": status["telemetry"],
        "net": bool(status["linked"] and not feed.view_error), "linked": status["linked"],
        "seated": seated, "role": _tail(state.get("crew_role"), "ACTOR_CREW_ROLE_").replace("UNSPECIFIED", "").replace("_", " ").title() or None,
        "place": place(_d(where).get("place_id")),
        "ship": ship_of(frame), "body": body_of(frame),
        "party": party_of(view, place), "nav": nav_of(view), "where": where,
        "voice": voice_of(feed.voice_payload()), "timers": feed.timers_payload(),
    }
