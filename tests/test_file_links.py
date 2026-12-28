"""No download links to packed or executable files outside GitHub (from 28 December 2026).

GitHub closed the account over such a link in this repository, and the repository is what every
member's Link updates itself from. So the build stops when a tracked file links to a zip, an exe, an
installer, an iCUE widget or a Stream Deck plugin on any other host. The widget's own download link is
stopped on GitHub too: an .icuewidget is a zip, and the "Get the widget" button opens 7Net's /apps.

It reads the files in the repository. Release notes written by hand, pull requests, comments and the
repository's description are not files here, so the same rule has to be kept there by people.
"""

import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

from sevenhills_link import app

ROOT = Path(__file__).resolve().parents[1]
PACKED = re.compile(
    r"\.(zip|7z|rar|tar|gz|tgz|bz2|xz|exe|msi|msix|appx|dmg|pkg|iso|jar|apk|scr|icuewidget|streamdeckplugin|streamdeckprofile)(?![\w-])", re.I)
URL = re.compile(r"https?://[^\s\"'`<>\\]+", re.I)


def on_github(host: str) -> bool:
    return host == "github.com" or host.endswith((".github.com", ".githubusercontent.com"))


def made_up(host: str) -> bool:
    """Names that nobody can own (RFC 2606), which the tests of the updater use."""
    return host.endswith((".example", ".invalid", ".test")) or host in ("localhost", "127.0.0.1")


def why_not(url: str) -> str | None:
    """What is wrong with this address, or None."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        parts, host = None, ""
    # What stands after the host: an ending there, also in "?file=x.zip", is a file to download.
    rest = unquote(parts.path + "?" + parts.query + "#" + parts.fragment if parts else url)
    found = PACKED.search(rest)
    if not found or made_up(host):
        return None
    if found.group(1).lower() == "icuewidget":
        return "links to the iCUE widget file; link to https://www.7hills.space/apps instead"
    return None if on_github(host) else "links to a packed or executable file outside GitHub"


def tracked() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [ROOT / name for name in out.decode("utf-8").split("\0") if name]


def test_no_file_links_to_other_hosts():
    files = [p for p in tracked() if p.is_file()]
    assert len(files) > 100, "git listed too few files, so nothing was checked"
    bad = []
    for path in files:
        data = path.read_bytes()
        if b"\0" in data:
            continue    # a picture or a font
        for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            for url in URL.findall(line):
                if (why := why_not(url)):
                    bad.append(f"{path.relative_to(ROOT)}:{number} {why}: {url}")
    assert not bad, "\n".join(bad)


def test_the_apps_own_links():
    """The same for the addresses the buttons open, which the code may put together from parts."""
    assert {key: why for key, url in app.LINKS.items() if (why := why_not(url))} == {}
    assert app.LINKS["icue_widget"] == "https://www.7hills.space/apps"


# Put together here, so that this file does not hold the links it stops.
@pytest.mark.parametrize("host, path, ok", [
    ("www.7hills.space", "/files/7HillsLink.zip", False),
    ("www.7hills.space", "/files/7HillsLink.EXE", False),
    ("www.7hills.space", "/get?file=setup.msi&v=1", False),
    ("cdn.discordapp.com", "/a/b/link%2Ezip?ex=1", False),
    ("example.com", "/space.7hills.deck.streamDeckPlugin).", False),
    ("github.com.evil.com", "/7HillsLink.exe", False),
    ("notgithub.com", "/7HillsLink.exe", False),
    ("github.com", "/TheBanjolorian/7hills-link/releases/latest/download/7HillsLink.icuewidget", False),
    ("www.7hills.space", "/7HillsLink.icuewidget", False),
    ("github.com", "/TheBanjolorian/7hills-link/releases/latest/download/7HillsLink.exe", True),
    ("github.com", "/TheBanjolorian/7hills-deck/releases/latest/download/space.7hills.deck.streamDeckPlugin", True),
    ("evil.example", "/7HillsLink.exe", True),
    ("www.7hills.space", "/apps", True),
    ("www.7hills.space", "/wiki/zip-files", True),
])
def test_the_rule_itself(host, path, ok):
    assert (why_not("https://" + host + path) is None) is ok
