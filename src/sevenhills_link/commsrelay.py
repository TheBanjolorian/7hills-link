"""Comms on 7hills.space (0.30.0): Mute comms and the comms level from /live, /mobile and /edge.

Two small loops, both only while this PC is linked and voice runs:

  report   tells 7Net how comms stand on this PC (voicenet.comms_payload): muted or not, the
           level, the comms keys, the active channel, the nets with who talks now, the devices
           and the last few changes. Sent when something changed (at most twice a second) and
           every 30 seconds otherwise; once more with "on": false when voice stops. Who talks
           counts as a change only while the member has the Comms card open (7Net answers
           "watching"). 7Net keeps it in memory only and shows it to the member alone.
  commands asks 7Net what the member pressed on those pages (POST /api/voice/comms/me there).
           7Net holds the request up to 25 seconds and answers the moment a press comes, so a
           press on the phone reaches this PC at once. Only these are done: mute, unmute,
           toggle, Comms - and +, and a level from 0 to 150. A press older than 15 seconds is
           dropped by 7Net, so nothing waits for a PC that was off.
           From 0.51.0 7Net also says here that the member's party changed ("nets"): someone
           joined, left or ended it. Link then asks for its nets at once (voicenet.nets_changed)
           and changes nothing else; an older Link leaves the word alone and sees it within
           20 seconds, as before.

Nothing else from the site is obeyed here, and no file, key or setting other than those two
leaves or changes this way.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from . import api

log = logging.getLogger(__name__)

REPORT_EVERY_S = 30.0      # unchanged state is told again this often, so 7Net knows Link is there
MIN_GAP_S = 0.5            # at most two reports a second
WAIT_S = 25                # how long 7Net may hold the commands request
RETRY_S = 5.0
SOURCE = {"live": "7hills.space/live", "mobile": "phone", "edge": "7hills.space/edge"}


def _quiet(body: dict) -> dict:
    """The report without who talks and who sends: what counts as a change while nobody watches."""
    if not body.get("nets"):
        return body
    return {**body, "sending": False, "nets": [{**n, "talking": [], "me": False} for n in body["nets"]]}


class CommsRelay:
    def __init__(self, token, voice) -> None:
        self._token = token
        self._voice = voice
        self._stop = threading.Event()
        self._nudge = threading.Event()
        self._seen: list[str] = []
        self.watching = False              # 7Net: the member's Comms card is open
        self.error: str | None = None

    def start(self) -> None:
        threading.Thread(target=self._report_loop, name="comms-report", daemon=True).start()
        threading.Thread(target=self._command_loop, name="comms-commands", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._nudge.set()

    def nudge(self) -> None:
        """Something changed (a mute, the level): report it now rather than at the next look."""
        self._nudge.set()

    def _running(self) -> bool:
        v = self._voice
        return bool(v.p.get("on")) and v.engine_alive()

    # ------------------------------------------------------------ report

    def _report_loop(self) -> None:
        last_json, last_at, was_on = "", 0.0, False
        while not self._stop.is_set():
            self._nudge.wait(MIN_GAP_S)
            self._nudge.clear()
            if self._stop.is_set():
                break
            token = self._token()
            if not token:
                continue
            on = self._running()
            if not on and not was_on:
                continue                    # voice off: told once, then quiet
            try:
                body = self._voice.comms_payload() if on else {"on": False}
            except Exception:  # noqa: BLE001 - a report must never take voice down
                log.exception("comms report")
                continue
            text = json.dumps(body if self.watching else _quiet(body), sort_keys=True)
            now = time.time()
            if text == last_json and now - last_at < REPORT_EVERY_S:
                continue
            if now - last_at < MIN_GAP_S:
                continue
            try:
                answer = api.post_voice_comms(token, body)
                self.watching = bool(answer.get("watching"))
                last_json, last_at, was_on, self.error = text, now, on, None
            except api.ApiError as e:
                self.error = e.message
                last_at = now                # try again after the gap, not at once
                if e.status in (404, 401, 403):
                    self._stop.wait(RETRY_S * 6)    # an older 7Net, or not allowed: look again later

    # ------------------------------------------------------------ commands

    def _command_loop(self) -> None:
        while not self._stop.is_set():
            token = self._token()
            if not token or not self._running():
                self._stop.wait(2.0)
                continue
            try:
                got = api.wait_voice_comms(token, WAIT_S)
            except api.ApiError as e:
                self.error = e.message
                self._stop.wait(RETRY_S * (6 if e.status in (404, 401, 403) else 1))
                continue
            for cmd in got.get("commands") or []:
                if isinstance(cmd, dict):
                    self.apply(cmd)

    def apply(self, cmd: dict) -> bool:
        """Do one press from the site. Returns whether it was done."""
        cid = str(cmd.get("id") or "")
        if cid:
            if cid in self._seen:
                return False
            self._seen = (self._seen + [cid])[-50:]
        v = self._voice
        src = SOURCE.get(str(cmd.get("from") or ""), "7hills.space")
        what = str(cmd.get("action") or "")
        if what == "nets":
            v.nets_changed()                     # not a press: nothing to log or to report back
            return True
        if what == "toggle":
            v.toggle_mute(src)
        elif what in ("mute", "unmute"):
            v.set_mute(what == "mute", src)
        elif what in ("down", "up"):
            v.step_voices(-1 if what == "down" else 1, src)
        elif what == "set" and isinstance(cmd.get("level"), (int, float)):
            v.set_voices(max(0.0, min(1.5, float(cmd["level"]))), src)
        else:
            return False
        log.info("comms from %s: %s", src, what)
        self.nudge()
        return True
