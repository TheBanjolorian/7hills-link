"""Settings with a side menu (0.36.0) and Assist (0.50.0): the page's structure, checked without a browser."""
import re
from pathlib import Path

from sevenhills_link import app

HTML = (Path(__file__).parent.parent / "src" / "sevenhills_link" / "ui" / "index.html").read_text(encoding="utf-8")
SECTIONS = ["Startup", "Voice", "Game", "Callouts", "Deck", "Edge", "Data", "App"]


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
    for i in ["prefStart", "prefTray", "prefOnlineStart", "vStartSw", "vGameSw", "prefEdgeTop", "prefSticksSdl", "scrBtn", "scrReport",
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
    tab = HTML[HTML.index('id="voiceView"'):HTML.index('id="assistView"')]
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


# ---- 0.46.0: the layout


def test_settings_leaves_no_tab_open_or_lit_under_it():
    body = HTML[HTML.index("function toggleSettings(section) {"):HTML.index("const S_SECS = ")]
    for v in re.findall(r'<div class="view hidden" id="([a-zA-Z]+View)"', HTML):
        if v not in ("settingsView", "installView"):
            assert "'%s'" % v in body, v
    # bindShown() lets go of the joysticks: the view is hidden by then, so nothing of Assist shows.
    assert "api('ai_open', false)" in body and body.index("show(v, false)") < body.index("bindShown()") and "#tabs .on" in body


def test_cockpit_is_the_first_thing_on_home_while_it_is_closed():
    """0.48.0: a card at the very top, there only while the window is closed (Costas, 2026-12-23)."""
    home = HTML[HTML.index('id="mainView"'):HTML.index('id="chatView"')]
    # Only a new version and Org Command asking for help come before it, and they are hardly ever there.
    first = re.search(r'<section class="card[^>]*>', home).group(0)
    assert 'id="cockCard"' in first and "hidden" in first
    card = home[home.index(first):home.index("</section>", home.index(first))]
    assert "showCockpit()" in card and "Show Cockpit" in card
    assert _ids().count("cockCard") == _ids().count("cockBtn") == _ids().count("cockLine") == 1
    # When it shows is cockpit.py's to say (status()["edge"]["card"]); it stays while the window is on its way.
    assert HTML.count("show('cockCard', !!e.card || COCK_BUSY)") == 1
    for gone in ("tEdge", "edgeOpen", "edgeStart", "prefEdge"):
        assert _ids().count(gone) == 0, gone


def test_what_members_read_says_cockpit():
    """0.48.0: the window is called Cockpit. "Edge" is left for the screen itself (and in ids and keys)."""
    text = re.sub(r"<!--.*?-->|/\*.*?\*/|(?m:^\s*//.*$)", "", HTML, flags=re.S)
    for old in ("Edge window", "Edge page", "Edge view", "Open Edge"):
        assert old not in text, old
    assert set(re.findall(r"[\w-]+ Edge\b(?! screen)", text)) <= {"Xeneon Edge"}


def test_every_box_on_home_stands_in_a_group_that_says_how_many_it_has():
    home = HTML[HTML.index('<section class="tiles"'):HTML.index('id="chatView"')]
    groups = home.split('<div class="tgroup"')[1:]
    assert len(groups) == 6
    for g in groups:
        n, boxes = int(re.match(r' style="--n:(\d)"', g).group(1)), g.count('<div class="tile"')
        assert boxes == n or (boxes == 0 and "tlinks" in g), g[:80]


# ---- 0.50.0: what was on the Game tab


def _has(part: str, *ids: str) -> None:
    for i in ids:
        assert part.count('id="%s"' % i) == 1 and _ids().count(i) == 1, i


def test_the_game_tab_went_into_assist_and_nothing_was_lost_in_the_move():
    """The bindings, the backup of them and what Link may press stand together (Costas, 2026-12-23)."""
    assist = HTML[HTML.index('id="assistView"'):HTML.index('id="settingsView"')]
    main, under = assist[:assist.index('id="gFlight"')], assist[assist.index('id="gFlight"'):]
    panes = ("asPaneBind", "asPaneBackup", "asPaneHelmet", "asPaneSeq")
    at = [main.index('id="%s"' % i) for i in panes]
    assert at == sorted(at) and [main.count("asTab('%s')" % t) >= 1 for t in ("bind", "backup", "helmet", "seq")] == [True] * 4
    # What Link has to tell about the bindings stands over them all; the bindings themselves are a page of their own.
    _has(main[:at[0]], "gChans", "gWatch", "gKeep", "gPatch", "gReset", "gMoved", "gLost", "asWinErr")
    _has(main[at[0]:at[1]], "bindFrame")
    _has(main[at[1]:at[2]], "gKnown", "gLast", "gAuto", "gCloud", "gCloudLine", "gBackups", "gBkCount")
    _has(main[at[2]:at[3]], "asOn", "asHelmet", "asLog", "asErr", "asLine")
    _has(main[at[3]:], "bdOn", "bdList", "bdName", "bdAction", "bdSteps", "bdPick", "bdLog", "bdErr", "bdLine")
    _has(under, "fcRows", "pbRows", "pbGo", "cpFrom", "cpTo", "cpGo", "rsList", "rsDevices", "rsGo", "gName", "gConfirm")
    # The installs went the other way: into Settings, Game.
    _has(HTML[HTML.index('id="spGame"'):HTML.index('id="spCallouts"')], "channels", "channelsMissing", "pathErr")
    for gone in ("gameView", "tabGame", "gEdit", "gCheck"):
        assert gone not in _ids(), gone


def test_the_main_page_only_calls_what_the_bridge_has():
    asked = set(re.findall(r"\b(?:api|call|gCall)\(\\?'(\w+)\\?'", HTML))
    have = {n for n in dir(app.JsApi) if not n.startswith("_")}
    assert len(asked) > 60 and asked <= have, asked - have
    # And only functions that are there stand behind its buttons.
    handlers = set(re.findall(r"""on(?:click|input|change|keydown)=\\?["'](\w+)\(""", HTML)) - {"if"}
    missing = [n for n in sorted(handlers) if not re.search(r"\bfunction %s\(|\b(?:const|let) %s =|window\.%s =" % (n, n, n), HTML)]
    assert not missing
