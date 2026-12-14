"""tests/data/callout_cases.json is what the rules say today (tools/make_callout_cases.py).
7Net's copy of the rules (lib/callout-rules.mjs, for the black box replay) is checked against
the same file, so this test fails when a rule changes and the file was not made again."""

import json
from pathlib import Path

import pytest

from callout_frames import foot, ship
from sevenhills_link.callouts import Engine

CASES = json.loads((Path(__file__).parent / "data" / "callout_cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_rules_still_say_what_the_cases_say(case):
    e = Engine()
    e.configure(case["cfg"])
    e.set_ships(case["ships"])
    t = 1000.0
    for (dt, kind, kw, events), want in zip(case["steps"], case["expect"]):
        t = round(t + dt, 6)
        frame = ship(**kw) if kind == "ship" else foot(**kw) if kind == "foot" else None
        said = [k for k, _ in e.feed(frame, events, t)]
        assert [said, e.loop, dict(e.detail)] == want, f"t={t}: run tools/make_callout_cases.py and copy the file to 7Net"
