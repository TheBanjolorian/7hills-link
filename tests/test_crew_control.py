"""0.45.0: the pilot's "Let crew control my ship" (Home → Ship control). 7Net says in the party view
whether the pilot of the ship the member is aboard lets crew use ship actions; an engineer in a crew
seat is held back while it is off. No answer holds nothing back."""

import time
from types import SimpleNamespace

from sevenhills_link import core, edgewin, shipview


def seat(role, loco="SEATED"):
    return {"actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_" + loco, "crew_role": "ACTOR_CREW_ROLE_" + role}}}


def view(allowed, pilot="Crimson"):
    return {"me": "me", "engineer": True, "crew_control": {"allowed": allowed, "pilot": pilot}}


def test_the_pilots_answer_from_the_view():
    now = time.time()
    assert shipview.crew_control_off(view(False), now - 1, now) == "Crimson"
    assert shipview.crew_control_off(view(False, pilot=None), now - 1, now) == "The pilot"
    assert shipview.crew_control_off(view(True), now - 1, now) is None
    assert shipview.crew_control_off({"me": "me", "crew_control": None}, now - 1, now) is None   # nobody else in the pilot seat
    assert shipview.crew_control_off({"me": "me"}, now - 1, now) is None                         # an older 7Net
    assert shipview.crew_control_off(None, now - 1, now) is None
    assert shipview.crew_control_off(view(False), now - 60, now) is None                         # too old: no answer
    assert shipview.crew_control_off(view(False), 0.0, now) is None


def fake(frame, engineer=True, may=True, deck_view=None, deck_at=0.0, own_view=None, own_at=0.0):
    f = SimpleNamespace(_peek_frame=lambda: frame, engineer=lambda: engineer, may=lambda k: may,
                        deck=SimpleNamespace(view=deck_view, view_at=deck_at), _view=own_view, _view_at=own_at)
    f.crew_control_off = lambda: core.Core.crew_control_off(f)
    f.ship_actions_why = lambda: core.Core.ship_actions_why(f)
    return f


def test_an_engineer_in_a_crew_seat_is_held_back_while_the_pilot_says_no():
    now = time.time()
    f = fake(seat("GUNNER"), own_view=view(False), own_at=now)
    assert core.Core.ship_actions_why(f) == "Crimson has crew control off"
    assert core.Core.ship_actions_ok(f) is False
    f = fake(seat("GUNNER"), own_view=view(True), own_at=now)
    assert core.Core.ship_actions_ok(f) is True


def test_the_freshest_view_counts():
    now = time.time()
    f = fake(seat("CREW"), deck_view=view(True), deck_at=now, own_view=view(False), own_at=now - 5)
    assert core.Core.ship_actions_ok(f) is True
    f = fake(seat("CREW"), deck_view=view(True), deck_at=now - 5, own_view=view(False), own_at=now)
    assert core.Core.ship_actions_ok(f) is False


def test_the_pilot_seat_and_the_old_rules_are_untouched():
    now = time.time()
    # The pilot's own seat: the rank decides, whatever a view says.
    assert core.Core.ship_actions_ok(fake(seat("PILOT"), own_view=view(False), own_at=now)) is True
    assert core.Core.ship_actions_why(fake(seat("PILOT"), may=False)) == "Not available for your rank"
    # A crew seat without the engineer role: as before.
    assert core.Core.ship_actions_why(fake(seat("GUNNER"), engineer=False)) == "Not from this seat: pilot or engineer only"
    # No answer about the pilot: an engineer works as before.
    assert core.Core.ship_actions_ok(fake(seat("GUNNER"))) is True


def test_edge_says_why():
    now = time.time()
    f = fake(seat("GUNNER"), own_view=view(False), own_at=now)
    f.prefs = SimpleNamespace(get=lambda k: k == "ship_actions")
    w = edgewin.EdgeApi(f, lambda: "https://www.7hills.space/edge")
    assert w._seat_ok() == (False, "Crimson has crew control off")
    assert w._seat_ok(suit=True) == (True, None)


def test_the_members_own_switch():
    c = SimpleNamespace(settings={"crew_control": False})
    assert core.Core.crew_control(c) is False
    assert core.Core.crew_control(SimpleNamespace(settings={"share_mode": "full"})) is True   # an older 7Net
    assert core.Core.crew_control(SimpleNamespace(settings=None)) is True
