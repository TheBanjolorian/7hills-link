"""The game's own list of every action, its default inputs and its press types.

7Net builds it from the game files (tools/gaming-pc/export-bindings.py in the 7Net repo:
Data/Libs/Config/defaultProfile.xml and Data/Localization/english/global.ini) and serves it
with the rest of the dump at /api/sc-data/<channel>/bindings.json. Link keeps the last one
per channel in %LOCALAPPDATA%\\7HillsLink\\catalogue\\ and asks again twice a day.

Without a catalogue the bindings still show: names fall back to actionmaps.action_label, there is no
list to pick a new one from, and no press type is offered beyond the action's default (Link never writes
a mode it does not know the game has).

Format (version 1):
  {"format": 1, "channel": "live", "version": "4.10.3-LIVE.123", "build": "4.10.201.48085",
   "modes": [{"name": "double_tap", "label": "Double tap", "multiTap": 2, "onHold": false, ...}],
   "maps": [{"name": "spaceship_general", "label": "Vehicles - General", "category": "Flight",
             "actions": [{"name": "v_toggle_landing_system", "label": "Landing gear (toggle)",
                          "desc": "...", "mode": "tap", "ui": true, "axis": false,
                          "defaults": {"kb": "n", "mo": "", "gp": "", "js": ""}}]}]}
"""

from __future__ import annotations

import gzip
import json
import threading
import time
import urllib.request
from pathlib import Path

from .paths import sub

REFRESH_S = 12 * 3600
KINDS = ("kb", "mo", "js", "gp")


def mode_label(name: str) -> str:
    s = (name or "").replace("_", " ").strip()
    return s[:1].upper() + s[1:] if s else ""


class Catalogue:
    def __init__(self, base: str, user_agent: str, root: Path | None = None) -> None:
        self.base = base.rstrip("/")
        self.ua = user_agent
        self.root = root or sub("catalogue")
        self.lock = threading.RLock()
        self.data: dict[str, dict] = {}          # channel -> catalogue
        self.index: dict[str, dict] = {}         # channel -> {action: entry with "map"}
        # 0.48.0: channel -> {(action map, action): entry}. The game has some actions in two maps (Pitch in
        # the ship and in a ground vehicle), each with its own default; index holds only the first.
        self.pairs: dict[str, dict] = {}
        self.fetched: dict[str, float] = {}
        self.error: str | None = None
        for p in self.root.glob("*.json"):
            try:
                self._set(p.stem.upper(), json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue

    # ---------------------------------------------------------------- loading

    def _set(self, channel: str, data: dict) -> None:
        if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("maps"), list):
            raise ValueError("not a bindings catalogue")
        idx: dict[str, dict] = {}
        pairs: dict[tuple[str, str], dict] = {}
        for m in data["maps"]:
            for a in m.get("actions") or []:
                if a.get("name"):
                    row = {**a, "map": m.get("name"), "map_label": m.get("label") or m.get("name"),
                           "category": m.get("category") or ""}
                    idx.setdefault(a["name"], row)
                    pairs.setdefault((m.get("name") or "", a["name"]), row)
        with self.lock:
            self.data[channel] = data
            self.index[channel] = idx
            self.pairs[channel] = pairs

    def load(self, data: dict, channel: str = "LIVE") -> None:
        """For tests and for a catalogue handed over by other code."""
        self._set(channel.upper(), data)

    def refresh(self, channel: str, force: bool = False) -> bool:
        channel = channel.upper()
        if not force and time.time() - self.fetched.get(channel, 0) < REFRESH_S:
            return False
        self.fetched[channel] = time.time()
        url = f"{self.base}/api/sc-data/{channel.lower()}/bindings.json"
        req = urllib.request.Request(url, headers={"User-Agent": self.ua, "Accept-Encoding": "gzip"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read(30_000_000)
                if r.headers.get("Content-Encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
            data = json.loads(raw)
            self._set(channel, data)
            (self.root / f"{channel.lower()}.json").write_text(json.dumps(data), encoding="utf-8")
            self.error = None
            return True
        except Exception as e:  # noqa: BLE001 - offline, not published yet, bad file
            if getattr(e, "code", None) == 404:
                self.error = f"No binding list for {channel} on 7Net yet"
            else:
                self.error = str(e)[:160]
            return False

    # ---------------------------------------------------------------- reading

    def has(self, channel: str) -> bool:
        return channel.upper() in self.data

    def info(self, channel: str) -> dict | None:
        d = self.data.get(channel.upper())
        if not d:
            return None
        return {"version": d.get("version"), "build": d.get("build"),
                "actions": len(self.index.get(channel.upper(), {})), "modes": len(d.get("modes") or [])}

    def action(self, channel: str, name: str) -> dict | None:
        return self.index.get(channel.upper(), {}).get(name)

    def entry(self, channel: str, actionmap: str, name: str) -> dict | None:
        """The row of an action in that action map, else the action wherever it is first."""
        return self.pairs.get(channel.upper(), {}).get((actionmap, name)) or self.action(channel, name)

    def rows(self, channel: str) -> list[dict]:
        """Every action of every action map, in the game's order."""
        return list(self.pairs.get(channel.upper(), {}).values())

    def label(self, channel: str, name: str) -> str | None:
        a = self.action(channel, name)
        return a.get("label") if a and a.get("label") else None

    def modes(self, channel: str) -> list[dict]:
        d = self.data.get(channel.upper()) or {}
        out = []
        for m in d.get("modes") or []:
            if m.get("name"):
                out.append({**m, "label": m.get("label") or mode_label(m["name"])})
        return out

    def mode_names(self, channel: str) -> set[str]:
        return {m["name"] for m in self.modes(channel)}

    def search(self, channel: str, query: str, limit: int = 40, ui_only: bool = True) -> list[dict]:
        words = [w for w in (query or "").lower().split() if w]
        out = []
        for name, a in self.index.get(channel.upper(), {}).items():
            if ui_only and not a.get("ui", True):
                continue
            hay = " ".join([name, a.get("label") or "", a.get("map_label") or "", a.get("category") or "",
                            a.get("desc") or ""]).lower()
            if all(w in hay for w in words):
                out.append(a)
        out.sort(key=lambda a: (0 if (a.get("label") or "").lower().startswith(words[0] if words else "") else 1,
                                a.get("category") or "", a.get("label") or a["name"]))
        return out[:limit]

    def default_input(self, channel: str, name: str, kind: str) -> str:
        a = self.action(channel, name) or {}
        return ((a.get("defaults") or {}).get(kind) or "").strip()

    def default_users(self, channel: str, kind: str, key: str) -> list[dict]:
        """Actions the game binds to this input by default (key without the device prefix)."""
        key = (key or "").strip().lower()
        if not key:
            return []
        return [a for a in self.index.get(channel.upper(), {}).values()
                if ((a.get("defaults") or {}).get(kind) or "").strip().lower() == key]
