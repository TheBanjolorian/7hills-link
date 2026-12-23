"""Tray icon: a gold "7". Minimizing or closing the window hides it to the tray.

0.32.1: the 7 carries the status lamp in its corner (green in voice, red without voice, red with a
white bar on Do not disturb, grey for Hidden and Offline), the hover text says it in words, and
the menu starts with the status, "Go online" while not Online, and Join or Leave voice.

Uses pystray (Windows notification area). If pystray or Pillow is missing,
the client runs without a tray icon and minimizes as usual.
"""

from __future__ import annotations

from typing import Callable

GOLD = (240, 180, 67, 255)

# The status lamp's colours (the same as the window and 7Net). None: no lamp (not linked yet).
LAMP_RGB = {
    "voice": (74, 222, 128, 255), "online": (242, 85, 90, 255), "dnd": (242, 85, 90, 255),
    "hidden": (139, 152, 165, 255), "offline": (75, 88, 102, 255),
}


# The 7Hills "7" (same shape as the 7Net app icon), on a 512 grid.
LOGO = [(65, 91), (446, 91), (256, 421), (214, 349), (325, 157), (103, 157)]


def tray_status(me_status: str | None, me_until: str | None, linked: bool, voice_on: bool,
                voice_running: bool) -> tuple[str | None, str, bool]:
    """(lamp, words, not Online) for the tray (0.32.1), by the same rule as the window's lamp."""
    if not linked:
        return None, "", False
    st = me_status or "auto"
    if st == "hidden":
        return "hidden", "You are Hidden", True
    if st == "offline":
        return "offline", "You are Offline", True
    if st == "dnd":
        until = ""
        if me_until:
            try:
                from datetime import datetime
                until = " until " + datetime.fromisoformat(me_until.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
            except ValueError:
                until = ""
        return "dnd", "Do not disturb" + until, True
    if voice_on and voice_running:
        return "voice", "In voice", False
    return "online", "Online, no voice", False


def icon_image(size: int = 64, lamp: str | None = None):
    from PIL import Image, ImageDraw

    big = size * 4   # draw large and scale down for smooth edges
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Stretch the shape to fill the icon: its bounding box is x 65..446, y 91..421.
    x0, x1, y0, y1 = 65, 446, 91, 421
    scale = big * 0.96 / max(x1 - x0, y1 - y0)
    ox = (big - (x1 - x0) * scale) / 2
    oy = (big - (y1 - y0) * scale) / 2
    d.polygon([(ox + (x - x0) * scale, oy + (y - y0) * scale) for x, y in LOGO], fill=GOLD)
    if lamp in LAMP_RGB:
        # The lamp in the bottom-right corner, with a dark ring so it reads on any taskbar.
        r = big * 0.22
        cx, cy = big - r - big * 0.02, big - r - big * 0.02
        ring = big * 0.05
        d.ellipse([cx - r - ring, cy - r - ring, cx + r + ring, cy + r + ring], fill=(16, 16, 16, 255))
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=LAMP_RGB[lamp])
        if lamp == "dnd":
            h = big * 0.045
            d.rectangle([cx - r * 0.6, cy - h, cx + r * 0.6, cy + h], fill=(255, 255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


class Tray:
    def __init__(self, on_open: Callable[[], None], on_dashboard: Callable[[], None], on_quit: Callable[[], None],
                 on_mute: Callable[[], None] | None = None, is_muted: Callable[[], bool] | None = None,
                 extra: list[tuple[str, Callable[[], None], Callable[[], bool]]] | None = None,
                 on_go_online: Callable[[], None] | None = None, on_voice: Callable[[], None] | None = None,
                 cockpit: tuple[str, Callable[[], None], Callable[[], bool], Callable[[], bool]] | None = None) -> None:
        self.icon = None
        # What the lamp and the status items show now; set by refresh().
        self._state: dict = {"lamp": None, "label": "", "not_online": False, "voice_on": False, "linked": False}
        try:
            import pystray

            st = lambda: self._state  # noqa: E731
            items = []
            # The status and the way back (0.32.1): only once Link knows it (linked).
            items.append(pystray.MenuItem(lambda _i: st()["label"] or "7Hills Link", None, enabled=False,
                                          visible=lambda _i: bool(st()["linked"] and st()["label"])))
            if on_go_online:
                items.append(pystray.MenuItem(lambda _i: "End Do not disturb" if st()["lamp"] == "dnd" else "Go online",
                                              lambda *_: on_go_online(), visible=lambda _i: bool(st()["linked"] and st()["not_online"])))
            if on_voice:
                items.append(pystray.MenuItem(lambda _i: "Leave voice" if st()["voice_on"] else "Join voice",
                                              lambda *_: on_voice(), visible=lambda _i: bool(st()["linked"])))
            if on_go_online or on_voice:
                items.append(pystray.Menu.SEPARATOR)
            items.append(pystray.MenuItem("Open 7Hills Link", lambda *_: on_open(), default=True))
            # Link's second window right under it (0.48.0): (label, toggle, is it up, may it be opened).
            if cockpit:
                # Names of its own: the lambdas look them up when the item is pressed, after the loop below.
                name, flip, up, may = cockpit
                items.append(pystray.MenuItem(name, lambda *_: flip(), checked=lambda _i: bool(up()), visible=lambda _i: bool(may())))
            items.append(pystray.MenuItem("Open my dashboard", lambda *_: on_dashboard()))
            if on_mute and is_muted:
                items.append(pystray.MenuItem("Mute comms", lambda *_: on_mute(), checked=lambda _item: is_muted()))
            # More ticked items: (label, toggle, is it ticked), e.g. the voice callouts.
            for label, toggle, ticked in extra or []:
                items.append(pystray.MenuItem(label, (lambda t: lambda *_: t())(toggle), checked=(lambda c: lambda _item: bool(c()))(ticked)))
            menu = pystray.Menu(
                *items,
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", lambda *_: on_quit()),
            )
            self.icon = pystray.Icon("7HillsLink", icon_image(), "7Hills Link", menu)
        except Exception:
            self.icon = None

    @property
    def available(self) -> bool:
        return self.icon is not None

    def refresh(self, lamp: str | None, label: str, not_online: bool, voice_on: bool, linked: bool,
                cockpit: tuple[bool, bool] = (False, False)) -> None:
        """New status for the lamp on the 7, the hover text and the status items. Redraws only on a change.
        cockpit: (is it up, may it be opened); Windows draws the menu's ticks when it is told to, not
        when the menu opens."""
        new = {"lamp": lamp, "label": label, "not_online": bool(not_online), "voice_on": bool(voice_on), "linked": bool(linked),
               "cockpit": (bool(cockpit[0]), bool(cockpit[1]))}
        if new == self._state or not self.icon:
            self._state = new
            return
        old_lamp = self._state.get("lamp")
        self._state = new
        try:
            if lamp != old_lamp:
                self.icon.icon = icon_image(lamp=lamp)
            self.icon.title = "7Hills Link" + (" · " + label if label else "")
            self.icon.update_menu()
        except Exception:  # noqa: BLE001
            pass

    @property
    def backend(self) -> str:
        return type(self.icon).__module__.rsplit(".", 1)[-1] if self.icon else ""

    @property
    def can_hide(self) -> bool:
        """Safe to hide the window to the tray. Not on Linux's X11 (XEmbed) backend: under a
        StatusNotifier proxy (KDE Wayland) its clicks never arrive and it has no menu, so a
        hidden window could not be brought back. With PyGObject pystray uses AppIndicator."""
        return self.icon is not None and self.backend != "_xorg"

    def start(self) -> None:
        if self.icon:
            try:
                if self.backend == "_xorg":
                    # pystray 0.19.5 on X11: run_detached() starts a second setup thread that is
                    # never released, so stop() waits 5 s. Running run() in one thread avoids it.
                    import threading
                    threading.Thread(target=self.icon.run, name="tray", daemon=True).start()
                else:
                    self.icon.run_detached()
            except Exception:
                self.icon = None

    def notify(self, title: str, text: str) -> None:
        """A Windows notification from the tray icon (0.34.2: the Game tab's watch). Quietly nothing
        when the tray or the backend cannot show one."""
        if not self.icon:
            return
        try:
            self.icon.notify(str(text)[:250], str(title)[:60])
        except Exception:  # noqa: BLE001
            pass

    def set_title(self, text: str) -> None:
        if self.icon:
            try:
                self.icon.title = text[:120]
            except Exception:
                pass

    def stop(self) -> None:
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
