"""Read the game's TelemetryStream and keep the latest frame for the uploader."""

from __future__ import annotations

import threading
import time

import grpc
from google.protobuf import descriptor_pool, json_format, message_factory

from . import passphrase as pp
from .protoset import SERVICE

METHOD = f"/{SERVICE}/TelemetryStream"
ACTION_METHOD = f"/{SERVICE}/TriggerGameAction"
LIST_METHOD = f"/{SERVICE}/ListTriggerableActions"


# The answers seen so far (docs/TELEMETRY.md); the longest first, so MAP_INACTIVE is not read as INACTIVE.
ACTION_STATUSES = ("MAP_INACTIVE", "FILTERED", "FAILED", "OK")


def action_result(reply: dict) -> dict:
    """The game's TriggerGameAction reply as {"ok", "status", "error"}. The status is an enum
    (…_STATUS_OK, …_FILTERED, …); only OK means the game took it."""
    raw = ""
    for k, v in (reply or {}).items():
        if "status" in k or "result" in k:
            raw = str(v)
            break
    status = next((k for k in ACTION_STATUSES if raw == k or raw.endswith("_" + k)), raw) or "UNKNOWN"
    return {"ok": status == "OK", "status": status, "error": None}

# The game says no to the passphrase (or to none). Wait for a new one instead of knocking every
# 3 seconds; try again now and then in case the game was restarted with the check off.
AUTH_CODES = ("UNAUTHENTICATED", "PERMISSION_DENIED")
AUTH_RETRY = 60.0
# The game answers RESOURCE_EXHAUSTED to every call for up to a second after a burst of wrong
# passphrases (its API docs, 5.0.4). So two different passphrases are never tried back to back,
# and after that answer the same one is tried again a little later (0.39.2).
NEXT_PASSPHRASE_S = 1.5
BURST_WAIT_S = 2.0


def _tracked(frame: dict | None) -> dict | None:
    st = (frame.get("actor") or {}).get("state") if isinstance(frame, dict) and isinstance(frame.get("actor"), dict) else None
    tc = st.get("tracked_contract") if isinstance(st, dict) else None
    return tc if isinstance(tc, dict) else None


def keep_contract(frame: dict, kept: dict | None) -> dict | None:
    """The game sends a tracked contract's details once per revision (and in the first frame
    after connecting); the frames after carry only the revision number. Returns what to
    remember after this frame: the details it carries, the ones kept while the revision is the
    same, or None when no contract is tracked."""
    tc = _tracked(frame)
    if tc is None:
        return None
    if isinstance(tc.get("details"), dict) and tc["details"]:
        return {"revision": tc.get("revision"), "details": tc["details"]}
    return kept if kept and kept.get("revision") == tc.get("revision") else None


def title_of(kept: dict | None) -> str | None:
    """The tracked contract's title from what keep_contract remembers, or None."""
    d = kept.get("details") if isinstance(kept, dict) else None
    t = d.get("title") if isinstance(d, dict) else None
    return t.strip() if isinstance(t, str) and t.strip() else None


def with_contract(frame: dict | None, kept: dict | None) -> dict | None:
    """The frame with the kept contract details put back, as a copy: the frame that is uploaded
    stays as the game sent it."""
    tc = _tracked(frame)
    if tc is None or not kept or tc.get("details") or kept.get("revision") != tc.get("revision"):
        return frame
    actor = dict(frame["actor"])
    actor["state"] = {**actor["state"], "tracked_contract": {**tc, "details": kept["details"]}}
    return {**frame, "actor": actor}


def to_dict(msg) -> dict:
    try:
        return json_format.MessageToDict(msg, always_print_fields_with_no_presence=True, preserving_proto_field_name=True)
    except TypeError:  # older protobuf
        return json_format.MessageToDict(msg, including_default_value_fields=True, preserving_proto_field_name=True)


class GameStream:
    """Background thread: connect to 127.0.0.1:<port>, keep the newest frame, reconnect on loss.

    With several ports it tries them in turn until one streams, then stays on that one
    (the game may not use the port in user.cfg; 4.x LIVE always serves on 2942).
    """

    def __init__(self, fds, port: int | list[int], get_passphrase=None, on_accepted=None):
        pool = descriptor_pool.DescriptorPool()
        for f in fds.file:
            pool.Add(f)
        self._req = message_factory.GetMessageClass(pool.FindMessageTypeByName("sc.game.telemetry.v1.TelemetryStreamRequest"))
        self._resp = message_factory.GetMessageClass(pool.FindMessageTypeByName("sc.game.telemetry.v1.TelemetryStreamResponse"))
        # TriggerGameAction (5.0 and later; absent from older builds): its message types come
        # from the service as this exe describes it, so the field names are the build's own.
        self._act_req = self._act_resp = None
        try:
            m = pool.FindServiceByName(SERVICE).FindMethodByName("TriggerGameAction")
            if m is not None:
                self._act_req = message_factory.GetMessageClass(m.input_type)
                self._act_resp = message_factory.GetMessageClass(m.output_type)
        except Exception:
            pass
        self._list_req = self._list_resp = None
        try:
            m = pool.FindServiceByName(SERVICE).FindMethodByName("ListTriggerableActions")
            if m is not None:
                self._list_req = message_factory.GetMessageClass(m.input_type)
                self._list_resp = message_factory.GetMessageClass(m.output_type)
        except Exception:
            pass
        # get_passphrase() gives one passphrase or a list to try in order (passphrase.py): the one
        # Link keeps and the one in this install's user.cfg, which the game used if it started
        # after that line was written. on_accepted(p) hears which one the game took.
        self.get_passphrase = get_passphrase or (lambda: None)
        self.on_accepted = on_accepted
        self._try = 0
        self._secret: str | None = None     # the passphrase the game took for the stream
        # "needed": the game refused and no passphrase is set. "rejected": it refused the one set.
        self.auth: str | None = None
        self._wake = threading.Event()
        self.ports = [port] if isinstance(port, int) else list(port) or [0]
        self.port = self.ports[0]
        self._lock = threading.Lock()
        self._frame: dict | None = None
        self._frame_at = 0.0
        self._contract: dict | None = None     # the tracked contract's details (keep_contract)
        self._events: list[str] = []
        self._heard: list[str] = []     # the same events, for the voice callouts (voice.py)
        self.connected = False
        self.frames = 0
        self.fps = 0.0
        self.error: str | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="game-stream", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def retry_now(self) -> None:
        """A new passphrase was set: connect again at once."""
        self.auth, self._try = None, 0
        self._wake.set()

    @property
    def secret(self) -> str | None:
        """The passphrase the running game took, while the stream is up. Never logged or shown."""
        return self._secret if self.connected else None

    def pending(self, since: float) -> tuple[bool, bool]:
        """(a frame newer than `since` arrived, game events are waiting), without taking them."""
        with self._lock:
            return self._frame_at > since, bool(self._events)

    def peek(self) -> dict | None:
        """The latest frame, leaving the game events where they are."""
        with self._lock:
            return self._frame

    def peek_with_time(self) -> tuple[dict | None, float, list[str]]:
        """The latest frame and when it arrived, leaving the game events where they are."""
        with self._lock:
            return self._frame, self._frame_at, []

    def frame_age(self) -> float:
        """Seconds since the last frame came in (a large number before the first one)."""
        with self._lock:
            return time.time() - self._frame_at if self._frame_at else 1e9

    def hear(self) -> tuple[dict | None, list[str]]:
        """The latest frame and the game events since the last hear(), for the voice callouts.
        Its own list: the uploader's events (take) are left alone."""
        with self._lock:
            ev, self._heard = self._heard, []
            return with_contract(self._frame, self._contract), ev

    def take(self) -> tuple[dict | None, float, list[str]]:
        """Latest frame, when it arrived, and the game events seen since the last take."""
        with self._lock:
            ev, self._events = self._events, []
            return self._frame, self._frame_at, ev

    def can_trigger(self) -> bool:
        return self._act_req is not None

    def tracked_title(self) -> str | None:
        """The title of the contract tracked in the game right now, or None (0.39.5)."""
        with self._lock:
            return title_of(self._contract) if self.connected else None

    def tracked_giver(self) -> str | None:
        """Who gives the contract tracked in the game, as the game names them, or None (0.44.0)."""
        with self._lock:
            details = (self._contract or {}).get("details") if self.connected else None
        name = details.get("giver_name") if isinstance(details, dict) else None
        return " ".join(str(name).split())[:80] or None if name else None

    def list_actions(self, timeout: float = 3.0) -> list[dict] | None:
        """The actions this game build takes (ListTriggerableActions): [{"name", "category",
        "holdable"}], or None when the game cannot be asked."""
        if self._list_req is None or not self.connected:
            return None
        channel = grpc.insecure_channel(f"127.0.0.1:{self.port}")
        try:
            call = channel.unary_unary(LIST_METHOD, request_serializer=lambda m: m.SerializeToString(),
                                       response_deserializer=self._list_resp.FromString)
            reply = to_dict(call(self._list_req(), metadata=pp.metadata(self._secret), timeout=timeout))
        except Exception:  # the list is a convenience: the bindings still work from typed names
            return None
        finally:
            channel.close()
        out = [{"name": str(a.get("action_name") or ""), "category": str(a.get("category") or ""), "holdable": a.get("holdable") is True}
               for a in reply.get("actions") or [] if isinstance(a, dict) and a.get("action_name")]
        return sorted(out, key=lambda a: (a["category"], a["name"]))

    def trigger(self, action: str, hold_ms: int = 0, timeout: float = 2.0) -> dict:
        """Send one game action (TriggerGameAction) to this PC's game, on the port and with the
        passphrase the stream uses. Returns {"ok", "status", "error"}; "status" is the game's
        answer without its prefix (OK, FILTERED, MAP_INACTIVE, FAILED, ...)."""
        if self._act_req is None:
            return {"ok": False, "status": "UNSUPPORTED", "error": "This game build has no game actions"}
        if not self.connected:
            return {"ok": False, "status": "NOT_CONNECTED", "error": "The game is not sending telemetry"}
        req = self._act_req()
        fields = {f.name for f in req.DESCRIPTOR.fields}
        if "action_name" not in fields:
            return {"ok": False, "status": "UNSUPPORTED", "error": "Unknown action message"}
        req.action_name = action
        if hold_ms and "hold_ms" in fields:
            req.hold_ms = int(hold_ms)
        channel = grpc.insecure_channel(f"127.0.0.1:{self.port}")
        try:
            call = channel.unary_unary(ACTION_METHOD, request_serializer=lambda m: m.SerializeToString(),
                                       response_deserializer=self._act_resp.FromString)
            reply = to_dict(call(req, metadata=pp.metadata(self._secret), timeout=timeout))
        except grpc.RpcError as e:
            code = e.code().name if hasattr(e, "code") else "ERROR"
            return {"ok": False, "status": code, "error": "The game refused the action" if code in AUTH_CODES else "The game did not answer"}
        except Exception as e:  # never let a button press break anything
            return {"ok": False, "status": "ERROR", "error": str(e)[:120]}
        finally:
            channel.close()
        return action_result(reply)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()     # before reading the passphrase, so a new one set now is not missed
            got_frame = False
            refused = False
            contract = None            # the tracked contract's details, as the game last sent them
            got = self.get_passphrase()
            tries = [p for p in (got if isinstance(got, (list, tuple)) else [got]) if p] or [None]
            if self._try >= len(tries):
                self._try = 0
            secret = tries[self._try]
            channel = grpc.insecure_channel(f"127.0.0.1:{self.port}")
            try:
                call = channel.unary_stream(METHOD, request_serializer=lambda m: m.SerializeToString(), response_deserializer=self._resp.FromString)
                window_start, window_n = time.time(), 0
                for msg in call(self._req(), metadata=pp.metadata(secret)):
                    if self._stop.is_set():
                        break
                    frame = to_dict(msg)
                    contract = keep_contract(frame, contract)
                    events = [e.get("type") for e in (frame.get("events") or {}).get("events", []) if isinstance(e, dict) and e.get("type")]
                    with self._lock:
                        self._frame, self._frame_at = frame, time.time()
                        self._contract = contract
                        self._events.extend(events[:20])
                        del self._events[:-100]
                        self._heard.extend(events[:20])
                        del self._heard[:-100]
                    if not got_frame:
                        self._secret = secret
                    if not got_frame and secret and self.on_accepted:
                        try:
                            self.on_accepted(secret)
                        except Exception:
                            pass
                    self.connected, self.error, self.auth = True, None, None
                    got_frame = True
                    self.frames += 1
                    window_n += 1
                    if time.time() - window_start >= 2:
                        self.fps = window_n / (time.time() - window_start)
                        window_start, window_n = time.time(), 0
            except grpc.RpcError as e:
                self.error = e.code().name if hasattr(e, "code") else str(e)
                if self.error == "RESOURCE_EXHAUSTED":
                    self._stop.wait(BURST_WAIT_S)       # too many wrong ones just now: the same one again, later
                    continue
                if self.error in AUTH_CODES:
                    if self._try + 1 < len(tries):
                        self._try += 1      # the next passphrase, after a pause (finally closes the channel)
                        self._stop.wait(NEXT_PASSPHRASE_S)
                        continue
                    self._try = 0
                    refused = True
                    self.auth = "rejected" if secret else "needed"
            except Exception as e:  # keep the thread alive whatever happens
                self.error = str(e)[:200]
            finally:
                self.connected, self.fps = False, 0.0
                channel.close()
            if refused:
                # This is the port; it only wants the passphrase. Stay here and wait for one.
                self._wake.wait(AUTH_RETRY)
                continue
            if not got_frame and len(self.ports) > 1 and not self._stop.is_set():
                # Nothing here: try the next port right away, wait only after a full round.
                i = (self.ports.index(self.port) + 1) % len(self.ports)
                self.port = self.ports[i]
                if i != 0:
                    continue
            self._wake.wait(3)
