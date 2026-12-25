"""The keyboard and the mouse, drawn, under Assist > Bindings > Keyboard, mouse (0.53.0): where every key lies and what is printed on
it (ui/keyboard.js), what it does in each place and the word for that (game/keycaps.py), and 7Hills Link's own keys among them.

The bindings are Costas's own LIVE file, on the desk from test_bindings_window.py."""

import json
import re
import subprocess

import pytest

from gamefix import game, home  # noqa: F401 - the fixtures
from sevenhills_link import bindwin
from sevenhills_link.game import bindlist, keycaps, keyfind, press
from test_bindings_window import GEAR, LIST, NODE, UI, desk, page  # noqa: F401 - desk is a fixture
from test_bindlist import LAND, longer, row, rows

ALL = list(keycaps.PLACES)


# ------------------------------------------------------------------ the shape and the signs, through node

SWEDISH = {"Backquote": "§", "Minus": "+", "Equal": "´", "BracketLeft": "å", "BracketRight": "¨", "Semicolon": "ö", "Quote": "ä", "Backslash": "'",
           "IntlBackslash": "<", "Comma": ",", "Period": ".", "Slash": "-"} | {"Key" + c.upper(): c for c in "abcdefghijklmnopqrstuvwxyz"}
AMERICAN = SWEDISH | {"Backquote": "`", "Minus": "-", "Equal": "=", "BracketLeft": "[", "BracketRight": "]", "Semicolon": ";", "Quote": "'",
                      "Backslash": "\\", "IntlBackslash": "\\", "Slash": "/"}
FRENCH = SWEDISH | {"KeyQ": "a", "KeyA": "q", "KeyW": "z", "KeyZ": "w", "KeyM": ",", "Semicolon": "m", "Comma": ";", "Period": ":", "Slash": "!",
                    "Minus": ")", "Equal": "=", "BracketLeft": "^", "BracketRight": "$", "Quote": "ù", "Backslash": "*", "Backquote": "²"}
DRAW = r"""
const K = require(process.argv[2]), out = {}
for (const [name, printed] of Object.entries(JSON.parse(process.argv[3]))) out[name] = { iso: K.iso(printed), signs: K.signs(printed), ...K.lay(printed) }
out.codes = ['KeyN', 'BracketLeft', 'IntlBackslash', 'NumpadEnter', 'ArrowUp', 'AltRight', 'F12', 'Digit0', 'MediaPlayPause'].map(K.byCode)
out.on = ['maxis_x', 'maxis_z', 'mouse1_2', 'tilde', 'n'].map(K.on)
out.mouse = ['mouse1', 'move', 'n'].map(K.ofMouse)
out.size = [K.WIDE, K.HIGH]
console.log(JSON.stringify(out))
"""


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    if not NODE:
        pytest.skip("node is not installed")
    f = tmp_path_factory.mktemp("keyboard") / "draw.js"
    f.write_text(DRAW, encoding="utf-8")
    # "silent": Windows does not say what is printed. "gaps": it leaves out a key. "accents": they come as the bare accent.
    asked = {"sv": SWEDISH, "us": AMERICAN, "fr": FRENCH, "silent": {}, "none": None, "linux": AMERICAN | {"IntlBackslash": "<"},
             "gaps": {k: v for k, v in SWEDISH.items() if k != "BracketRight"}, "accents": SWEDISH | {"BracketRight": "\u0308", "Equal": "\u0301"}}
    r = subprocess.run([NODE, str(f), str(UI / "keyboard.js"), json.dumps(asked)], capture_output=True, text=True, timeout=60, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


def test_no_key_lies_on_another_and_none_is_missing(drawn):
    wide, high = drawn["size"]
    for name in ("sv", "us", "fr", "silent", "none", "linux"):
        keys = drawn[name]["main"]
        ids = [k["id"] for k in keys + drawn[name]["pads"]]
        assert len(ids) == len(set(ids)) and {*"abcdefghijklmnopqrstuvwxyz0123456789", *keycaps.HELD, "space", "enter", "np_5", "up"} <= set(ids)
        assert all(k["x"] >= 0 and k["y"] >= 0 and k["x"] + k["w"] <= wide - 5 and k["y"] + k["h"] <= high - 5 for k in keys), name
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                if "enter" in (a["id"], b["id"]) and (a["tall"] or b["tall"]):
                    continue            # a tall Enter has a corner cut out, and the key beside it lies in there
                assert a["x"] + a["w"] <= b["x"] + .01 or b["x"] + b["w"] <= a["x"] + .01 or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"], (name, a["id"], b["id"])
        # Every row is as long as the keyboard: a key of the wrong width would show there.
        assert len({round(max(k["x"] + k["w"] for k in keys if k["y"] == y)) for y in {k["y"] for k in keys} - {min(k["y"] for k in keys)} if y != 152 or not drawn[name]["iso"]}) == 1


def test_the_signs_are_the_ones_on_the_members_own_keyboard(drawn):
    def signs(name, *ids):
        return [next(k["t"] for k in drawn[name]["main"] if k["id"] == i) for i in ids]
    # The game goes by where a key lies: its "lbracket" is the key right of P.
    assert signs("sv", "lbracket", "rbracket", "semicolon", "apostrophe", "backslash", "oem_102", "grave", "q", "1") == ["Å", "¨", "Ö", "Ä", "'", "<", "§", "Q", "1"]
    assert signs("fr", "q", "a", "w", "semicolon", "1") == ["A", "Q", "Z", "M", "1"]
    assert signs("us", "lbracket", "backslash", "grave", "ralt") == ["[", "\\", "`", "Alt"] and signs("sv", "ralt") == ["AltGr"]
    assert drawn["sv"]["signs"]["lbracket"] == "Å" and drawn["silent"]["signs"] == drawn["none"]["signs"] == {}
    assert signs("silent", "lbracket") == signs("none", "lbracket") == ["["]
    # An accent of its own, and a key Windows leaves out: no sign rather than the American one.
    assert signs("accents", "rbracket", "equals") == ["¨", "´"] and signs("gaps", "rbracket", "lbracket") == ["", "Å"]


def test_a_european_keyboard_has_a_key_more_and_a_tall_enter(drawn):
    assert [drawn[n]["iso"] for n in ("sv", "fr", "us", "linux", "silent", "none")] == [True, True, False, False, False, False]
    def key(name, i):
        return next((k for k in drawn[name]["main"] if k["id"] == i), None)
    assert key("sv", "oem_102") and not key("us", "oem_102") and key("sv", "enter")["tall"] and not key("us", "enter")["tall"]
    assert key("sv", "lshift")["w"] < key("us", "lshift")["w"] and len(drawn["sv"]["main"]) == len(drawn["us"]["main"]) + 1


def test_a_pressed_key_is_found_and_the_mouse_has_its_own_names(drawn):
    assert drawn["codes"] == ["n", "lbracket", "oem_102", "np_enter", "up", "ralt", "f12", "0", None]
    assert drawn["on"] == [["move"], ["mwheel_up", "mwheel_down"], ["mouse1", "mouse2"], ["grave"], ["n"]] and drawn["mouse"] == [True, True, False]


def test_every_key_the_game_uses_itself_is_on_the_drawing(drawn):
    on = {k["id"] for k in drawn["sv"]["main"] + drawn["sv"]["pads"]} | {"tilde", "mouse1", "mouse2", "mouse3", "mouse4", "mouse5", "mouse1_2", "mwheel_up", "mwheel_down",
                                                                          "maxis_x", "maxis_y", "maxis_z"}
    used = {keycaps.split(a["defaults"]["kb"])[1] for m in LIST["maps"] for a in m["actions"] if a["defaults"]["kb"].strip()}
    assert used - on == set()


# ------------------------------------------------------------------ what stands on a key

def test_what_is_held_stands_first_however_the_game_wrote_it():
    assert keycaps.split("f5+lalt") == keycaps.split("lalt+f5") == (["lalt"], "f5") and keycaps.joined("F5+LAlt") == "lalt+f5"
    assert keycaps.joined("n+ralt+lshift") == "lshift+ralt+n" and keycaps.split("lshift") == ([], "lshift") and keycaps.split("lctrl+lalt") == (["lctrl"], "lalt")
    assert keycaps.split("") == ([], "") and keycaps.split("n") == ([], "n") and keycaps.joined("mouse1+mouse2") == "mouse1+mouse2"


def test_the_words_are_short_enough_to_stand_on_a_key():
    # Fifty pixels: ten letters in one piece at the most, and two lines. What is a little too long all the same, the page sets narrower.
    for action, word in keycaps.WORDS.items():
        assert word and max(len(p) for p in re.split("[ \u00ad]", word)) <= 10 and len(word) <= 20, action
    own = {"active:talk", "active:next", "active:prev", "event:all", "ai:talk", "comms:mute", "comms:down", "comms:up"}
    assert own <= set(keycaps.WORDS)


@pytest.mark.parametrize(("action", "label", "want"), [
    ("v_toggle_landing_system", "Landing System (Toggle)", "Landing gear"),             # from the list
    ("v_new_thing", "Beam Splitter - Increase", "Beam Splitter +"),                       # what a patch brings: the game's name, cut
    ("v_new_on", "Beam Splitter - Enable", "Beam Splitter on"), ("v_new_prev", "Cycle Previous Beam", "Prev. Beam"),
    ("emote_wave", "Wave", "Emote: wave"),
])
def test_an_action_without_a_word_gets_one_from_its_name(action, label, want):
    assert keycaps.word(action, label) == want


def test_an_action_answers_in_its_own_places():
    assert keycaps.places(*GEAR) == [press.SEAT] and keycaps.places("player", "jump") == [press.FOOT]
    assert keycaps.places("spaceship_targeting", "v_target_hail") == [press.SEAT, press.TURRET]
    assert keycaps.places("default", "toggle_chat") == keycaps.places("player_choice", "pc_interaction_mode") == ALL
    assert keycaps.places("player", "pl_exit") == [press.SEAT, press.TURRET, press.GROUND] and keycaps.places("player", "respawn") == [press.FOOT]
    # The film maker's camera would cover half the keyboard. What the player has put there himself is shown, or its key looks free.
    assert keycaps.places("view_director_mode", "view_save_view_1") == [] and keycaps.places("view_director_mode", "view_save_view_1", mine=True) == ALL
    known = {m["name"] for m in LIST["maps"]}
    assert set(press.PLACE) & known and all(p in ALL for m in LIST["maps"] for a in m["actions"] for p in keycaps.places(m["name"], a["name"]))


def test_a_key_in_the_list_says_what_the_drawing_needs(desk):
    longer(desk, spaceship_movement=[{"name": "v_new_thing", "label": "New thing", "defaults": {"kb": "f5+lalt"}}],
           player=[{"name": "attack1", "label": "Fire", "defaults": {"kb": "mouse1"}}, {"name": "respawn", "label": "Respawn", "defaults": {"kb": "f"}}])
    r = row(desk, GEAR, "kb")
    assert r["raw"] == "kb1_n" and r["face"] == {"at": [press.SEAT], "held": "", "cap": "n", "word": "Landing gear", "mode": "", "rank": 0}
    r = row(desk, ("spaceship_movement", "v_new_thing"), "kb")
    assert (r["raw"], r["input"], r["face"]["held"], r["face"]["cap"], r["face"]["word"]) == ("kb1_lalt+f5", "lalt+f5", "lalt", "f5", "New thing")
    r = row(desk, ("player", "attack1"), "kb")
    assert (r["device"], r["face"]["cap"], r["face"]["at"], r["face"]["rank"]) == ("mouse", "mouse1", [press.FOOT], -1)
    assert row(desk, ("player", "respawn"), "kb")["face"]["rank"] == 3          # it is not what one knows F for
    # On a joystick there is nothing of the kind.
    assert not [x for x in rows(desk) if ("face" in x) != (x["prefix"] in ("kb", "mo"))]


def test_the_wheel_as_an_axis_is_neither_more_nor_less(desk):
    # The game has "Increase Mining Laser Power" on the whole wheel: up is more and down is less.
    longer(desk, spaceship_mining=[{"name": "v_new_beam", "label": "Increase Beam", "axis": True, "defaults": {"kb": "maxis_z"}}, {"name": "v_new_beam_2", "label": "Increase Beam", "defaults": {"kb": "b"}}])
    wheel, key = (row(desk, ("spaceship_mining", a), "kb")["face"] for a in ("v_new_beam", "v_new_beam_2"))
    assert (wheel["word"], wheel["mode"], key["word"]) == ("Beam", "mining", "Beam +")


def test_a_key_is_asked_about_the_same_way_whatever_is_said_first(desk):
    longer(desk, spaceship_movement=[{"name": "v_new_thing", "label": "New thing", "defaults": {"kb": "f5+lalt"}}])
    for raw in ("kb1_lalt+f5", "kb1_f5+lalt"):
        got = desk.api.look("LIVE", *GEAR, raw)["ok"]
        assert [x["label"] for x in got["on"]] == ["New thing"] and got["clash"], raw


# ------------------------------------------------------------------ 7Hills Link's own keys

def bind(desk, key: str, *vks: int) -> None:
    parts = [{"kind": "key", "vk": v} for v in vks]
    desk.voice.p["bind"][key] = parts[0] | {"label": "x"} if len(parts) == 1 else {"kind": "combo", "parts": parts, "label": "x"}


def test_links_own_keys_stand_among_the_games(desk):
    before = desk.api.beat("LIVE", 0)["revision"]
    bind(desk, "comms:mute", 0x78)
    bind(desk, "command", 0xA2, 0x4B)
    bind(desk, "active:next", 0x05)
    assert desk.api.beat("LIVE", 0)["revision"] != before            # the page reads again when one is set
    got = {r["key"]: r for r in rows(desk, src="link") if r["prefix"] != "js"}
    assert {k: (r["device"], r["raw"], r["label"], r["face"]["word"]) for k, r in got.items()} == {
        "comms:mute": ("keyboard", "kb1_f9", "Mute comms", "Mute"), "command": ("keyboard", "kb1_lctrl+k", "Talk on Command", "Talk on Command"),
        "active:next": ("mouse", "mo1_mouse4", "Next channel", "Next channel")}
    assert all(r["face"]["at"] == ALL and r["group"] == bindlist.layout.OWN for r in got.values()) and got["command"]["face"]["held"] == "lctrl"
    # The ones on a joystick are where they were.
    assert {r["key"] for r in rows(desk, src="link", prefix="js")} == {"active:talk", "ai:talk"}


def test_a_combo_with_a_joystick_button_stands_with_the_joysticks(desk):
    joy = dict(desk.voice.p["bind"]["active:talk"])
    desk.voice.p["bind"]["command"] = {"kind": "combo", "parts": [{"kind": "key", "vk": 0xA2}, joy], "label": "x"}
    assert not [x for x in desk.voice.key_buttons() if x["key"] == "command"] and [x for x in desk.voice.joy_buttons() if x["key"] == "command"]


def test_links_own_key_is_held_against_what_the_player_set_but_not_against_the_games_own(desk):
    longer(desk)
    bind(desk, "comms:mute", 0x4E)              # N, where the game has the landing gear
    assert not row(desk, GEAR, "kb")["clash"] and not next(r for r in rows(desk, key="comms:mute"))["clash"]
    desk.api.change("LIVE", [{"do": "on", "map": LAND[0], "action": LAND[1], "input": "kb1_n"}], {})
    assert row(desk, LAND, "kb")["clash"] and next(r for r in rows(desk, key="comms:mute"))["clash"]


def test_windows_numbers_have_the_games_names():
    assert [keyfind.vk_name(v) for v in (0x4E, 0x35, 0x65, 0x78, 0xA3, 0xA5, 0x20, 0x02, 0x06)] == ["n", "5", "np_5", "f9", "rctrl", "ralt", "space", "mouse2", "mouse5"]
    # Asked for these, Windows answers with the number pad's place for them.
    assert [keyfind.vk_name(v) for v in (0x25, 0x26, 0x2E, 0x21)] == ["left", "up", "delete", "pgup"]


def test_a_key_the_game_has_no_name_for_is_left_out(desk, monkeypatch):
    bind(desk, "comms:mute", 0x78)
    monkeypatch.setattr(keyfind, "vk_name", lambda vk: None)
    assert desk.m.link_keys() == [] and not [r for r in rows(desk, src="link") if r["prefix"] != "js"]
    desk.m._link_keys = lambda: 1 / 0            # and nothing on the voice side stops the page
    assert desk.m.link_keys() == []


# ------------------------------------------------------------------ the search and the keys that are held (ui/bindfind.js)

HOLD = r"""
const F = require(process.argv[2]), out = {}
const go = (...codes) => codes.reduce((h, c) => F.hold(h, c), [])
out.altgr = [go('ControlLeft', 'AltRight'), go('AltRight', 'ControlLeft'), go('ControlLeft', 'AltLeft'), go('ShiftLeft', 'ShiftLeft', 'KeyN')]
out.before = [F.cap('lbracket'), F.cap('lalt+semicolon')]
F.signs({ lbracket: 'Å', semicolon: 'Ö', comma: ',' })
out.after = [F.cap('lbracket'), F.cap('lalt+semicolon'), F.cap('comma'), F.cap('n')]
const accept = F.make({ name: 'Accept', group: 'Notifications', keys: [F.cap('lbracket')] })
out.score = ['å', 'Å', 'accept', 'ö'].map(q => F.score(accept, F.split(q), q) > 0)
out.known = ['lbracket', 'n', 'np_5', 'oem_102', 'backslash'].map(F.known)
console.log(JSON.stringify(out))
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_altgr_is_the_games_right_alt_and_the_search_knows_the_members_letters(tmp_path):
    f = tmp_path / "hold.js"
    f.write_text(HOLD, encoding="utf-8")
    r = subprocess.run([NODE, str(f), str(UI / "bindfind.js")], capture_output=True, text=True, timeout=60, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-1500:]
    out = json.loads(r.stdout)
    # Windows says Left Ctrl along with AltGr. Ctrl pressed after it is meant.
    assert out["altgr"] == [["ralt"], ["ralt", "lctrl"], ["lctrl", "lalt"], ["lshift"]]
    assert out["before"][0] != "Å" and out["after"] == ["Å", "Left Alt + Ö", ",", "N"] and out["score"] == [True, True, True, False]
    assert out["known"][0] is True and out["known"][3:] == [False, False]


# ------------------------------------------------------------------ the page

def test_the_keyboard_is_a_view_of_its_own_beside_the_joysticks():
    html = page()
    assert '<script src="keyboard.js"></script>' in html and "const PAGES = ['one', 'keys', 'mine', 'new', 'all']" in html
    tabs = re.findall(r"<button type=\"button\" id=\"seg\w+\" onclick=\"openPage\('(\w+)'\)\">([^<]+)", html)
    assert [t for t, _ in tabs] == ["one", "keys", "mine"] and [w for _, w in tabs] == ["Joysticks", "Keyboard, mouse", "My bindings"]
    # The places on the page are the ones Link sorts by.
    assert re.findall(r"\['(\w+)', '[^']*(?:\\'[^']*)*', 'i?o?n? ", html[html.index("const PLACE = ["):html.index("const MODE = {")]) == ALL
    modes = set(re.findall(r"(\w+): '\w+ mode'", html[html.index("const MODE = {"):html.index("const MODES = [")]))
    assert modes == {v for v in press.OPERATOR.values() if v}


def test_the_self_test_on_windows_asks_for_what_is_there():
    ids = set(re.findall(r'\bid="([\w-]+)"', page()))
    assert set(re.findall(r"getElementById\('(\w+)'\)", bindwin._KEYS)) <= ids and set(re.findall(r"#(\w+) ", bindwin._KEYS)) <= ids
