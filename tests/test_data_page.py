"""docs/your-data.md is the page members read to see what 7Hills Link sends, who sees it, and what they
choose (decided 2026-12-23). It says that it lists every kind of data, so these tests stop a version
that sends something the page does not say.

When one of them fails: write the new thing on the page first, in words a member understands, with who
sees it, for how long, and what you miss without it. Then add it here, with words from the page beside
it. Something that is no data of the member's goes in with "" and a reason.
"""

import ast
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from sevenhills_link import gamelog, outgoing, prefs
from sevenhills_link.outgoing import for_upload

ROOT = Path(__file__).parent.parent
SRC = ROOT / "src" / "sevenhills_link"
PAGE = (ROOT / "docs" / "your-data.md").read_text(encoding="utf-8")
HTML = PAGE[PAGE.index("<figure>"):PAGE.index("</figure>") + len("</figure>")]
TEXT = " ".join(re.sub(r"<[^>]+>", " ", HTML).split())


def on_page(words: str) -> bool:
    return words.lower() in TEXT.lower()


# ------------------------------------------------------------------ what is sent

# Every address on 7Net that is in Link's code, with the words on the page that cover what goes there.
ADDRESSES = {
    "/api/telemetry/ingest": "Ship, hull, shields, power, fuel, gear, doors, lights, warnings, weapons, speed, altitude and heading",
    "/api/telemetry/locations": "the game's own number for it",
    "/api/telemetry/link/start": "a random number for the installation",
    "/api/telemetry/link/poll": "one-time codes",
    "/api/telemetry/device/unlink": "one-time codes",
    "/api/telemetry/device/settings": "how much you share",
    "/api/link/gamelog": "Deaths, destroyed ships, who was aboard",
    "/api/link/kill": "that one event also goes at once",
    "/api/link/blackbox": "The last two minutes of your ship and body",
    "/api/link/blueprints": "The log's line for each blueprint you receive",
    "/api/bind/backups": "Key bindings, graphics, sound, control profiles and user.cfg",
    "/api/voice/comms": "the names of your microphone and headphones",
    "/api/voice/token": "Your microphone, while you hold a talk button",
    "/api/voice/groups": "your own voice groups",
    "/api/voice/me": "whom you mute or block",
    "/api/friends": "whom you mute or block",
    "/api/friends/groups": "What you write, to the people in that chat",
    "/api/friends/messages": "What you write, to the people in that chat",
    "/api/comms/messages": "What you write, to the people in that chat",
    "/api/presence": "Online, Do not disturb, Hidden or Offline",
    "/api/dispatch/answer": "Your answer when Org Command asks for help",
    "/api/telemetry/device/ship": "the ship keys on your Stream Deck",
    "/api/assistant/voice": "Microsoft turns your question into text",
    "/api/assistant/voice/ask": "Anthropic writes the answer",
    "/api/assistant/voice/history": "We keep the text for 90 days",
    "/api/assistant/voice/speak": "Anthropic writes the answer",       # a sentence of the answer, to be read aloud
    # Only fetched. The PC's key goes along, as with every call, and nothing else of the member's.
    "/api/comms": "", "/api/dispatch/asks": "", "/api/voice/nets": "", "/api/voice/people": "", "/api/voice/rooms": "", "/api/voice/names/audio": "",
    "/api/voice/comms/wait": "", "/api/telemetry/device/view": "", "/api/telemetry/device/timers": "",
    "/api/telemetry/device/callouts": "", "/api/telemetry/device/callouts/audio": "",
    "/api/telemetry/device/callouts/weapon": "",    # the class of a gun that broke, to fetch its spoken name
    "/api/voice/who": "",                           # asks who is behind the sealed names on a channel
    "/api/auth": "",                                # no call: a path the second window may open
    # Cockpit is signed in with this PC's key (0.48.0)
    "/api/telemetry/device/window": "one-time codes",
    "/api/telemetry/device/proof": "one-time codes",
    "/api/telemetry/device/proof/start": "one-time codes",
}


def addresses() -> dict[str, str]:
    found = {}
    for f in sorted(SRC.rglob("*")):
        if f.suffix in (".py", ".html", ".js"):
            for path in re.findall(r"""["'`](/api/[A-Za-z0-9_/\-]+)""", f.read_text(encoding="utf-8")):
                found.setdefault(path.rstrip("/"), f.relative_to(SRC).as_posix())
    return found


def test_everything_link_sends_to_7net_is_on_the_page():
    known = ADDRESSES
    new = {p: f for p, f in addresses().items() if p not in known}
    assert not new, f"Link sends to an address the page says nothing about: {new}. See the top of this file."
    gone = [p for p in ADDRESSES if p not in addresses()]
    assert not gone, f"Link no longer uses {gone}: is the page still right?"
    missing = {p: w for p, w in known.items() if w and not on_page(w)}
    assert not missing, f"These words are not on the page any more: {missing}"


# Hosts in Link's code. Only GitHub is contacted by Link itself; the rest open in the browser when pressed.
HOSTS = {"www.7hills.space": "7Net", "github.com": "GitHub then sees your IP address", "api.github.com": "GitHub then sees your IP address",
         "discord.gg": "", "www.youtube.com": "", "open.spotify.com": "", "music.apple.com": "", "robertsspaceindustries.com": ""}


def test_no_other_host_is_contacted():
    hosts = {h for f in SRC.rglob("*") if f.suffix in (".py", ".html", ".js", ".css")
             for h in re.findall(r"(?:https?|wss?)://([A-Za-z0-9.\-]+)", f.read_text(encoding="utf-8"))}
    hosts -= {"www.w3.org", "127.0.0.1", "localhost"}       # a namespace for drawings, and this PC
    assert hosts <= set(HOSTS), f"new host in Link's code: {hosts - set(HOSTS)}. See the top of this file."
    assert all(on_page(w) for w in HOSTS.values() if w)


# Every kind of line that leaves the game's log.
LOG_LINES = {
    b"<Join PU>": "the shard you join", b"<Vehicle Destroyed>": "destroyed ships", b"to unblock removal": "who was aboard",
    b"Port[Body_ItemPort]": "Deaths", b"CSCActorCorpseUtils": "Deaths", b"<[ActorState] Dead>": "Deaths", b"<FatalCollision>": "Deaths",
    b"CSCItemNavigation::": "jumps", b"<RequestLocationInventory>": "places", b"<EndMission>": "contracts",
    b"Added notification": "the game's notices on screen",
}


def test_every_kind_of_log_line_is_on_the_page():
    assert set(gamelog.MARKS) == set(LOG_LINES), "Link reads other lines from the log than the page says"
    row = TEXT[TEXT.index("Game log Deaths"):TEXT.index("Black box The last")]
    assert all(w.lower() in row.lower() for w in LOG_LINES.values())
    assert gamelog.BACKFILL_DAYS == 30 and "the last 30 days" in row


# ------------------------------------------------------------------ the fields, read from the code

def _find(file: str, name: str) -> ast.AST:
    body = ast.parse((SRC / file).read_text(encoding="utf-8")).body
    node = None
    for part in name.split("."):
        node = next((n for n in body if (isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == part)
                     or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == part for t in n.targets))), None)
        assert node is not None, f"{file} has no {name}: the page links to it"
        body = getattr(node, "body", [])
    return node


def _keys(node: ast.AST, target: str) -> set[str]:
    """The names a function gives to the parts of `target`: target = {"a": …} and target["a"] = …"""
    keys = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == target and isinstance(n.value, ast.Dict):
                    keys |= {k.value for k in n.value.keys if isinstance(k, ast.Constant)}
                if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id == target and isinstance(t.slice, ast.Constant):
                    keys.add(t.slice.value)
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == target and isinstance(n.value, ast.Dict):
            keys |= {k.value for k in n.value.keys if isinstance(k, ast.Constant)}
    return keys


# What goes with the place (Tracker.snapshot, and what core.run puts beside it).
PLACE = {
    "place_id": "The station, moon or planet you are at", "raw_id": "the game's own number for it", "shard": "your shard",
    "jurisdiction": "the jurisdiction", "armistice": "the jurisdiction", "transit": "where you are jumping", "event": "where you are jumping",
    "state": "whether you are landed, flying or on foot", "pos": "Latitude, longitude, height and heading", "space": "exact position",
    "ship": "Your ship", "server": "your game server with its players and FPS",
    "contract": "the contract you follow with its objectives", "loadout": "The item in each slot",
    "confidence": "", "source": "", "ship_src": "", "age_s": "",       # how sure, read from where, how old
}


def test_everything_that_goes_with_the_place_is_on_the_page():
    sent = _keys(_find("location.py", "Tracker.snapshot"), "out") | _keys(_find("core.py", "Core.run"), "loc")
    assert sent == set(PLACE), f"not on the page: {sent - set(PLACE)}; no longer sent: {set(PLACE) - sent}"
    assert all(on_page(w) for w in PLACE.values() if w)


def test_everything_in_the_live_status_is_on_the_page():
    assert _keys(_find("api.py", "ingest"), "body") == {"client_version", "frame", "events", "location", "tele"}
    assert on_page("Link's version") and on_page("When the game sends nothing, the reason why")

    frame = {"actor": {"state": {"uec_balance": 1, "player_name": "x", "crime_stat": 2, "tracked_contract": "x", "location": {}, "seat_name": "x"}}}
    def left(mode, place): return set(for_upload(frame, mode, place)["actor"]["state"])
    for mode in ("off", "online", "full"):
        for place in (True, False):
            assert not {"uec_balance", "player_name"} & left(mode, place)
            assert ("crime_stat" in left(mode, place)) == (mode == "full")
    assert on_page("With Ship and health also your crime stat and the contract you track") and on_page("Your aUEC balance")


# Every value of the ship and the body that is named in outgoing.py, with the word for it on the page.
# One that ends with a dot stands for all under it.
VALUES = {
    "actor.state.": "whether you walk, float or fly", "actor.state.seat_name": "Your seat", "actor.state.crew_role": "Your seat",
    "actor.state.operator_mode": "Your seat",                     # flying, scanning, mining: what the seat is set to
    "actor.state.crime_stat": "your crime stat", "actor.state.tracked_contract.": "the contract you track",
    "actor.state.location.": "Latitude, longitude, height and heading",       # the place in words, by the same two switches
    "actor.vitals.health.": "Health", "actor.vitals.oxygen.": "oxygen", "actor.vitals.hunger.": "hunger", "actor.vitals.thirst.": "thirst",
    "actor.vitals.body_temperature.": "body temperature", "actor.vitals.heart_rate": "pulse", "actor.vitals.intoxication_level": "intoxication",
    "actor.vitals.pressure": "the air around you", "actor.vitals.gravity": "the air around you", "actor.environment.": "the air around you",
    "vehicle.state.name": "Ship", "vehicle.state.class_name": "Ship", "vehicle.state.manufacturer": "Ship", "vehicle.state.type": "Ship",
    "vehicle.state.health": "hull", "vehicle.state.lights_enabled": "lights", "vehicle.state.doors.": "doors", "vehicle.state.shields.": "shields",
    "vehicle.state.power.": "power", "vehicle.state.annunciators.": "warnings", "vehicle.state.master_mode.": "Ship",
    "vehicle.state.quantum_travel.": "where you are jumping", "vehicle.state.flight.state.": "gear", "vehicle.state.flight.settings.": "Ship",
    "vehicle.state.flight.instruments.": "speed, altitude and heading", "vehicle.state.flight.instruments.hydrogen_fuel": "fuel",
    "vehicle.state.flight.instruments.quantum_fuel": "fuel", "weapons.": "weapons", "game.debug.": "The game's FPS and ping",
}


def _values(fields, path=""):
    if fields is True:
        yield path
    elif isinstance(fields, list):
        yield from _values(fields[0], path)
    else:
        for name, part in fields.items():
            yield from _values(part, f"{path}.{name}" if path else name)


def test_every_value_of_the_ship_and_the_body_is_on_the_page():
    sent = set(_values(outgoing.SENT)) | set(_values({"actor": {"state": outgoing.ON_FULL | outgoing.WITH_POSITION}}))
    new = {v for v in sent if v not in VALUES and not any(k.endswith(".") and v.startswith(k) for k in VALUES if k != "actor.state.")
           and v != "actor.state.locomotion"}
    assert not new, f"Link sends values the page says nothing about: {new}. See the top of this file."
    assert not [k for k in VALUES if not any(v == k or (k.endswith(".") and v.startswith(k)) for v in sent)], "no longer sent"
    assert not [w for w in VALUES.values() if not on_page(w)]
    # And what is not named does not go (tests/test_outgoing.py tries it everywhere in the frame).
    assert for_upload({"actor": {"state": {"seat_name": "x", "new": 1}}}, "full", True) == {"actor": {"state": {"seat_name": "x"}}}
    assert on_page("What a patch adds to the game's telemetry stays on your PC until it is written here")


def test_what_is_said_about_this_pc_is_all_that_is_sent():
    body = next(n for n in ast.walk(_find("api.py", "start_link")) if isinstance(n, ast.Dict))
    assert {k.value for k in body.keys} == {"device_name", "install_id"}
    agent = next(n for n in ast.parse((SRC / "api.py").read_text(encoding="utf-8")).body
                 if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "UA")
    assert ast.unparse(agent.value) == "f'7HillsLink/{__version__} ({platform.system()} {platform.release()})'"
    assert on_page("Its name, the Windows version, Link's version, a random number for the installation")


def test_what_is_said_about_comms_is_all_that_is_sent():
    ret = next(n for n in ast.walk(_find("voicenet.py", "VoiceNets.comms_payload")) if isinstance(n, ast.Return))
    assert {k.value for k in ret.value.keys} == {"on", "muted", "voices", "keys", "active", "nets", "sending", "devices", "log",
                                                "talk",          # 0.55.0: whether Talk from Live is on
                                                "vc"}            # 0.64.0: the talk key held for the VC channel
    vc = next(n for n in ast.walk(_find("voicenet.py", "VoiceNets.vc_word")) if isinstance(n, ast.Return))
    assert {k.value for k in vc.value.keys} == {"down", "mode", "n"}
    # The talk panel of Live › Chat, while it is open (0.55.0): the same channels, who may be talked to, and why not.
    body = ast.unparse(_find("commsrelay.py", "CommsRelay._body"))
    assert "('nets', 'event_all', 'sends', 'can_send', 'mic_error', 'refused', 'talkers', 'cycle')" in body
    assert on_page("Muted or not, the volume, your channels and who talks on them, your talk keys, whether the talk key is held for your VC channel and how you talk there")


# ------------------------------------------------------------------ the choices

def _row(name: str) -> str:
    m = re.search(r'<th scope="row"><strong>' + re.escape(name) + r"</strong>(.*?)</tr>", HTML, re.S)
    assert m, f"no row for {name}"
    return m.group(1)


@pytest.mark.parametrize("row, keys, on", [
    ("Exact position", ["exact_position"], True), ("Game log", ["gamelog"], True), ("Black box", ["blackbox"], True),
    ("Settings backup", ["game_backup", "game_cloud"], True), ("Blueprints", ["blueprints"], False),
])
def test_the_page_says_how_each_switch_starts(row, keys, on):
    assert [prefs.DEFAULTS[k] for k in keys] == [on] * len(keys)
    assert ("Starts on" if on else "Starts off") in _row(row)


# ------------------------------------------------------------------ the links and the markup

LINKS = re.findall(r'href="\.\./src/sevenhills_link/([\w/]+\.py)#([\w.]+)"', HTML)


@pytest.mark.parametrize("file, anchor", LINKS, ids=lambda v: v)
def test_each_code_link_leads_to_code(file, anchor):
    lines = [_find(file, name).lineno for name in anchor.split("..")]
    assert lines == sorted(lines) and len(lines) <= 2


def test_every_kind_of_data_links_to_its_code():
    assert len(LINKS) >= 15
    assert len(re.findall(r'href="\.\./', HTML)) == len(LINKS), "a link to a file here that 7Net cannot turn into lines"
    for name in re.findall(r'<th scope="row"><strong>(.*?)</strong>', HTML):
        assert "../src/" in _row(name), f"{name} has no link to its code"


class _Reader(HTMLParser):
    VOID = {"br"}

    def __init__(self) -> None:
        super().__init__()
        self.open, self.tags, self.ids, self.to = [], set(), [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.add(tag)
        assert set(a) <= {"class", "id", "href", "scope"}, f"<{tag}> has {set(a)}: the looks are 7Net's"
        if "id" in a:
            self.ids.append(a["id"])
        if a.get("href", "").startswith("#"):
            self.to.append(a["href"][1:])
        if tag not in self.VOID:
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open and self.open.pop() == tag, f"</{tag}> closes something else"


def test_the_markup_is_what_7nets_wiki_lets_through():
    r = _Reader()
    r.feed(HTML)
    assert r.open == [] and len(r.ids) == len(set(r.ids)) and set(r.to) <= set(r.ids)
    assert r.tags <= {"figure", "p", "a", "strong", "em", "span", "ul", "ol", "li", "h2", "h3", "div", "table", "thead",
                      "tbody", "tr", "th", "td", "pre", "code"}
    assert HTML.count("</figure>") == 1 and PAGE.startswith("# ")
