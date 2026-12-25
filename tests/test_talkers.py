"""Who talks now (talkers.py, 0.37.0): the pills in the window's top row, and the footer they made room for."""
import re
from pathlib import Path

from sevenhills_link.talkers import LINGER, Talkers

HTML = (Path(__file__).parent.parent / "src" / "sevenhills_link" / "ui" / "index.html").read_text(encoding="utf-8")


def voice(*nets, on=True, running=True):
    return {"on": on, "running": running, "nets": list(nets)}


def net(i, label, talking=(), on=True, **kw):
    return {"id": i, "label": label, "talking": list(talking), "on": on, **kw}


def names(rows):
    return [(r["name"], r["talking"]) for r in rows]


def test_everyone_talking_across_nets_first_to_start_first():
    t = Talkers()
    assert t.update(voice(net("org", "Org", ["Kill"])), 100.0)[0]["tag"] == "Org"
    rows = t.update(voice(net("org", "Org", ["Kill"]), net("ship:1:eng", "Engineering", ["Zed"]), net("party:9", "Party", ["Crim"])), 101.0)
    assert names(rows) == [("Kill", True), ("Zed", True), ("Crim", True)]
    assert rows[1]["net"] == "ship:1:eng" and rows[1]["label"] == "Engineering"


def test_a_name_stays_greyed_for_a_few_seconds_after_the_talk_ended():
    t = Talkers()
    t.update(voice(net("org", "Org", ["Kill"])), 100.0)
    quiet = voice(net("org", "Org"))
    rows = t.update(quiet, 101.0)
    assert names(rows) == [("Kill", False)] and rows[0]["ago"] == 1.0
    assert names(t.update(quiet, 100.0 + LINGER)) == [("Kill", False)]
    assert t.update(quiet, 100.0 + LINGER + 0.1) == []


def test_those_talking_come_before_those_who_stopped_latest_stop_first():
    t = Talkers()
    t.update(voice(net("org", "Org", ["A", "B"])), 100.0)
    t.update(voice(net("org", "Org", ["B"])), 101.0)          # A stopped at 100
    rows = t.update(voice(net("org", "Org", ["C"])), 102.0)   # B stopped at 101, C began
    assert names(rows) == [("C", True), ("B", False), ("A", False)]


def test_talking_again_within_the_wait_is_one_pill_not_two():
    t = Talkers()
    t.update(voice(net("org", "Org", ["A"])), 100.0)
    t.update(voice(net("org", "Org")), 101.0)
    assert names(t.update(voice(net("org", "Org", ["A"])), 102.0)) == [("A", True)]


def test_a_net_switched_off_and_voice_off_show_nobody():
    t = Talkers()
    assert t.update(voice(net("org", "Org", ["A"], on=False)), 100.0) == []
    t.update(voice(net("org", "Org", ["A"])), 100.0)
    assert t.update(voice(net("org", "Org", ["A"]), on=False), 100.5) == []
    assert t.update(voice(net("org", "Org", ["A"]), running=False), 100.5) == []


def test_tag_is_the_squadrons_own_or_the_start_of_the_label():
    t = Talkers()
    rows = t.update(voice(net("sq:1", "Ravens Squadron", ["A"], tag="RVN", color="#3366FF"), net("leads", "Squadron Leads channel", ["B"])), 1.0)
    assert (rows[0]["tag"], rows[0]["color"]) == ("RVN", "#3366FF")
    assert rows[1]["tag"] == "Squadron Lea"


def test_the_same_name_in_two_nets_is_two_pills():
    t = Talkers()
    assert len(t.update(voice(net("org", "Org", ["A"]), net("party:1", "Party", ["A"])), 1.0)) == 2


# ---- the page ---------------------------------------------------------------------------------

def test_header_has_the_talk_row_and_footer_has_what_left_the_header_and_the_status_card():
    ids = re.findall(r'\bid="([^"]+)"', HTML)
    for i in ["talkRow", "steps", "delay", "traffic", "ver", "clock"]:
        assert ids.count(i) == 1, i
    head = HTML[HTML.index("<header>"):HTML.index("</header>")]
    foot = HTML[HTML.index('<footer class="foot"'):HTML.index("</footer>")]
    assert 'id="talkRow"' in head and "open_dashboard" not in head and 'id="ver"' not in head
    for i in ["steps", "delay", "traffic", "ver", "clock"]:
        assert 'id="%s"' % i in foot, i
    assert "open_dashboard" in foot
    # The header keeps what you act on: the tabs, Mute comms, your status, settings, quit.
    for i in ["tabs", "cmBtn", "pBtn", "gearBtn"]:
        assert 'id="%s"' % i in head, i


def test_mute_comms_is_one_button_in_the_header():
    """0.54.0: it was an icon on Home, a button on Voice and a pill in the header. Now it is one, on every tab, and
    it is as wide muted as not, so it stays under the pointer."""
    assert HTML.count('onclick="voiceDeafen()"') == 1
    head = HTML[HTML.index("<header>"):HTML.index("</header>")]
    assert 'id="cmBtn"' in head and 'onclick="voiceDeafen()"' in head
    assert re.search(r"\.cmbtn \{ width: 136px;", HTML) and not re.search(r"\.cmbtn\.on \{[^}]*width", HTML)
    # Pressed while muted it blinks, and a name you do not hear is not drawn as one you do.
    assert "$('cmBtn').classList.add('blink')" in HTML
    assert "' · muted, you do not hear it'" in HTML


def test_page_paints_the_talkers_and_the_clock_from_the_status():
    assert "paintTalkers(s.talkers || [])" in HTML
    assert re.search(r"const T_MAX = 3\b", HTML)
    assert "$('clock').textContent" in HTML
