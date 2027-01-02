"""core.position_state: what Cockpit's map says when it has no exact position of the member (0.63.0)."""

from types import SimpleNamespace as NS

import pytest

from sevenhills_link.core import Core


def core(mode="full", stopped=None, may=True, switch=True, status="reading", pos=None, space=None):
    return NS(sharing=NS(stopped=lambda: stopped), share_mode=lambda: mode, may=lambda what: may,
              prefs={"exact_position": switch}, screen=NS(status=status), tracker=NS(screen_pos=pos, screen_space=space))


@pytest.mark.parametrize("given,says", [
    ({"stopped": "off"}, "telemetry"), ({"mode": "off"}, "telemetry"), ({"mode": "online"}, "ship_health"),
    ({"may": False}, "rank"), ({"switch": False}, "switch"), ({"status": "unavailable"}, "no_reader"),
    ({"status": "no_text"}, "no_text"), ({"status": "reading"}, "unread"), ({"status": "idle"}, "not_in_front"),
    ({"pos": {"lat": 1}}, "ok"), ({"status": "idle", "space": {"x": 1}}, "ok"),
])
def test_the_first_thing_in_the_way_is_said(given, says):
    assert Core.position_state(core(**given)) == says
