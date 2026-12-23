"""The tray's status lamp and words (0.32.1), and Cockpit in its menu (0.48.0)."""

import sys
from types import SimpleNamespace

from sevenhills_link.tray import LAMP_RGB, Tray, icon_image, tray_status


def test_not_linked_has_no_lamp():
    assert tray_status("auto", None, False, False, False) == (None, "", False)


def test_hidden_offline_and_dnd_say_so_and_offer_the_way_back():
    assert tray_status("hidden", None, True, True, True) == ("hidden", "You are Hidden", True)
    assert tray_status("offline", None, True, False, False) == ("offline", "You are Offline", True)
    lamp, words, not_online = tray_status("dnd", None, True, True, True)
    assert lamp == "dnd" and words == "Do not disturb" and not_online is True


def test_dnd_shows_until_when():
    lamp, words, _ = tray_status("dnd", "2026-12-14T22:00:00Z", True, False, False)
    assert lamp == "dnd" and words.startswith("Do not disturb until ") and len(words.split("until ")[1]) == 5


def test_online_is_green_in_voice_and_red_without():
    assert tray_status("auto", None, True, True, True) == ("voice", "In voice", False)
    assert tray_status("auto", None, True, True, False) == ("online", "Online, no voice", False)
    assert tray_status(None, None, True, False, False) == ("online", "Online, no voice", False)


def test_the_lamp_sits_in_the_corner_of_the_seven():
    plain = icon_image(64)
    for lamp in LAMP_RGB:
        img = icon_image(64, lamp=lamp)
        corner = img.getpixel((52, 52))
        assert corner[:3] == LAMP_RGB[lamp][:3] or lamp == "dnd", lamp
        assert plain.getpixel((52, 52)) != corner
    # Do not disturb has the white bar across its middle.
    dnd = icon_image(64, lamp="dnd")
    assert dnd.getpixel((50, 50))[:3] == (255, 255, 255)


class Menu(list):
    SEPARATOR = "-"

    def __init__(self, *items):
        super().__init__(items)


def fake_pystray(monkeypatch):
    """pystray without a screen: the menu as it was given, and how often it was drawn anew."""
    def item(text, action, checked=None, visible=True, enabled=True, default=False):
        return SimpleNamespace(text=text, press=action, ticked=lambda: checked(None) if checked else None,
                               shown=lambda: visible(None) if callable(visible) else visible, default=default)
    icon = SimpleNamespace(drawn=0)

    def make(name, image, title, menu):
        icon.menu, icon.title = menu, title
        icon.update_menu = lambda: setattr(icon, "drawn", icon.drawn + 1)
        return icon
    monkeypatch.setitem(sys.modules, "pystray", SimpleNamespace(MenuItem=item, Menu=Menu, Icon=make))
    return icon


def test_cockpit_is_right_under_open_link_with_a_tick(monkeypatch):
    icon = fake_pystray(monkeypatch)
    state, pressed = {"up": True, "may": True}, []
    nothing = lambda: None  # noqa: E731
    tray = Tray(nothing, nothing, nothing, nothing, lambda: False, on_go_online=nothing, on_voice=nothing,
                extra=[("Mute callouts", lambda: pressed.append("callouts"), lambda: False), ("Hear the whole ship", lambda: pressed.append("ship"), lambda: False)],
                cockpit=("Cockpit", lambda: pressed.append("cockpit"), lambda: state["up"], lambda: state["may"]))
    names = [getattr(i, "text", i) for i in icon.menu]
    at = names.index("Open 7Hills Link")
    assert names[at + 1:at + 3] == ["Cockpit", "Open my dashboard"] and icon.menu[at].default is True
    item = icon.menu[at + 1]
    assert item.ticked() is True and item.shown() is True
    item.press(None, None)
    assert pressed == ["cockpit"]                     # its own, not one of the ticks further down (the build saw that)
    for i in icon.menu[at + 3:]:
        if getattr(i, "text", None) in ("Mute callouts", "Hear the whole ship"):
            i.press(None, None)
    assert pressed == ["cockpit", "callouts", "ship"]
    state.update(up=False, may=False)                 # hidden; not linked, or not open to the member's rank
    assert item.ticked() is False and item.shown() is False
    # Windows draws the tick when it is told to, so a change of it alone draws the menu anew, once.
    tray.refresh("online", "Online", False, False, True, (True, True))
    n = icon.drawn
    tray.refresh("online", "Online", False, False, True, (True, True))
    assert icon.drawn == n
    tray.refresh("online", "Online", False, False, True, (False, True))
    assert icon.drawn == n + 1
