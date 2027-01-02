"""Comms on 7hills.space: Mute comms and the comms level from /live, /mobile and /edge (0.30.0), and the talk
buttons of Live › Chat (0.55.0).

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

Live › Chat (0.55.0) is Cockpit's Chat in a browser. While its talk panel is open 7Net answers a report with
"panel", and the reports then hold what Cockpit reads here itself (voicenet.page_payload), and the players
it may list when they changed. Two more presses are done for it:

  talk      a talk button held there, said again every second (voicenet.page_ptt). It opens the microphone of
            this PC, in a channel the member may talk in and nowhere else, and closes it 2.5 seconds after
            the last word, or at once when the button is let go. The start blip plays as for any talk button.
            Not done when Talk from Live is off in Settings › Voice.
  net_mute  one channel muted for the member alone, or heard again.

Talk (0.64.0, 7hills.space/talk): the report also says whether the talk key is held for the VC channel ("vc",
voicenet.VC), for a browser that has the voice there, and the page's arrows step the active channel as Next and
Previous do ("step").

Nothing else from the site is obeyed here, and no file, key or other setting leaves or changes this way.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from . import api

log = logging.getLogger(__name__)

MAX_PEOPLE = 200           # the same as on 7Net
REPORT_EVERY_S = 30.0      # unchanged state is told again this often, so 7Net knows Link is there
MIN_GAP_S = 0.5            # at most two reports a second
PANEL_GAP_S = 0.2          # five while a talk panel is open: the button there turns gold when Link says it sends
VC_EVERY_S = 0.9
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
        self._press = ""                   # the talk button held on the page now
        self.watching = False              # 7Net: a page that shows who talks is open
        self.panel = False                 # 7Net: so is the talk panel of Live › Chat
        self._force = False                # report now, although nothing changed: a page was opened
        self._people = ""                  # the players 7Net has, as they were sent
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

    def _body(self) -> dict:
        body = self._voice.comms_payload()
        if self.panel and body.get("talk"):
            page = self._voice.page_payload()
            body["panel"] = {k: page.get(k) for k in ("nets", "event_all", "sends", "can_send", "mic_error", "refused", "talkers", "cycle")}
        return body

    def _players(self) -> list[dict] | None:
        """The players for the panel, when 7Net does not have them as they are now. Asking also keeps the
        squads' rooms joined for All squads, as Cockpit's own panel does."""
        if not self.panel or not self._voice.p.get("page_talk"):
            return None
        people = self._voice.page_people()
        if people is None:
            return None
        # Those who are away are not in the panel: friends and whoever has voice on first, if there are too many.
        there = [p for p in people if p.get("online") or p.get("lamp") not in (None, "offline")]
        there = sorted(there, key=lambda p: (not p["friend"], not p["online"]))[:MAX_PEOPLE]
        return there if json.dumps(there, sort_keys=True) != self._people else None

    def _report_loop(self) -> None:
        last_json, last_at, was_on, vc_was = "", 0.0, False, False
        while not self._stop.is_set():
            gap = PANEL_GAP_S if self.panel else MIN_GAP_S
            self._nudge.wait(gap)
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
                body = self._body() if on else {"on": False}
                people = self._players() if on else None
            except Exception:  # noqa: BLE001 - a report must never take voice down
                log.exception("comms report")
                continue
            # The talk key held for the VC channel (0.64.0): told at once, and again every second while it is held,
            # since the page lets go by itself when the word stops.
            vc_now = bool((body.get("vc") or {}).get("down"))
            vc_turn = vc_now != vc_was
            text = json.dumps(body if self.watching else _quiet(body), sort_keys=True)
            now = time.time()
            if text == last_json and people is None and not self._force and now - last_at < (VC_EVERY_S if vc_now else REPORT_EVERY_S):
                continue
            if now - last_at < gap and not vc_turn:
                continue
            try:
                self._force = False
                answer = api.post_voice_comms(token, body if people is None else {**body, "people": people})
                self.watching, self.panel = bool(answer.get("watching")), bool(answer.get("panel"))
                if people is not None:
                    self._people = json.dumps(people, sort_keys=True)
                if answer.get("people") or not self.panel:
                    self._people = ""            # 7Net was restarted, or the panel closed: told anew next time
                last_json, last_at, was_on, vc_was, self.error = text, now, on, vc_now, None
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
            if cmd.get("from") == "live":        # the talk panel was opened: it waits for what this PC has
                self.watching = self.panel = self._force = True
                self.nudge()
            return True
        if what == "talk":
            return self._talk(cmd, src)
        if what == "toggle":
            v.toggle_mute(src)
        elif what in ("mute", "unmute"):
            v.set_mute(what == "mute", src)
        elif what in ("down", "up"):
            v.step_voices(-1 if what == "down" else 1, src)
        elif what == "step" and cmd.get("by") in (1, -1):
            if not v.step_active(int(cmd["by"])):
                return False
        elif what == "net_mute" and isinstance(cmd.get("on"), bool):
            if v.set_silenced(str(cmd.get("net") or ""), cmd["on"], src) is None:
                return False
        elif what == "set" and isinstance(cmd.get("level"), (int, float)):
            v.set_voices(max(0.0, min(1.5, float(cmd["level"]))), src)
        else:
            return False
        log.info("comms from %s: %s", src, what)
        self.nudge()
        return True

    def _talk(self, cmd: dict, src: str) -> bool:
        """A talk button on Live › Chat: held (again) or let go. Letting go is always done."""
        net, down = str(cmd.get("net") or ""), cmd.get("down")
        if not net or not isinstance(down, bool) or (down and not self._voice.p.get("page_talk")):
            return False
        press = str(cmd.get("press") or "")
        if press != self._press or not down:
            log.info("comms from %s: %s %s", src, "talk on" if down else "let go of", net.split(":")[0])
            self._press = press if down else ""
        self._voice.page_ptt(net, down)
        self.nudge()
        return True
