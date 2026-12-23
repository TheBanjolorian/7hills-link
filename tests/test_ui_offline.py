"""The window's pages load nothing from another host (0.47.1).

Until 0.47.0 the window fetched its fonts from Google at every start, so Google saw the member's
IP address. Every page, style sheet and script under ui/ is checked, so a new window cannot bring
that back. Text such as an address in a sentence, or a namespace for drawings, is no load.
"""

import re
from pathlib import Path

import pytest

UI = Path(__file__).parent.parent / "src" / "sevenhills_link" / "ui"
PAGES = sorted(p for p in UI.rglob("*") if p.suffix in (".html", ".css", ".js"))

LOADS = [
    re.compile(r"""<(?:link|script|img|iframe|audio|video|source|embed|object|base)\b[^>]*?\b(?:href|src|data)\s*=\s*["']?\s*((?:https?:)?//[^"'\s>]+)""", re.I),
    re.compile(r"""url\(\s*["']?\s*((?:https?:)?//[^"')\s]+)""", re.I),
    re.compile(r"""@import\s+["']\s*((?:https?:)?//[^"']+)""", re.I),
    re.compile(r"""\b(?:fetch|importScripts|import|EventSource|WebSocket|sendBeacon)\s*\(\s*["'`]\s*((?:(?:https?|wss?):)?//[^"'`]+)""", re.I),
    re.compile(r"""\.(?:src|href)\s*=\s*["'`]\s*((?:https?:)?//[^"'`]+)""", re.I),
]


def outside(text: str) -> list[str]:
    return [m for rx in LOADS for m in rx.findall(text)]


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.relative_to(UI).as_posix())
def test_a_page_loads_nothing_from_another_host(page):
    assert outside(page.read_text(encoding="utf-8")) == []


def test_the_check_sees_what_it_should():
    assert outside('<link href="https://fonts.googleapis.com/css2?family=Barlow" rel="stylesheet">')
    assert outside('<link rel="preconnect" href="https://fonts.googleapis.com">')
    assert outside("<script src='//cdn.example.com/x.js'></script>")
    assert outside("body { background: url(https://example.com/x.png) }")
    assert outside("img.src = 'https://example.com/x.png'") and outside('fetch("https://example.com")')
    assert not outside('<link href="fonts/fonts.css" rel="stylesheet"><script src="joysticks.js"></script>')
    assert not outside("document.createElementNS('http://www.w3.org/2000/svg', 'path')")


def test_every_font_file_is_there_and_its_licence_with_it():
    css = (UI / "fonts" / "fonts.css").read_text(encoding="utf-8")
    files = re.findall(r"url\(([^)]+)\)", css)
    assert len(files) == 14 and len(set(files)) == 14
    for f in files:
        assert (UI / "fonts" / f).read_bytes()[:4] == b"wOF2"
    assert {p.name for p in (UI / "fonts").glob("*.woff2")} == set(files)
    for name in ("OFL-Barlow.txt", "OFL-JetBrainsMono.txt"):
        assert "SIL OPEN FONT LICENSE" in (UI / "fonts" / name).read_text(encoding="utf-8")


def test_the_weights_the_window_uses_are_in_the_app():
    css = (UI / "fonts" / "fonts.css").read_text(encoding="utf-8")
    have = set(re.findall(r"font-family: '([^']+)'; font-style: normal; font-weight: (\d+)", css))
    assert have == {("Barlow", "400"), ("Barlow", "500"), ("Barlow", "600"), ("Barlow Condensed", "500"),
                    ("Barlow Condensed", "600"), ("Barlow Condensed", "700"), ("JetBrains Mono", "500")}
    assert 'href="fonts/fonts.css"' in (UI / "index.html").read_text(encoding="utf-8")
