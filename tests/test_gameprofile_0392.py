"""0.39.2: the game's own telemetry settings from the player's profile (gameprofile.py)."""

import os

from sevenhills_link import gameprofile

XML = '''<Attributes Version="1">
 <Attr name="AudioMasterVolume" value="0.8"/>
 <Attr name="GameTelemetryDebugInfo" value="0"/>
 <Attr name="GameTelemetryEnabled" value="1"/>
 <Attr name="GameTelemetryPassphrase" value="pilot-vanguard &amp; co"/>
 <Attr name="GameTelemetryTriggerActions" value="1"/>
</Attributes>'''


def put(root, client, xml, mtime, user="USER", prof="Profiles"):
    d = root / user / "Client" / client / prof / "default"
    d.mkdir(parents=True)
    f = d / "attributes.xml"
    f.write_text(xml, encoding="utf-8")
    os.utime(f, (mtime, mtime))
    return f


def test_the_four_rows_are_read():
    got = gameprofile.parse(XML)
    assert got == {"passphrase": "pilot-vanguard & co", "telemetry": True, "debug": False, "actions": True}


def test_missing_empty_or_unusable_passphrase_is_none():
    assert gameprofile.parse("")["passphrase"] is None
    assert gameprofile.parse('<Attr name="GameTelemetryPassphrase" value="  "/>')["passphrase"] is None
    assert gameprofile.parse('<Attr name="GameTelemetryPassphrase"/>')["passphrase"] is None
    assert gameprofile.parse('<Attr name="GameTelemetryPassphrase" value="pilot-vänguard"/>')["passphrase"] is None
    assert gameprofile.parse('<Attr name="GameTelemetryPassphrase" value="%s"/>' % ("a" * 129))["passphrase"] is None
    assert gameprofile.parse('<Attr name="GameTelemetryPassphrase" value="%s"/>' % ("a" * 128))["passphrase"] == "a" * 128
    flags = gameprofile.parse('<Attr name="Other" value="1"/>')
    assert flags["telemetry"] is None and flags["debug"] is None and flags["actions"] is None


def test_the_newest_profile_counts_whatever_the_letter_case(tmp_path):
    put(tmp_path, "0", XML.replace("pilot-vanguard &amp; co", "old-one"), 1000)
    put(tmp_path, "1", XML, 2000)
    assert gameprofile.read(tmp_path)["passphrase"] == "pilot-vanguard & co"
    lower = tmp_path / "lower"
    put(lower, "0", XML, 1000, user="user", prof="profiles")
    assert gameprofile.read(lower)["telemetry"] is True
    assert gameprofile.read(tmp_path / "nothing-here") is None and gameprofile.profile_files(tmp_path / "nothing-here") == []
