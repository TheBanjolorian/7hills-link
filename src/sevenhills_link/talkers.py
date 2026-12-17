"""Who talks now, for the pills in the window's top row (0.37.0).

Every net already says who talks in it (voicenet's `talking`). This puts those names in one list
across all nets, and keeps a name a few seconds after its talk ended so the last one to talk can
still be read: push to talk is often shorter than a glance at the window.
"""

from __future__ import annotations

LINGER = 3.0   # seconds a name stays, greyed, after its talk ended
TAG_MAX = 12   # letters of a net's label used as its tag when it has none of its own


class Talkers:
    """Call update() with the voice part of Core.status() each time the status is made."""

    def __init__(self) -> None:
        self._seen: dict[tuple[str, str], dict] = {}   # (net id, name) -> since, last, tag, label, color

    def update(self, voice: dict, now: float) -> list[dict]:
        """Those talking, whoever began first at the front, then those who just stopped, latest first."""
        live = set()
        if voice.get("on") and voice.get("running"):
            for n in voice.get("nets") or []:
                if not n.get("on"):
                    continue
                label = str(n.get("label") or "")
                for name in n.get("talking") or []:
                    key = (str(n.get("id")), str(name))
                    live.add(key)
                    e = self._seen.setdefault(key, {"since": now})
                    e.update(last=now, label=label, tag=str(n.get("tag") or label[:TAG_MAX]), color=n.get("color"))
        else:
            self._seen.clear()
        for key in [k for k, e in self._seen.items() if k not in live and now - e["last"] > LINGER]:
            del self._seen[key]
        rows = [{"net": k[0], "name": k[1], "tag": e["tag"], "label": e["label"], "color": e["color"],
                 "talking": k in live, "ago": round(now - e["last"], 1), "_since": e["since"], "_last": e["last"]}
                for k, e in self._seen.items()]
        rows.sort(key=lambda r: (0, r["_since"]) if r["talking"] else (1, -r["_last"]))
        return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
