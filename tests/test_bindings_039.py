"""0.39.0: game actions on the member's own buttons (bindings.py) and the new warnings' wiring."""

from sevenhills_link import bindings


class Game:
    def __init__(self, answers=None, can=True):
        self.sent, self.answers, self.can = [], list(answers or []), can

    def can_trigger(self):
        return self.can

    def trigger(self, action, hold_ms=0):
        self.sent.append(action)
        status = self.answers.pop(0) if self.answers else "OK"
        return {"ok": status == "OK", "status": status, "error": None if status == "OK" else "no"}


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.slept = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def make(tmp_path, game=None, allowed=True):
    game = game or Game()
    clock = Clock()
    b = bindings.Bindings(lambda: game, lambda: allowed, folder=tmp_path, sleep=clock.sleep, clock=clock)
    return b, game, clock


def test_one_press_sends_one_action(tmp_path):
    b, game, clock = make(tmp_path)
    bid, err = b.save(None, "Gear up", ["v_retract_landing_system"])
    assert err is None and bid
    rows = b.run(bid)
    assert game.sent == ["v_retract_landing_system"] and rows[0]["status"] == "OK"
    assert b.run(bid) == [] and len(game.sent) == 1               # a bounce 0 s later is dropped
    clock.t += 1
    b.run(bid)
    assert len(game.sent) == 2
    again = bindings.Bindings(lambda: game, lambda: True, folder=tmp_path)      # kept on this PC
    assert again.items[bid]["name"] == "Gear up"


def test_a_sequence_waits_between_steps_and_stops_at_a_refusal(tmp_path):
    b, game, clock = make(tmp_path, Game(["OK", "RATE_LIMITED"]))
    bid, _ = b.save(None, "Cold start", ["v_power_set_on", "v_flightready", "v_lights_on"], pause_s=0.1)
    assert b.items[bid]["pause_s"] == bindings.MIN_PAUSE_S        # never faster than the floor
    rows = b.run(bid)
    assert game.sent == ["v_power_set_on", "v_flightready"]       # the third is not sent after a refusal
    assert clock.slept == [bindings.MIN_PAUSE_S] and [r["status"] for r in rows] == ["OK", "RATE_LIMITED"]


def test_dangerous_actions_need_a_hold_and_never_a_sequence(tmp_path):
    b, game, _ = make(tmp_path)
    assert b.save(None, "Bad", ["v_power_set_off", "v_eject"])[1].startswith("Emergency exit")
    bid, err = b.save(None, "Eject", ["v_eject"])
    assert err is None and b.status()["items"][0]["hold"] is True
    b.on_key(bid, True)
    b.on_key(bid, False)                                          # let go before a second: nothing
    assert game.sent == [] and bid not in b._timers
    b.on_key(bid, True)
    b._held(bid)                                                  # still down after HOLD_S
    assert game.sent == ["v_eject"]


def test_off_or_no_rank_sends_nothing(tmp_path):
    b, game, _ = make(tmp_path, allowed=False)
    bid, _ = b.save(None, "Lights", ["v_lights_on"])
    assert b.run(bid)[0]["status"] == "OFF" and game.sent == []
    b2, game2, _ = make(tmp_path, Game(can=False))
    assert b2.run(bid)[0]["status"] == "UNSUPPORTED" and game2.sent == []


def test_what_is_saved_is_checked():
    assert bindings.clean("", ["v_lights"])[1] and bindings.clean("x", [])[1]
    assert bindings.clean("x", ["rm -rf"])[1]
    assert bindings.clean("x", ["v_lights"], known={"v_lights_on"})[1] == "The game does not list v_lights."
    assert bindings.clean("x", ["a_b"] * 9)[1].startswith("At most")
    item, err = bindings.clean("  Lights   on ", [{"action": "v_lights_on"}], pause_s="2")
    assert err is None and item == {"name": "Lights on", "steps": ["v_lights_on"], "pause_s": 2.0}


def test_remove(tmp_path):
    b, _, _ = make(tmp_path)
    bid, _ = b.save(None, "Lights", ["v_lights_on"])
    b.remove(bid)
    assert b.items == {} and b.run(bid) == []


def test_the_games_action_list_is_kept_for_the_picker(tmp_path):
    """0.39.4: the list the game last gave is shown while the game is not running; it is only
    shown, a name is still checked against the running game's own list."""
    from sevenhills_link import bindings as bd

    class Game:
        connected = True
        def can_trigger(self): return True
        def list_actions(self): return [{"name": "v_lights_on", "category": "lights_controller", "holdable": False}]

    class Off:
        connected = False
        def can_trigger(self): return True
        def list_actions(self): raise AssertionError("the game is not asked while it is not connected")

    game = Game()
    b = bd.Bindings(lambda: game, lambda feature: True, tmp_path)
    assert [a["name"] for a in b.actions()] == ["v_lights_on"]
    later = bd.Bindings(lambda: Off(), lambda feature: True, tmp_path)        # a new start, the game not running
    assert later.actions() == [{"name": "v_lights_on", "category": "lights_controller", "holdable": False}]
    assert later._actions == []                                               # not taken as the game's word
    bid, err = later.save(None, "Anything", ["v_new_in_this_build"])
    assert bid and err is None                                                # typed names are not refused by an old list
    (tmp_path / "game_actions.json").write_text("{not json", encoding="utf-8")
    assert bd.Bindings(lambda: Off(), lambda feature: True, tmp_path).actions() == []
