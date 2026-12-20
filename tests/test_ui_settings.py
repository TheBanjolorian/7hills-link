"""Settings with a side menu (0.36.0): the page's structure, checked without a browser."""
import re
from pathlib import Path

HTML = (Path(__file__).parent.parent / "src" / "sevenhills_link" / "ui" / "index.html").read_text(encoding="utf-8")
SECTIONS = ["Startup", "Voice", "Game", "Callouts", "Deck", "Edge", "App"]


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


def test_voice_tab_controls_moved_to_settings_are_all_there_once():
    """0.36.0: microphone, headphones, volumes, keys and sounds left the Voice tab for Settings → Voice."""
    ids = _ids()
    for i in ["vMic", "vLevel", "vHear", "vMicErr", "vOut", "coTest", "vOutErr", "vVoices", "vVoicesPct", "coVol", "coPct", "coTone",
              "coTonePct", "vCommsKeys", "vCommsNote", "vActive", "vNoise", "vClick", "vRxClick", "vJoys", "vRelease", "vReleasePct"]:
        assert ids.count(i) == 1, i
    pane = HTML[HTML.index('id="spVoice"'):HTML.index('id="spGame"')]
    tab = HTML[HTML.index('id="voiceView"'):HTML.index('id="gameView"')]
    assert 'id="vMic"' in pane and 'id="vActive"' in pane and 'id="vCommsKeys"' in pane
    # What you use while playing stays on the tab.
    for i in ["vOn", "vDeafen2", "vList", "vPeople", "vDnd", "vGroups", "vBar"]:
        assert 'id="%s"' % i in tab, i


def test_every_control_in_a_channel_row_is_still_drawn():
    row = HTML[HTML.index("function netRow(n, v) {"):HTML.index("// ------------------------------------------------------------ chats and Dispatch asks")]
    for act in ["learn", "unbind", "toggle", "more", "vol", "pan", "pin", "pinreset", "active"]:
        assert 'data-act="%s"' % act in row, act


def test_update_button_in_the_header_uses_the_same_action():
    # 0.42.1: top left beside the name, hidden until a new version is on its way.
    head = HTML.split("<header>", 1)[1].split("</header>", 1)[0]
    assert 'id="hdrUpd"' in head and 'onclick="updAction()"' in head
    assert head.index('class="name"') < head.index('id="hdrUpd"') < head.index('id="tabs"')
    assert _ids().count("hdrUpd") == 1
