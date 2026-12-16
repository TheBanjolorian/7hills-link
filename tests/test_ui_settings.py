"""Settings with a side menu (0.36.0): the page's structure, checked without a browser."""
import re
from pathlib import Path

HTML = (Path(__file__).parent.parent / "src" / "sevenhills_link" / "ui" / "index.html").read_text(encoding="utf-8")
SECTIONS = ["Startup", "Game", "Callouts", "Deck", "Edge", "App"]


def _ids():
    return re.findall(r'\bid="([^"]+)"', HTML)


def test_every_section_has_a_menu_button_a_status_and_a_pane():
    ids = _ids()
    for s in SECTIONS:
        for prefix in ("sn", "sns", "sp"):
            assert ids.count(prefix + s) == 1, prefix + s
    keys = re.search(r"const S_SECS = \[([^\]]+)\]", HTML).group(1)
    assert [k.strip(" '") for k in keys.split(",")] == [s.lower() for s in SECTIONS]


def test_section_names_from_before_036_still_open_a_section():
    old = dict(re.findall(r"(sec[A-Za-z]+): '([a-z]+)'", re.search(r"const S_OLD = \{([^}]+)\}", HTML).group(1)))
    assert set(old) == {"secGeneral", "secLive", "secGame", "secBlueprints", "secCallouts", "secDeck", "secEdge", "secUpdates", "secAccount"}
    assert set(old.values()) <= {s.lower() for s in SECTIONS}
    # Home's "Callouts" box opens Settings at the callouts.
    assert "toggleSettings('secCallouts')" in HTML and old["secCallouts"] == "callouts"


def test_no_setting_was_lost_in_the_move():
    """Every control the old Settings view had is still on the page, once."""
    ids = _ids()
    for i in ["prefStart", "prefTray", "prefOnlineStart", "vStartSw", "vGameSw", "prefEdge", "prefSticksSdl", "scrBtn", "scrReport",
              "scrCopyRow", "bpOldBtn", "bpOldHint", "coOn2", "coShip", "coShipLine", "coInfo", "coErr", "coFamilies", "prefActions",
              "actErr", "deckWhere", "deckKeyBtn", "deckClients", "edgeBtn", "edgeWhere", "prefEdgeKeys", "prefEdgeGuard",
              "prefMiningRead", "prefEdgeCapture", "prefEdgeDemo", "prefAuto", "updInfo", "updBtn2", "checkBtn", "uninstRow",
              "acctText", "unlinkBtn", "startLabel", "startHint", "ppLine", "ppErr2"]:
        assert ids.count(i) == 1, i


def test_the_passphrase_never_shows_unless_asked():
    field = re.search(r'<input[^>]*id="ppInput2"[^>]*>', HTML).group(0)
    assert 'type="password"' in field and 'autocomplete="off"' in field
