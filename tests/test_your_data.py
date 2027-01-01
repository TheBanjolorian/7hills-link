"""Settings › Your data (0.54.0): the newest upload as it went, and how a member checks this copy."""

import json
import re
import sys
from pathlib import Path

import pytest

from sevenhills_link import __version__, api, app

HTML = (Path(__file__).parent.parent / "src" / "sevenhills_link" / "ui" / "index.html").read_text(encoding="utf-8")
PANE = HTML[HTML.index('id="spData"'):HTML.index('id="spApp"')]


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(api, "last_ingest", {})
    return app.JsApi.__new__(app.JsApi)


def test_it_shows_the_very_text_that_was_sent(window, monkeypatch):
    wire = []
    monkeypatch.setattr(api, "_send", lambda method, path, data, headers, timeout, limit=None: (wire.append(data), (200, "OK", b'{"ok":true}'))[1])
    assert window.last_sent() is None and window.last_sent(True) is None
    api.ingest("7hl_x", {"vehicle": {"state": {"name": "s"}}, "actor": {"vitals": {"heart_rate": 70}}}, ["E"], location={"place_id": "orison"})
    few, all_ = window.last_sent(), window.last_sent(True)
    assert "text" not in few and few["bytes"] == len(wire[0]) and few["parts"] == ["ship", "body", "place"] and few["ago"] < 5
    assert json.loads(all_["text"]) == json.loads(wire[0])
    assert "7hl_x" not in all_["text"]
    # On foot, and then with no telemetry at all.
    api.ingest("7hl_x", {"vehicle": {}, "actor": {"vitals": {"heart_rate": 70}}}, [])
    assert window.last_sent()["parts"] == ["body"]
    api.ingest("7hl_x", None, [], why="off")
    assert window.last_sent()["parts"] == [] and json.loads(window.last_sent(True)["text"])["tele"] == {"why": "off"}


def test_an_upload_7net_did_not_take_is_not_shown_as_sent(window, monkeypatch):
    monkeypatch.setattr(api, "_send", lambda *a, **k: (503, "Busy", b"{}"))
    with pytest.raises(api.ApiError):
        api.ingest("7hl_x", {}, [])
    assert window.last_sent() is None


def test_the_command_names_this_very_file(window, monkeypatch):
    monkeypatch.setattr(app.installer, "is_packaged", lambda: True)
    monkeypatch.setattr(sys, "executable", r"C:\Users\O'Hara $x\AppData\Local\Programs\7HillsLink\7HillsLink.exe")
    # In single quotes PowerShell reads $ as it stands, and '' as one quote.
    assert window.own_copy() == r"Get-FileHash 'C:\Users\O''Hara $x\AppData\Local\Programs\7HillsLink\7HillsLink.exe'"
    monkeypatch.setattr(app.installer, "is_packaged", lambda: False)
    assert window.own_copy() is None


def test_the_links_lead_to_the_page_and_to_the_code_of_this_version():
    assert app.LINKS["data"] == "https://www.7hills.space/wiki/what-link-sends"
    assert app.LINKS["code"].endswith("/7hills-link/tree/v" + __version__) and app.LINKS["releases"].endswith("/releases/tag/v" + __version__)
    assert set(re.findall(r"api\('open_link','(\w+)'\)", PANE)) == {"data", "code", "releases"}


def test_every_box_that_sends_something_says_what_you_get_and_what_you_miss():
    home = HTML[HTML.index('<section class="tiles"'):HTML.index('id="chatView"')]
    boxes = {m.group(1): m.group(2) for m in re.finditer(r'<div class="tile" id="(\w+)">(.*?)(?=<div class="tile"|<div class="tgroup")', home, re.S)}
    for box in ("tPos", "tBp", "tGl", "tBb"):
        for word in ("<strong>Sent:</strong>", "<strong>You get:</strong>", "<strong>Off:</strong>", "Everything Link sends"):
            assert boxes[box].count(word) == 1, (box, word)
    row = HTML[HTML.index('id="tTele"'):HTML.index('id="vStrip"')]                                             # 0.62.0
    assert "Everything Link sends" in row and "sends no telemetry at all" in row
    assert "What leaves this PC" in home


def test_what_was_sent_is_hidden_until_asked_for():
    assert '<pre class="sent hidden" id="dataText"' in PANE and "let DATA_ALL = false" in HTML
    # And read from Link only while the tab is open.
    assert HTML.count("paintSent(s)") == 2 and "if (S_SEC === 'data' && !$('settingsView').classList.contains('hidden')) paintSent(s)" in HTML
