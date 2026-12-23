"""The settings backup goes to 7Net without the passphrase to the game's telemetry (0.47.1).

user.cfg and attributes.xml both hold it, and until 0.47.0 the backup was sent as it was.
"""

import gzip
import json
import types

import pytest

from sevenhills_link import detect, gamecfg, gameprofile
from sevenhills_link.game import backup, gamefiles, ops, private, writer
from sevenhills_link.game.manager import GameSettings
from sevenhills_link.game.store import Store, content_hash, decode
from gamefix import game, home  # noqa: F401 - fixtures

CFG_SECRET = "7hl0123456789abcdef"
GAME_SECRET = "pilot-vanguard-ember"
ATTR, VR, CFG = gamefiles.ATTRIBUTES, gamefiles.ATTRIBUTES_VR, gamefiles.USER_CFG


def row(value: str) -> str:
    return f' <Attr name="GameTelemetryPassphrase" value="{value}"/>\n'


def put_row(path, value: str) -> None:
    path.write_text(path.read_text().replace(' <Attr name="Height"', row(value) + ' <Attr name="Height"', 1))


@pytest.fixture
def pc(home, game):
    """LIVE as it is on a member's PC: Link's passphrase in user.cfg, the game's own in its profile."""
    live = game["LIVE"]
    assert gamecfg.set_passphrase(live / CFG, CFG_SECRET)
    put_row(live / ATTR, GAME_SECRET)
    (live / VR).write_text((live / ATTR).read_text())
    assert gamecfg.passphrase_in(live / CFG) == CFG_SECRET
    assert gameprofile.parse((live / ATTR).read_text())["passphrase"] == GAME_SECRET
    return game


class Api:
    """Stands in for api.py: keeps what would have gone to 7Net."""

    class ApiError(Exception):
        status, message = 0, ""

    def __init__(self) -> None:
        self.sent: list[tuple[dict, bytes]] = []

    def upload_backup(self, token, meta, blob):
        self.sent.append((dict(meta), blob))
        return {"id": meta["id"]}


def engine(game, api) -> GameSettings:
    prefs = types.SimpleNamespace(get=lambda k, d=None: {"game_cloud": True, "game_backup": True}.get(k, d))
    return GameSettings(token=lambda: "7hl_test", installs=lambda: detect.channels_in(game["root"]), prefs=prefs,
                        on_refused=lambda e: None, owner=lambda: None, telemetry_ok=lambda ch: None,
                        base="http://127.0.0.1:1", user_agent="test", api_module=api)


def test_nothing_sent_to_7net_holds_the_passphrase(pc):
    api = Api()
    m = engine(pc, api)
    live = pc["LIVE"]
    on_disk = gamefiles.read_channel(live)
    m.backup("LIVE")
    m._sync()

    (meta, blob), = api.sent
    text = gzip.decompress(blob).decode()
    inner, files = decode(blob)
    everything = text.encode() + b"".join(files.values()) + json.dumps(meta).encode()
    for secret in (CFG_SECRET, GAME_SECRET):
        assert secret.encode() not in everything
    # 7Net recomputes the hash and refuses a backup whose files do not match it.
    assert inner["content_hash"] == meta["content_hash"] == content_hash(files)
    assert inner["id"] == meta["id"]

    # Everything else is sent as it is, and neither the game's files nor the backup here changed.
    assert set(files) == set(on_disk)
    assert files[ATTR] == on_disk[ATTR].replace(row(GAME_SECRET).encode(), b"")
    assert files[CFG] == on_disk[CFG].replace(f"{gamecfg.PASS_KEY} = {CFG_SECRET}\n".encode(), b"")
    assert files[gamefiles.ACTIONMAPS] == on_disk[gamefiles.ACTIONMAPS]
    assert gamefiles.read_channel(live) == on_disk
    assert m.store.files(meta["id"]) == on_disk
    assert not m.store.pending_upload()


def test_backups_from_before_are_cleaned_when_they_are_sent(pc):
    """Made while Send backups was off, or by 7Bind: they wait on the PC with the passphrase in them."""
    s = Store()
    old = backup.backup_channel(s, "LIVE", pc["LIVE"])["backup"]
    assert GAME_SECRET.encode() in s.files(old["id"])[ATTR]
    api = Api()
    engine(pc, api)._sync()
    (_meta, blob), = api.sent
    assert not any(x.encode() in f for f in decode(blob)[1].values() for x in (CFG_SECRET, GAME_SECRET))


def test_a_backup_without_a_passphrase_is_sent_byte_for_byte(home, game):
    s = Store()
    b = backup.backup_channel(s, "PTU", game["PTU"])["backup"]
    meta, blob = s.for_upload(b["id"])
    assert blob == s.blob(b["id"]) and meta["content_hash"] == b["content_hash"]


@pytest.mark.parametrize("tag", [
    '<Attr name="GameTelemetryPassphrase" value="SECRET"/>',
    '<Attr value="SECRET" name="GameTelemetryPassphrase"/>',
    "<Attr name='GameTelemetryPassphrase' value='SECRET'/>",
    '<attr NAME = "gametelemetrypassphrase"  value = "SECRET" />',
    '<Attr name="GameTelemetryPassphrase" value="a > b SECRET"/>',
    '<Attr\n   name="GameTelemetryPassphrase"\n   value="SECRET"/>',
    '<Attr name="GameTelemetryPassphrase" value="SECRET"></Attr>',
    '<Setting id="GameTelemetryPassphrase">SECRET</Setting>',      # not how the game writes it today
])
@pytest.mark.parametrize("nl", ["\n", "\r\n"])
def test_the_row_goes_however_it_is_written(tag, nl):
    before, after = ' <Attr name="FOV" value="90"/>', ' <Attr name="Height" value="1440"/>'
    xml = nl.join(['<Attributes Version="35">', before, " " + tag.replace("\n", nl), after, "</Attributes>", ""])
    out = private.without(ATTR, xml.encode()).decode()
    assert "SECRET" not in out and "passphrase" not in out.lower()
    assert before in out and after in out and "</Attributes>" in out


def test_a_profile_on_one_line_loses_only_the_row():
    xml = b'<Attributes><Attr name="A" value="1"/><Attr name="GameTelemetryPassphrase" value="SECRET"/><Attr name="Z" value="2"/></Attributes>'
    assert private.without(ATTR, xml) == b'<Attributes><Attr name="A" value="1"/><Attr name="Z" value="2"/></Attributes>'


@pytest.mark.parametrize("line", [
    "server.game.telemetry.passphrase = SECRET",
    "server.game.telemetry.passphrase=SECRET",
    'Server.Game.Telemetry.Passphrase "SECRET"',
    "  -- server.game.telemetry.passphrase = SECRET",
    "; old: server.game.telemetry.passphrase = SECRET",
])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_the_line_goes_from_user_cfg_also_commented_out(line, encoding):
    cfg = f"r_displayinfo = 3\r\n{line}\r\nserver.game.telemetry.enabled = 1\r\n"
    out = private.without(CFG, cfg.encode(encoding)).decode(encoding)
    assert "SECRET" not in out
    assert "r_displayinfo = 3" in out and "server.game.telemetry.enabled = 1" in out


def restore(s: Store, game, source: dict, target: str) -> bytes:
    installs = detect.channels_in(game["root"])
    inst = next(i for i in installs if i.channel == target)
    plan = ops.make_plan("restore", "x", "LIVE", source, inst, installs, ["settings", "user_cfg"])
    ops.execute(plan, s, writer.confirm("RESTORE", target))
    return (game[target] / ATTR).read_bytes()


def test_restore_keeps_the_passphrase_the_game_has_now(pc):
    s = Store()
    b = backup.backup_channel(s, "LIVE", pc["LIVE"])["backup"]
    live = pc["LIVE"] / ATTR
    live.write_text(live.read_text().replace(GAME_SECRET, "a-newer-one").replace('"FOV" value="83.9863"', '"FOV" value="90"'))
    now = live.read_bytes()

    # From the backup on this PC, which has the old one, and from 7Net's copy, which has none.
    for source in (s.files(b["id"]), decode(s.for_upload(b["id"])[1])[1]):
        live.write_bytes(now)
        out = restore(s, pc, source, "LIVE")
        assert gameprofile.parse(out.decode())["passphrase"] == "a-newer-one"
        assert out.count(b"GameTelemetryPassphrase") == 1 and GAME_SECRET.encode() not in out
        assert b'"FOV" value="83.9863"' in out                      # the setting itself did come back
        assert backup.attributes(out)["Height"] == backup.attributes(now)["Height"]
        assert gamecfg.passphrase_in(pc["LIVE"] / CFG) == CFG_SECRET


def test_a_channel_without_a_passphrase_gets_none_from_a_backup(pc):
    s = Store()
    b = backup.backup_channel(s, "LIVE", pc["LIVE"])["backup"]
    out = restore(s, pc, s.files(b["id"]), "PTU")
    assert b"Passphrase" not in out and backup.attributes(out)["FOV"] == "83.9863"
    assert gamecfg.passphrase_in(pc["PTU"] / CFG) is None


def test_keep_own_leaves_a_profile_without_one_as_it_is():
    a, b = b'<Attributes>\n <Attr name="A" value="1"/>\n</Attributes>\n', b'<Attributes>\n <Attr name="A" value="2"/>\n</Attributes>\n'
    assert private.keep_own(a, b) == a
    assert private.keep_own(a, b"") == a
    assert private.keep_own(b"not xml", row("x").encode()) == b"not xml"
