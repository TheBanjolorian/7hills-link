"""The tray's status lamp and words (0.32.1)."""

from sevenhills_link.tray import LAMP_RGB, icon_image, tray_status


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
