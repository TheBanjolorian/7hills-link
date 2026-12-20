"""Auto drop-out (dropout.py): one press, for one armed jump, inside the stretch, with read-back."""

from sevenhills_link.dropout import ACTION, ARM_TTL_S, CONFIRM_S, DropOut, quantum, same_destination


class Stream:
    def __init__(self, ok=True, can=True):
        self.pressed = []
        self._ok, self._can = ok, can

    def can_trigger(self):
        return self._can

    def trigger(self, action):
        self.pressed.append(action)
        return {"ok": self._ok, "status": "OK" if self._ok else "REFUSED"}


class Prefs(dict):
    def get(self, k, d=None):
        return dict.get(self, k, d)


def frame(state="TRAVELING", dist=None, dest="Hurston"):
    q = {"state": "QUANTUM_TRAVEL_STATE_" + state}
    if dist is not None:
        q["remaining_distance_m"] = dist
    if dest:
        q["destination"] = {"id": "x", "display_name": dest}
    return {"vehicle": {"state": {"quantum_travel": q}}}


def make(tmp_path, on=True, **kw):
    s = Stream(**kw)
    d = DropOut(Prefs(assist_dropout=on), lambda: s, folder=tmp_path)
    return d, s


LIMIT = 333_981_000


def test_quantum_and_destination():
    assert quantum(frame(dist=5.0)) == {"travelling": True, "destination": "Hurston", "distance_m": 5.0}
    assert quantum(frame("IDLE"))["travelling"] is False
    assert quantum({"vehicle": {"state": {}}}) is None
    assert quantum(None) is None
    assert same_destination("Stanton I Hurston", "Hurston") is True
    assert same_destination("ArcCorp", "Hurston") is False
    assert same_destination(None, "Hurston") is None


def test_presses_once_inside_the_stretch_and_reads_back(tmp_path):
    d, s = make(tmp_path)
    assert d.arm("Hurston", LIMIT, "microTech", now=0)["ok"]
    assert d.feed(frame("IDLE"), 1) is None
    assert d.feed(frame(dist=900e6), 2) is None
    assert d.feed(frame(dist=LIMIT * 0.99), 3) is None          # inside the limit, not yet inside the margin
    assert d.feed(frame(dist=LIMIT * 0.96), 4) == ACTION
    assert s.pressed == [ACTION]
    assert d.feed(frame(dist=LIMIT * 0.95), 4.5) is None        # waiting for the read-back: no second press
    assert d.feed(frame("IDLE"), 5) is None
    assert s.pressed == [ACTION]
    assert d.armed is None
    assert d.last["result"] == "out" and d.last["after_s"] == 1.0
    assert d.log[-1]["at_m"] == round(LIMIT * 0.96)
    # Used up: the next jump is not touched.
    assert d.feed(frame(dist=1e6), 9) is None
    assert s.pressed == [ACTION]


def test_still_travelling_is_said_once_and_never_pressed_again(tmp_path):
    d, s = make(tmp_path)
    d.arm("Hurston", LIMIT, now=0)
    assert d.feed(frame(dist=1e6), 1) == ACTION
    assert d.feed(frame(dist=9e5), 1 + CONFIRM_S + 0.1) is None
    assert d.last["result"] == "still_travelling"
    assert d.armed is None and s.pressed == [ACTION]


def test_never_for_another_or_a_missing_destination(tmp_path):
    d, s = make(tmp_path)
    d.arm("Hurston", LIMIT, now=0)
    assert d.feed(frame(dist=1e6, dest="ArcCorp"), 1) is None
    assert d.note == "other_destination"
    assert d.feed(frame(dist=1e6, dest=None), 2) is None
    assert d.note == "no_destination"
    assert s.pressed == []
    # Leaving quantum by hand ends the arming.
    assert d.feed(frame("IDLE"), 3) is None
    assert d.armed is None and d.last["result"] == "left_quantum"


def test_needs_the_switch_the_rank_and_the_actions_line(tmp_path):
    d, s = make(tmp_path, on=False)
    assert d.arm("Hurston", LIMIT)["ok"] is False
    d, s = make(tmp_path, can=False)
    assert d.arm("Hurston", LIMIT)["ok"] is False
    d = DropOut(Prefs(assist_dropout=True), lambda: Stream(), may=lambda: False, folder=tmp_path)
    assert "rank" in d.arm("Hurston", LIMIT)["error"]
    d, s = make(tmp_path)
    assert d.arm("", LIMIT)["ok"] is False
    assert d.arm("Hurston", 5)["ok"] is False
    assert d.arm("Hurston", float("inf"))["ok"] is False


def test_switched_off_after_arming_presses_nothing(tmp_path):
    d, s = make(tmp_path)
    d.arm("Hurston", LIMIT, now=0)
    d.prefs["assist_dropout"] = False
    assert d.feed(frame(dist=1e6), 1) is None
    assert s.pressed == []


def test_expires_cancels_and_a_refused_press(tmp_path):
    d, s = make(tmp_path)
    d.arm("Hurston", LIMIT, now=0)
    assert d.feed(frame("IDLE"), ARM_TTL_S + 1) is None
    assert d.armed is None and d.last["result"] == "expired"
    d.arm("Hurston", LIMIT, now=0)
    d.cancel()
    assert d.armed is None and d.last["result"] == "cancelled"
    d, s = make(tmp_path, ok=False)
    d.arm("Hurston", LIMIT, now=0)
    assert d.feed(frame(dist=1e6), 1) is None
    assert d.armed is None and d.last["result"] == "refused"
    assert d.status()["armed"] is None
