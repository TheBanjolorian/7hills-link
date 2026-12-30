"""Game log events to 7Net: who died, what was destroyed, where people jumped, contracts, crimes.

7Net merges what every member's Link sends, by server (shard) and time, into evening and
battle reports: the more members send, the fuller the report. 7Net keeps what it reads from the
lines in the org's Intel, not the lines themselves.

Only these kinds of line leave the PC, and only from the tag on (no file paths, no IP address):

    <Join PU>                     the server (shard) the player joined
    <Vehicle Destroyed>           a vehicle destroyed: owner, driver, reason, credited killer
    OnOwnerRemoved … player       who was aboard a vehicle that was removed
    Port[Body_ItemPort]           the player's own body id (tells their own corpse from others)
    CSCActorCorpseUtils           a corpse: the first line of each burst (one line per item it held)
    <[ActorState] Dead>           the player died, and in which zone
    <FatalCollision>              a fatal crash, its zone, and whether the player flew
    CSCItemNavigation             quantum target, arrival, route ("from OM-1 to Daymar")
    <RequestLocationInventory>    the station or place whose inventory was opened
    <EndMission>                  a contract ended for the player: complete, failed, abandoned
    Added notification "…"        the game's on-screen notices: contracts, crimes, jurisdiction,
                                  rewards, party quantum calls, objectives

7Net reads the lines (lib/gamelog in the 7Net repo), so a change in how the game words one
needs no new client. Only LIVE is read.

What is sent, and when (the same rhythm as blueprints.py):
  - 7Hills Link starts / switched on:  Game.log from the top, and the logbackups files from
                                       the last 30 days not sent before            (a log read)
  - while the game runs:               new lines, in batches about every 30 s        (live)
Which logbackups files have been sent is kept in %LOCALAPPDATA%\\7HillsLink\\gamelog.json.
Each line carries a short hash so 7Net keeps it once, however often it is sent.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .log import log
from .wording import Words

BACKFILL_DAYS = 30       # 7Net takes lines from the last 30 days: older files are not read
LIVE_WAIT = 30.0         # s new lines wait for more before they are sent
MAX_RAW = 600            # characters of a line that are sent (7Net refuses longer)
CHUNK_ITEMS = 1000       # per request (7Net takes 3000)
REQUEST_GAP = 2.5        # s between requests
RETRY_AFTER = 60.0       # s to wait after a failed request
HEAD_BYTES = 256         # start of Game.log, compared to notice that the game made a new one
CORPSE_GAP = 60.0        # s: a corpse is logged as a burst of lines; the same body later = a new death

MARKS = (
    b"<Join PU>", b"<Vehicle Destroyed>", b"to unblock removal", b"Port[Body_ItemPort]",
    b"CSCActorCorpseUtils", b"<[ActorState] Dead>", b"<FatalCollision>", b"CSCItemNavigation::",
    b"<RequestLocationInventory>", b"<EndMission>", b"Added notification",
)
# Navigation lines worth sending; the rest of CSCItemNavigation is fuel and routing noise.
NAV_KEEP = ("selected point", "Arrived at Final Destination", "routing from", "Projected Start Location")

_TS = re.compile(r"^<(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z)>")
_HEAD = re.compile(r"^<[^>]+>\s*(?:\[[A-Za-z]+\]\s*)?")
_TAGS = re.compile(r"(?:\s*\[Team_[^\]]*\](?:\[[^\]]*\])*)\s*$")
# A person moved out of a vehicle that is being removed (destroyed): "child … name = <handle> to
# unblock removal of parent … name = <Ship_id> into zone host … name = <zone>". Elevators and the
# player's own attachments use the same tag and are left out.
_ABOARD = re.compile(r"Moving zone hosted child id = \d+ name = ([A-Za-z0-9_\-]+) to unblock removal of parent id = \d+ name = [A-Z]{3,5}_[A-Za-z0-9_]+_\d{9,}\b")
_CORPSE = re.compile(r"Item 'body_[A-Za-z0-9_]*?_(\d+) - Class")
_ITEM_NAME = re.compile(r"_\d{9,}$")


def first_timestamp(line: str) -> str | None:
    m = _TS.match(line)
    return m.group(1) if m else None


def _seconds(at: str) -> float:
    return datetime.strptime(at[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()


def digest(line: str) -> str:
    return hashlib.sha1(line.rstrip("\r\n").encode("utf-8", errors="replace")).hexdigest()[:20]


class Picker:
    """Decides line by line what is sent. One per log file: it remembers when each body last
    became a corpse, and a notification whose text runs on to the next line (a crime:
    "… against NAME:"). A player keeps the same body id after a respawn, so the same body can
    die again later; only the lines of one burst are left out."""

    def __init__(self, words: Words | None = None) -> None:
        self._words = words
        self._corpses: dict[str, float] = {}
        self._open: dict | None = None      # a notification waiting for its next line

    def feed(self, line: str) -> list[dict]:
        out: list[dict] = []
        if self._open is not None:
            item, self._open = self._open, None
            nxt = _TAGS.sub("", _HEAD.sub("", line.rstrip("\r\n"), count=1)).strip()
            if nxt and not nxt.startswith("<") and "Added notification" not in line:
                item["raw"] = (item["raw"] + " | " + nxt)[:MAX_RAW]
            out.append(item)
        raw_b = line.encode("utf-8", errors="replace")
        if not any(m in raw_b for m in MARKS):
            return out
        at = first_timestamp(line)
        if at is None:
            return out          # the echo of a notice on its own line, or a broken line
        if "to unblock removal" in line:
            m = _ABOARD.search(line)
            if not m or _ITEM_NAME.search(m.group(1)):
                return out      # an item, not a person
        elif "CSCActorCorpseUtils" in line:
            m = _CORPSE.search(line)
            if not m:
                return out
            t = _seconds(at)
            last = self._corpses.get(m.group(1))
            self._corpses[m.group(1)] = t
            if last is not None and t - last < CORPSE_GAP:
                return out      # the same burst
        elif "CSCItemNavigation::" in line and not any(k in line for k in NAV_KEEP):
            return out
        k = digest(line)            # of the line as the game wrote it, so it is the same line whatever is made of it
        if self._words:
            line = self._words.english(line)
        body = _TAGS.sub("", _HEAD.sub("", line.rstrip("\r\n"), count=1))
        item = {"at": at, "raw": body[:MAX_RAW], "k": k}
        if "Added notification" in line:
            i = line.find('Added notification "')
            text = line[i + 20:] if i >= 0 else ""
            if '"' not in text:
                self._open = item           # the text goes on in the next line
                return out
        out.append(item)
        return out

    def close(self) -> list[dict]:
        item, self._open = self._open, None
        return [item] if item else []


def scan_file(path: Path, words: Words | None = None) -> tuple[str | None, list[dict]]:
    """A whole log file: (the first timestamp in it, the lines to send)."""
    started: str | None = None
    picker = Picker(words)
    items: list[dict] = []
    with open(path, "rb") as f:
        for raw in f:
            if started is None and raw[:1] == b"<":
                started = first_timestamp(raw[:48].decode("ascii", errors="replace"))
            if picker._open is None and not any(m in raw for m in MARKS):
                continue
            items.extend(picker.feed(raw.decode("utf-8", errors="replace")))
    items.extend(picker.close())
    return started, items


class Watcher:
    """Reads LIVE's logs and hands what it finds to `send(live, sessions)`.

    The same shape as blueprints.Watcher: `tick()` is one round (the thread runs it once a
    second; the tests call it), other threads only leave orders and read `status()`.
    """

    def __init__(self, send: Callable[[bool, list[dict]], dict], folder: Callable[[], Path | None],
                 ready: Callable[[], bool], state_path: Path, on_error: Callable[[Exception], None] | None = None,
                 poll: float = 1.0, clock: Callable[[], float] = time.time) -> None:
        self._send = send
        self._folder = folder
        self._ready = ready
        self._on_error = on_error
        self._clock = clock
        self.state_path = Path(state_path)
        self.poll = poll
        self.enabled = False
        self._orders: list[str] = []
        self._backups_due = False
        self._read: dict[str, list] = self._load()
        self._log_path: Path | None = None
        self._head: bytes | None = None
        self._pos = 0
        self._buf = b""
        self._started: str | None = None
        self._words = Words()
        self._picker = Picker(self._words)
        self._caught_up = False
        self._old: list[dict] = []
        self._new: list[dict] = []
        self._new_since = 0.0
        self._queue: list[tuple[list[dict], list[str]]] = []
        self._next_request = 0.0
        self.state = "off"
        self.error: str | None = None
        self.sent = 0
        self.last_at: float | None = None
        self.files_left = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ switch

    def set_enabled(self, on: bool) -> None:
        if bool(on) != self.enabled:
            self._orders.append("on" if on else "off")
        self.enabled = bool(on)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="gamelog-events", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        on = self.enabled
        return {"state": self.state if on else "off", "error": self.error if on else None,
                "sent": self.sent, "last_ago": round(time.time() - self.last_at) if self.last_at else None,
                "files_left": self.files_left if on else 0}

    # ------------------------------------------------------------------ state file

    def _load(self) -> dict[str, list]:
        try:
            read = json.loads(self.state_path.read_text(encoding="utf-8")).get("read") or {}
            return {str(k): list(v) for k, v in read.items() if isinstance(v, list)} if isinstance(read, dict) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    def _save(self) -> None:
        try:
            self.state_path.write_text(json.dumps({"read": self._read}), encoding="utf-8")
        except OSError:
            pass

    # ------------------------------------------------------------------ the round

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001  a bad file or line must never end this thread
                log.warning("gamelog: round failed", exc_info=True)
            self._stop.wait(self.poll)

    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        while self._orders:
            order = self._orders.pop(0)
            if order == "on":
                self._reset_follow()
                self._backups_due = True
            elif order == "off":
                self._reset_follow()
                self._queue.clear()
                self._backups_due = False
                self.error, self.files_left, self._next_request = None, 0, 0.0
        if not self.enabled:
            return
        folder = self._folder()
        if folder is None:
            self.state = "no_live"
            return
        if not self._ready():
            self.state = "not_linked"
            return
        if self._head is None or self._backups_due:
            self._words.load(folder)
        if self._backups_due:
            self._backups_due = False
            self._queue_backups(folder / "logbackups")
        self._follow(folder / "Game.log", now)
        self._flush(now)
        self.files_left = sum(len(files) for _, files in self._queue)
        if not self.error:
            self.state = "reading" if (self._queue or self._old) else "watching"

    # ------------------------------------------------------------------ logbackups

    def _queue_backups(self, folder: Path) -> None:
        """The files from the last 30 days not sent yet, one request per file (or per chunk)."""
        try:
            files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".log")
        except OSError:
            return
        waiting = {name for _, names in self._queue for name in names}
        oldest = self._clock() - BACKFILL_DAYS * 86400
        dirty = False
        for p in files:
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_mtime < oldest:
                continue
            sig = [st.st_size, int(st.st_mtime)]
            if self._read.get(p.name) == sig or p.name in waiting:
                continue
            try:
                started, items = scan_file(p, self._words)
            except OSError:
                continue
            if not items:
                self._read[p.name] = sig
                dirty = True
                continue
            for i in range(0, len(items), CHUNK_ITEMS):
                last = i + CHUNK_ITEMS >= len(items)
                # Only the last chunk marks the file as sent.
                self._queue.append(([{"started": started, "items": items[i:i + CHUNK_ITEMS], "_sig": sig if last else None}],
                                    [p.name] if last else []))
        if dirty:
            self._save()

    # ------------------------------------------------------------------ Game.log

    def _reset_follow(self) -> None:
        self._log_path, self._head, self._pos, self._buf = None, None, 0, b""
        self._started, self._caught_up = None, False
        self._picker = Picker(self._words)
        self._old, self._new, self._new_since = [], [], 0.0

    def _follow(self, path: Path, now: float) -> None:
        if self._log_path != path:
            self._reset_follow()
            self._log_path = path
        try:
            size = path.stat().st_size
            with open(path, "rb") as f:
                head = f.read(HEAD_BYTES)
                if self._head is not None and (size < self._pos or not head.startswith(self._head)):
                    # A new game start: the old file is in logbackups now.
                    self._pos, self._buf, self._started, self._head = 0, b"", None, None
                    self._picker = Picker(self._words)
                    self._backups_due = True
                if self._head is None or len(head) > len(self._head):
                    self._head = head
                if size <= self._pos:
                    self._caught_up = True
                    return
                f.seek(self._pos)
                data = f.read(8 * 1024 * 1024)
        except OSError:
            return
        self._pos += len(data)
        self._buf += data
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            if self._started is None and raw[:1] == b"<":
                self._started = first_timestamp(raw[:48].decode("ascii", errors="replace"))
            if self._picker._open is None and not any(m in raw for m in MARKS):
                continue
            for item in self._picker.feed(raw.decode("utf-8", errors="replace")):
                if self._caught_up:
                    if not self._new:
                        self._new_since = now
                    self._new.append(item)
                else:
                    self._old.append(item)
        if self._pos >= size:
            self._caught_up = True

    # ------------------------------------------------------------------ sending

    def _flush(self, now: float) -> None:
        if now < self._next_request:
            return
        if self._new and now - self._new_since >= LIVE_WAIT:
            items = self._new[:CHUNK_ITEMS]
            if self._post(True, [{"started": self._started, "items": items}], now):
                del self._new[:len(items)]
            return
        if self._old and self._caught_up:
            items = self._old[:CHUNK_ITEMS]
            if self._post(False, [{"started": self._started, "items": items}], now):
                del self._old[:len(items)]
            return
        if self._queue:
            sessions, names = self._queue[0]
            body = [{"started": s["started"], "items": s["items"]} for s in sessions]
            if self._post(False, body, now):
                self._queue.pop(0)
                for s, name in zip(sessions, names):
                    if s.get("_sig"):
                        self._read[name] = s["_sig"]
                self._save()

    def _post(self, live: bool, sessions: list[dict], now: float) -> bool:
        try:
            answer = self._send(live, sessions)
        except Exception as e:  # noqa: BLE001
            self._next_request = now + RETRY_AFTER
            self.state = "error"
            self.error = str(getattr(e, "message", None) or e)[:200]
            if self._on_error:
                try:
                    self._on_error(e)
                except Exception:  # noqa: BLE001
                    pass
            return False
        self._next_request = now + REQUEST_GAP
        self.error = None
        self.sent += sum(len(s["items"]) for s in sessions)
        self.last_at = time.time()
        added = answer.get("added") if isinstance(answer, dict) else None
        if isinstance(added, int) and added > 0:
            log.info("gamelog: %d lines kept by 7Net (%s)", added, "live" if live else "log read")
        return True
