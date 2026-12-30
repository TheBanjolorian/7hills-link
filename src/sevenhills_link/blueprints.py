"""Blueprints from the game's log to 7Net.

The game writes a line to Game.log each time the player receives a blueprint:

    <2026-11-28T21:40:03.511Z> [Notice] <SHUDEvent_OnNotification> Added notification
    "Received Blueprint: [BP] Arclight Pistol: " [3] to queue. ...

With the Blueprints switch on (main view), this module reads those lines from LIVE's
Game.log and from the older sessions in LIVE\\logbackups and posts them to 7Net, which adds
them to the member's list on 7hills.space/blueprints. Only LIVE is read, whichever channel
the telemetry is read from. Nothing here uses the game telemetry.

What is sent, and when:
  - switched on:          Game.log and every file in logbackups, once           (a log read)
  - 7Hills Link starts:   Game.log from the top, and logbackups files not read
                          before (sessions played while Link was closed)        (a log read)
  - while it is running:  each new line in Game.log, about 5 s after it appears,
                          together with what else arrived in that time          (live)
  - Settings → Blueprints → Read all old logs: every logbackups file again     (a log read)
7Net sends a Discord DM only for "live"; a log read gives one bell notification.

The line is sent as it stands, from "Received Blueprint:" on (put into English first when the
game runs in another language: wording.py). 7Net extracts the name, so
a change in how the game words it needs no new client. Which logbackups files have been
read is kept in %LOCALAPPDATA%\\7HillsLink\\blueprints.json.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

from .log import log
from .wording import Words

MARK = b"Received Blueprint:"
NOTICE = b"Added notification"      # a game in another language says it in other words (wording.py)
_TS = re.compile(r"^<(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z)>")

LIVE_WAIT = 5.0          # s a new blueprint waits for more before it is sent
MAX_RAW = 300            # characters of the line that are sent (7Net refuses longer)
CHUNK_SESSIONS = 100     # per request (7Net takes 300)
CHUNK_ITEMS = 1500       # per request (7Net takes 3000)
REQUEST_GAP = 2.5        # s between requests (7Net takes 30 a minute)
RETRY_AFTER = 30.0       # s to wait after a failed request
HEAD_BYTES = 256         # start of Game.log, compared to notice that the game made a new one


def parse_line(line: str) -> dict | None:
    """{"raw", "at"} for a Received Blueprint line, else None."""
    i = line.find("Received Blueprint:")
    if i < 0:
        return None
    m = _TS.match(line)
    return {"raw": line[i:i + MAX_RAW].rstrip(), "at": m.group(1) if m else None}


def first_timestamp(line: str) -> str | None:
    m = _TS.match(line)
    return m.group(1) if m else None


def _may_hold(raw: bytes, words: Words | None) -> bool:
    return MARK in raw or bool(words and words.active and NOTICE in raw)


def _text(raw: bytes, words: Words | None) -> str:
    line = raw.decode("utf-8", errors="replace")
    return words.english(line) if words else line


def scan_file(path: Path, words: Words | None = None) -> tuple[str | None, list[dict]]:
    """A whole log file: (the first timestamp in it, its Received Blueprint lines)."""
    started: str | None = None
    items: list[dict] = []
    with open(path, "rb") as f:
        for raw in f:
            if started is None and raw[:1] == b"<":
                started = first_timestamp(raw[:48].decode("ascii", errors="replace"))
            if _may_hold(raw, words):
                item = parse_line(_text(raw, words))
                if item:
                    items.append(item)
    return started, items


class Watcher:
    """Reads the logs and hands what it finds to `send(live, sessions)`.

    `folder()` gives LIVE's folder (or None), `ready()` says whether this PC is linked.
    `send` raises on failure; what could not be sent is kept and tried again.
    `tick()` does one round and is what the thread runs once a second; the tests call it.

    The window's thread only leaves orders (set_enabled, read_all) and reads plain values
    (status); it never waits for a round, which can sit in a slow upload.
    """

    def __init__(self, send: Callable[[bool, list[dict]], dict], folder: Callable[[], Path | None],
                 ready: Callable[[], bool], state_path: Path, on_error: Callable[[Exception], None] | None = None,
                 poll: float = 1.0) -> None:
        self._send = send
        self._folder = folder
        self._ready = ready
        self._on_error = on_error
        self.state_path = Path(state_path)
        self.poll = poll
        self.enabled = False
        self._orders: list[str] = []  # "on", "fresh", "off", "all": left by other threads, taken by tick()
        self._want_all = False        # read every logbackups file again
        self._backups_due = False     # look for logbackups files not read yet
        self._words = Words()
        self._worded = False          # the logs have been read with the game's own wording
        self._read: dict[str, list] = self._load()
        # Game.log being followed
        self._log_path: Path | None = None
        self._head: bytes | None = None
        self._pos = 0
        self._buf = b""
        self._started: str | None = None
        self._caught_up = False       # the content that was there when we began has been read
        self._old: list[dict] = []    # found while catching up: sent as a log read
        self._new: list[dict] = []    # found while following: sent live
        self._new_since = 0.0
        self._queue: list[tuple[list[dict], list[str]]] = []   # log-read requests waiting: (sessions, files they cover)
        self._next_request = 0.0
        # for the window
        self.state = "off"
        self.error: str | None = None
        self.last_added: int | None = None
        self.last_at: float | None = None
        self.files_left = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ switch

    def set_enabled(self, on: bool, fresh: bool = False) -> None:
        """fresh: the player just flipped the switch on, so everything is read once."""
        if bool(on) != self.enabled:
            self._orders.append(("fresh" if fresh else "on") if on else "off")
        self.enabled = bool(on)

    def read_all(self) -> None:
        """Settings → Blueprints → Read all old logs."""
        if self.enabled:
            self._orders.append("all")

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="blueprints", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        on = self.enabled
        return {"state": self.state if on else "off", "error": self.error if on else None,
                "last_added": self.last_added,
                "last_ago": round(time.time() - self.last_at) if self.last_at else None,
                "files_left": self.files_left if on else 0}

    # ------------------------------------------------------------------ state file

    def _load(self) -> dict[str, list]:
        try:
            kept = json.loads(self.state_path.read_text(encoding="utf-8"))
            read = kept.get("read") or {}
            self._worded = kept.get("worded") is True
            return {str(k): list(v) for k, v in read.items() if isinstance(v, list)} if isinstance(read, dict) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    def _save(self) -> None:
        try:
            self.state_path.write_text(json.dumps({"read": self._read, "worded": self._worded}), encoding="utf-8")
        except OSError:
            pass

    # ------------------------------------------------------------------ the round

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001  a bad file or line must never end this thread
                log.warning("blueprints: round failed", exc_info=True)
            self._stop.wait(self.poll)

    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        while self._orders:
            order = self._orders.pop(0)
            if order in ("on", "fresh"):
                self._reset_follow()
                self._backups_due = True
                self._want_all = self._want_all or order == "fresh"
            elif order == "off":
                self._reset_follow()
                self._queue.clear()
                self._want_all = self._backups_due = False
                self.error, self.files_left, self._next_request = None, 0, 0.0
            elif order == "all":
                self._want_all = True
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
            if self._words.active and not self._worded:
                # Logs from before 0.61 were read for the English words only: once more, all of them.
                self._worded = self._want_all = True
        if self._want_all:
            self._want_all = False
            self._read = {}
            self._queue.clear()
            self._backups_due = True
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
        """Scans the files not read yet and lines up what they hold, in requests of a safe size."""
        try:
            files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".log")
        except OSError:
            return
        waiting = {name for _, names in self._queue for name in names}
        sessions: list[dict] = []
        names: list[str] = []
        count = 0
        dirty = False
        for p in files:
            try:
                st = p.stat()
            except OSError:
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
            if sessions and (len(sessions) >= CHUNK_SESSIONS or count + len(items) > CHUNK_ITEMS):
                self._queue.append((sessions, names))
                sessions, names, count = [], [], 0
            sessions.append({"started": started, "items": items[:CHUNK_ITEMS], "_sig": sig})
            names.append(p.name)
            count += len(items)
        if sessions:
            self._queue.append((sessions, names))
        if dirty:
            self._save()

    # ------------------------------------------------------------------ Game.log

    def _reset_follow(self) -> None:
        self._log_path, self._head, self._pos, self._buf = None, None, 0, b""
        self._started, self._caught_up = None, False
        self._old, self._new, self._new_since = [], [], 0.0

    def _follow(self, path: Path, now: float) -> None:
        if self._log_path != path:
            self._reset_follow()
            self._log_path = path
        try:
            size = path.stat().st_size
            with open(path, "rb") as f:
                head = f.read(HEAD_BYTES)
                # A new game start writes a new Game.log (the old one moves to logbackups).
                # Its first bytes carry the start time, so they differ from the old file's.
                if self._head is not None and (size < self._pos or not head.startswith(self._head)):
                    # _caught_up stays as it was: what the new file holds arrived while we were running.
                    self._pos, self._buf, self._started, self._head = 0, b"", None, None
                    self._backups_due = True     # the session that just ended is in logbackups now
                if self._head is None or len(head) > len(self._head):
                    self._head = head
                if size <= self._pos:
                    self._caught_up = True
                    return
                f.seek(self._pos)
                data = f.read(8 * 1024 * 1024)
        except OSError:
            return   # no Game.log yet, or the game holds it for a moment
        self._pos += len(data)
        self._buf += data
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            if self._started is None and raw[:1] == b"<":
                self._started = first_timestamp(raw[:48].decode("ascii", errors="replace"))
            if not _may_hold(raw, self._words):
                continue
            item = parse_line(_text(raw, self._words))
            if not item:
                continue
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
        # Live first: it is what the player is waiting for.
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
        added = answer.get("added") if isinstance(answer, dict) else None
        if isinstance(added, int) and added > 0:
            self.last_added, self.last_at = added, time.time()
            log.info("blueprints: %d added (%s)", added, "live" if live else "log read")
        return True
