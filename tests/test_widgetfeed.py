"""The iCUE widget's door into Link (widgetfeed.py): who gets in, and that only what it shows goes out."""

import http.client
import json
import time

import pytest

from sevenhills_link import widgetfeed
from test_deckfeed import FakeCore, _feed


def ask(feed, key=None, origin=None, method="GET", path="/v1/widget", host=None):
    c = http.client.HTTPConnection("127.0.0.1", feed.port, timeout=5)
    h = {"Host": host or f"localhost:{feed.port}"}
    if key is not None:
        h["Authorization"] = "Bearer " + key
    if origin is not None:
        h["Origin"] = origin
    c.request(method, path, headers=h)
    r = c.getresponse()
    return r, r.read()


@pytest.fixture
def feed(tmp_path):
    f = _feed(tmp_path)
    yield f
    f.stop()


def test_the_widget_gets_in_with_its_own_key_only(feed):
    assert ask(feed)[0].status == 401
    assert ask(feed, feed.key)[0].status == 401                      # the Stream Deck's key is another
    r, body = ask(feed, feed.widget.key, "null")
    assert r.status == 200 and r.getheader("Access-Control-Allow-Origin") == "null"
    assert json.loads(body)["ship"]["name"] == "Idris P"


def test_the_widgets_key_opens_nothing_else(feed):
    for method, path in (("GET", "/v1/state"), ("GET", "/v1/stream"), ("POST", "/v1/voice/ptt"), ("POST", "/v1/ship"), ("POST", "/v1/widget")):
        assert ask(feed, feed.widget.key, method=method, path=path)[0].status == 401
    assert ask(feed, feed.widget.key, "null", path="/v1/state")[0].status == 403


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost.evil.example", "https://www.7hills.space", "nonsense"])
def test_a_web_page_is_refused_whatever_key_it_has(feed, origin):
    for method in ("GET", "OPTIONS"):
        r, _ = ask(feed, feed.widget.key, origin, method)
        assert r.status == 403 and r.getheader("Access-Control-Allow-Origin") is None


def test_another_host_is_refused(feed):
    assert ask(feed, feed.widget.key, "null", host="evil.example:47862")[0].status == 403


def test_the_browser_may_ask_first(feed):
    r, _ = ask(feed, origin="null", method="OPTIONS")
    assert r.status == 204 and r.getheader("Access-Control-Allow-Headers") == "Authorization"
    assert r.getheader("Access-Control-Allow-Private-Network") == "true"
    assert ask(feed, origin="null", method="OPTIONS", path="/v1/state")[0].status == 403


def test_the_key_stays_between_starts_until_a_new_one_is_asked_for(tmp_path):
    f = _feed(tmp_path)
    key = f.widget.key
    f.stop()
    f = _feed(tmp_path)
    try:
        assert f.widget.key == key and json.loads((tmp_path / "widget.json").read_text())["key"] == key
        f.new_key()
        assert f.widget.key != key and ask(f, key, "null")[0].status == 401
    finally:
        f.stop()


def test_a_widget_alone_is_reason_to_fetch_the_party(tmp_path):
    calls = []
    f = _feed(tmp_path, calls=calls)
    try:
        time.sleep(0.2)
        assert not calls and f.status()["widget"] is False
        ask(f, f.widget.key, "null")
        end = time.time() + 3
        while not calls and time.time() < end:
            time.sleep(0.05)
        assert calls and f.status()["widget"] is True
    finally:
        f.stop()


def test_nothing_secret_and_nobody_elses_health_goes_out(feed):
    feed.core.passphrase = "SECRET-PASS"
    feed.view = {"party": {"id": "p", "name": "Nightfall"}, "me": "a", "players": [
        {"user_id": "a", "name": "Me", "status": "ship", "ship_label": "AEGS_Idris_P", "seat_name": "Pilot", "health": 0.31, "vitals": {"health": 31}},
        {"user_id": "b", "name": "B", "status": "down", "health": 0.02, "vitals": {"health": 2}}]}
    text = json.dumps(widgetfeed.answer(feed))
    assert "SECRET-PASS" not in text and "7hl_test" not in text and "uec" not in text and feed.key not in text
    assert "0.31" not in text and "0.02" not in text and "down" not in text and "vitals" not in text
    people = json.loads(text)["party"]["people"]
    assert people[0] == {"name": "Me", "text": "Idris P · pilot", "me": True} and people[1]["text"] == "In game"


def test_the_ship_as_the_widget_shows_it():
    s = widgetfeed.ship_of({"vehicle": {"state": {
        "class_name": "DRAK_Cutlass_Black", "health": 0.97, "master_mode": {"mode": "VEHICLE_MASTER_MODE_NAVIGATION"},
        "shields": {"level": 0.79, "faces": [0.96, 0.88, 0.41, 0.92]},
        "flight": {"state": {"gear": "VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED"},
                   "instruments": {"speed": 184.2, "altitude": 3.4e38, "hydrogen_fuel": 0.64, "g_meter": {"current": 2.1}}}}}})
    assert s["name"] == "Cutlass Black" and s["mode"] == "NAV" and s["gear"] == "up" and s["altitude"] is None
    assert s["faces"] == {"front": 96, "back": 88, "left": 41, "right": 92} and s["quantum"] is None and s["hydrogen"] == 64
    assert widgetfeed.ship_of({}) is None and widgetfeed.body_of(None) is None


def test_answers_with_no_game_and_no_party(tmp_path):
    f = _feed(tmp_path, view={"party": None})
    f.core.stream.connected = False
    try:
        a = json.loads(ask(f, f.widget.key, "null")[1])
        assert a["ship"] is None and a["party"] is None and a["telemetry"] is False and a["nav"] == []
    finally:
        f.stop()


def test_the_widget_packs_the_same_every_time(tmp_path):
    import importlib.util
    import zipfile
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("pack", Path(__file__).parent.parent / "widget" / "pack.py")
    pack = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pack)
    a, b = tmp_path / "a.icuewidget", tmp_path / "b.icuewidget"
    pack.pack(a)
    pack.pack(b)
    assert a.read_bytes() == b.read_bytes()
    names = zipfile.ZipFile(a).namelist()
    assert {"manifest.json", "index.html", "scripts/main.js"} <= set(names) and not any("\\" in n or "test" in n for n in names)
