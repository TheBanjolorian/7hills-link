"""0.44.0: injuries, the repair/rearm/refuel reminder, suit actions, the wheel, panels over the game,
the banner, press-and-see and the callout voices."""

import time
from types import SimpleNamespace

import pytest

from sevenhills_link import edgekit, edgewin, injuries, overlay, rrr
from sevenhills_link.game import keyfind

from test_edgewin import FakeCore, api


# ---------------------------------------------------------------- injuries (lines as in the LIVE logs)

def note(ts: str, text: str) -> str:
    return (f'<{ts}.413Z> [Notice] <SHUDEvent_OnNotification> Added notification "{text}: " [151] to queue. New queue size: 1, '
            f'MissionId: [00000000-0000-0000-0000-000000000000] [Team_CoreGameplayFeatures][Missions][Comms]')


def body(ts: str) -> str:
    return (f"<{ts}.413Z> [Notice] <AttachmentReceived> Player[TheBanjolorian] Attachment[body_01_noMagicPocket_204710975110, "
            f"body_01_noMagicPocket, 204710975110] Status[persistent] Port[Body_ItemPort] Elapsed[0.000089] [Team_CoreGameplayFeatures][Inventory]")


def test_injuries_per_part_and_the_bed_they_need():
    i = injuries.Injuries()
    assert i.snapshot() == {"parts": {}, "tier": None}
    i.feed(note("2026-11-21T01:49:02", "Minor Injury Detected - Left arm - Tier 3 Treatment Required "))
    i.feed(note("2026-11-21T01:50:29", "Severe Injury Detected - Torso - Tier 1 Treatment Required "))
    s = i.snapshot()
    assert s["parts"]["left_arm"]["severity"] == "minor" and s["parts"]["torso"]["tier"] == 1 and s["tier"] == 1
    i.clear("torso")
    assert i.snapshot()["tier"] == 3
    i.clear()
    assert i.snapshot()["parts"] == {}


def test_a_new_body_heals_without_a_death_line():
    i = injuries.Injuries()
    i.feed(note("2026-11-21T01:50:29", "Severe Injury Detected - Torso - Tier 1 Treatment Required "))
    i.feed(body("2026-11-21T01:51:17"))
    assert i.snapshot()["parts"] == {}


def test_other_notices_are_no_injuries():
    i = injuries.Injuries()
    i.feed(note("2026-11-21T01:50:29", "Severe Injury Detected - Tail - Tier 1 Treatment Required "))
    i.feed(note("2026-11-21T01:50:29", "Hangar Request Completed"))
    assert i.snapshot()["parts"] == {}


# ---------------------------------------------------------------- repair, rearm, refuel

def ship(landed=True, hull=1.0, h2=1.0, qt=0.0, decoys=24):
    return {"vehicle": {"state": {"name": "AEGS_Gladius_1", "health": hull, "flight": {
        "state": {"is_landed": landed}, "instruments": {"hydrogen_fuel": h2, "quantum_fuel": qt}}}},
        "weapons": {"countermeasures": [{"type": "DECOY", "amount": decoys}]}}


def stamp(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t))


def reminder():
    said, clock = [], [1_800_000_000.0]
    r = rrr.Reminder(say=lambda k: said.append(k) or True, clock=lambda: clock[0])
    return r, said, clock


@pytest.mark.parametrize("frame,key", [
    (ship(h2=0.5), "rrr_refuel"), (ship(hull=0.6), "rrr_repair"), (ship(decoys=3), "rrr_rearm"), (ship(hull=0.6, h2=0.2), "rrr_all")])
def test_says_what_is_short_when_you_ask_for_the_hangar(frame, key):
    r, said, clock = reminder()
    r.feed(ship())                       # the most this ship has had
    r.feed_line(note(stamp(clock[0]), "Hangar Request Completed"))
    assert r.pending
    r.feed(frame)
    assert said == [key] and r.shown()["needs"]
    clock[0] += 30
    assert r.shown() is None


def test_silent_when_full_in_the_air_or_old():
    r, said, clock = reminder()
    for f in (ship(), ship(landed=False, h2=0.1), None):
        r.feed_line(note(stamp(clock[0]), "Hangar Request Completed"))
        r.feed(f)
        clock[0] += 10
        r.feed(f)
    r.feed_line(note(stamp(clock[0] - 300), "Hangar Request Completed"))     # the log read back
    r.feed(ship(h2=0.1))
    assert said == []


def test_a_quantum_tank_that_reads_zero_is_not_empty():
    assert rrr.needs(ship(qt=0.0)) == []
    assert rrr.needs(ship(qt=0.4)) == ["refuel"]
    assert rrr.needs(ship(landed=False)) is None


def test_the_queue_is_shown():
    r, _, clock = reminder()
    r.feed_line(note(stamp(clock[0]), "Joined hangar queue."))
    assert r.shown() == {"needs": [], "queue": True}


# ---------------------------------------------------------------- suit actions and the wheel

def listing(core, *actions):
    core.bindings = SimpleNamespace(actions=lambda: [{"name": n, "category": c, "holdable": False} for n, c in actions])


def test_emotes_need_no_seat_but_ship_actions():
    a, core = api(seat=False)
    assert a.edge_action("emote_wave")["ok"] is True and core.stream.sent == [("emote_wave", 0)]
    assert a.edge_action("v_lights")["ok"] is False
    b, core = api(actions=False)
    assert "Ship actions" in b.edge_action("emote_wave")["error"] and core.stream.sent == []
    assert len(edgewin.EMOTES) == 34


def test_the_wheel_sends_what_the_game_lists_except_the_dangerous(monkeypatch, tmp_path):
    monkeypatch.setattr("sevenhills_link.paths.data_dir", lambda: tmp_path)
    a, core = api()
    listing(core, ("v_mining_module_1", "spaceship_mining"), ("v_mining_jettison_volatile_cargo", "spaceship_mining"),
            ("v_self_destruct", "spaceship_general"), ("foip_viewownplayer", "player_input_optical_tracking"))
    assert [x["name"] for x in a.edge_actions()["actions"]] == ["v_mining_module_1"]
    for bad in ("v_mining_jettison_volatile_cargo", "v_self_destruct", "foip_viewownplayer", "v_not_listed"):
        assert a.edge_action(bad)["status"] == "REFUSED"
    assert core.stream.sent == []
    assert a.edge_action("v_mining_module_1")["ok"] is True
    assert a.edge_actions()["usage"] == {"v_mining_module_1": 1}


def test_injuries_over_the_bridge_only_for_the_site():
    a, core = api()
    core.injuries = injuries.Injuries()
    core.injuries.feed(note("2026-11-21T01:50:29", "Severe Injury Detected - Torso - Tier 1 Treatment Required "))
    assert a.edge_injuries()["tier"] == 1
    assert a.edge_healed("torso")["parts"] == {}
    b, _ = api("https://example.com/")
    assert b.edge_injuries() is None and b.edge_actions() is None and b.edge_find() is None and b.edge_clashes() is None
    assert b.edge_banner("x")["ok"] is False and b.edge_window("flight", {})["ok"] is False


# ---------------------------------------------------------------- panels over the game

def test_window_keys():
    assert edgewin.split_key("snare") == ("snare", None)
    assert edgewin.split_key("mfd:power") == ("mfd", "power")
    for bad in ("", "nope", "mfd:", "mfd:Po wer", "mfd:../x"):
        assert edgewin.split_key(bad) is None or bad == "mfd:"
    assert edgewin.pop_title("mfd:power") != edgewin.pop_title("mfd")


def test_looks_are_kept_but_never_the_click_through(monkeypatch, tmp_path):
    monkeypatch.setattr("sevenhills_link.paths.data_dir", lambda: tmp_path)
    core = FakeCore()
    w = edgewin.EdgeWindow(core)
    r = w.set_look("mfd:power", {"pin": True, "opacity": 0.1, "through": True})
    assert r["look"] == {"pin": True, "opacity": edgekit.MIN_OPACITY, "through": True}
    again = edgewin.EdgeWindow(core)
    assert again._looks["mfd:power"] == {"pin": True, "opacity": edgekit.MIN_OPACITY, "through": False}


def test_look_styles():
    solid = edgekit.look_of(None)
    assert edgekit.look_style(0, solid) == 0
    s = edgekit.look_style(0, edgekit.look_of({"through": True}))
    assert s & edgekit.WS_EX_TRANSPARENT and s & edgekit.WS_EX_LAYERED
    assert edgekit.look_style(s, solid) == 0
    assert edgekit.look_of({"opacity": float("nan")})["opacity"] == 1.0


# ---------------------------------------------------------------- the banner

def test_banner_off_until_switched_on_and_never_empty():
    assert overlay.clean("  ") is None
    b = overlay.clean("Quantanium", "x" * 500, "pink", 900)
    assert b["tone"] == "gold" and len(b["text"]) == 110 and b["seconds"] == overlay.MAX_S
    assert "off" in overlay.Banner(lambda: False).show("Hi")["error"]


def test_banner_picture():
    pytest.importorskip("PIL")
    img = overlay.picture(overlay.clean("Quantanium 41 %", "Can break at 62 % power", "green", 5))
    assert img.mode == "RGBA" and img.size[0] == overlay.WIDTH and img.getpixel((0, 0))[3] == 0


# ---------------------------------------------------------------- press and see

def finder(steps, stick=None):
    t = [100.0]
    seq = iter(steps)
    last = [([], [])]

    def read():
        last[0] = next(seq, last[0])
        return last[0]

    def sleep(s):
        t[0] += s
    f = keyfind.KeyFinder(read=read, stick=stick, clock=lambda: t[0], sleep=sleep)
    f.state, f.until, f._run_id = "listening", t[0] + keyfind.LISTEN_S, 1
    f.listen(1)
    return f


def test_a_key_with_its_modifier():
    f = finder([([], []), ([], []), (["lalt"], []), (["lalt", "n"], [])])
    assert f.state == "found" and f.found["input"] == "kb1_lalt+n"


def test_a_modifier_alone_counts_when_it_is_let_go():
    f = finder([([], []), ([], []), (["lctrl"], []), (["lctrl"], []), ([], [])])
    assert f.found["input"] == "kb1_lctrl"


def test_mouse_stick_and_what_was_held_already():
    assert finder([([], []), ([], []), ([], ["mouse4"])]).found["input"] == "mo1_mouse4"
    held = finder([(["w"], []), (["w"], []), (["w"], []), (["w", "g"], [])])
    assert held.found["input"] == "kb1_g"
    st = finder([([], [])], stick=lambda since: {"input": "js1_button4", "device": "VKB"})
    assert st.found["kind"] == "stick" and st.found["input"] == "js1_button4"
    assert finder([([], [])]).state == "timeout"


def test_key_names_are_the_games():
    assert keyfind.name_of(0x31, False) == "n" and keyfind.name_of(0x38, True) == "ralt" and keyfind.name_of(0x7F, False) is None
