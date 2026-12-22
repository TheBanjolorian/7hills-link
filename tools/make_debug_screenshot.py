#!/usr/bin/env python3
"""Draw a stand-in for a game screenshot with the `r_displayinfo` debug block in its corner.

    python tools/make_debug_screenshot.py out.png [width height [place [backdrop]]]

place: yela (default) or pyro. backdrop: dark (default), sky or nebula.

For `7HillsLink.exe --screen-test out.png` on a PC without the game, and for the build,
which reads this picture with Windows' own text recognition inside the exe it just
made.

The block is the one a real 4.10 screen showed at GrimHEX, line for line, with every
number, id and server name replaced. It is drawn the way the game drew it there:
right-aligned in the top-right corner, a 12 px monospace face (7.2 px a letter, 13 px a
line), white, yellow and orange on a dark picture that is not flat, with a lit sign
running through the middle of the block. The text is the same size in pixels whatever
the size of the picture, as the game's debug text is as far as is known.

Two bright backdrops were added on 29 Nov 2026, after two PTU 5.0 screens on which the
client read a place but no numbers: "sky", a daylight sky as over Nyx I (light blue,
brightest colour about 237 of 255, with a few white clouds), and "nebula", the cyan cloud
at the Castra jump point. On both the older preparations lose the text (screen._enlarge);
the build checks that the exe reads the position back from them.

The two lines about the game server ("Server FPS", "Server:") are drawn apart from the
rest (22 Dec 2026): the game writes them smaller, 6.6 px a letter, and serverline.py knows
their characters by shape, so they are put together from those very shapes
(serverglyphs.py), black shadow and all. The build checks that the exe finds them.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sevenhills_link.serverglyphs import SHAPES as SMALL  # noqa: E402

# The made-up spot the block describes: on Yela (radius 313 km), 20 degrees south and 148
# degrees west, on ground 500 m above the radius, eyes 1.7 m above the ground. The build
# checks that the exe reads this position back from the picture (position.py).
SPOT = {"lat": -20.0, "lon": -148.0, "radius": 313000.0, "elevation": 500.0, "altitude": 1.7}
# The same spot on Terminus in Pyro, as the game writes it there: the zone is the short name
# "pyro6", which Windows text recognition reads as "pyr06" on a real screen (26 Nov 2026).
WHERE = {
    "yela": {"zone": "OOC_Stanton_2c_Yela", "radius": 313000.0, "location": "GrimHEX  (LZ : GrimHEX)", "planet": "OOC_Stanton_2c_Yela (working)"},
    "pyro": {"zone": "pyro6", "radius": 285000.0, "location": "Pyro6", "planet": "pyro6 ", "inside": "AEGS_Gladius_955474563856"},
}


def _spot_xyz(radius: float) -> tuple[float, float, float]:
    import math
    r = radius + SPOT["elevation"] + SPOT["altitude"]
    la, lo = math.radians(SPOT["lat"]), math.radians(SPOT["lon"])
    return r * math.cos(la) * math.cos(lo), r * math.cos(la) * math.sin(lo), r * math.sin(la)


# The made-up server: game-1234, 5 players on it and 100 on its shard, 27.4 frames a second.
SERVER_FPS = "Server FPS 27.4 [25.0..29.8] - 36.5ms [33.6..40.0], Hitches: 0"
SERVER = "Server: pub-euw1b-sc-alpha-000-00000000-game-1234, restarts 0, pop. [shard 100, srv 5]"


def block(where: str = "yela") -> list[tuple[str, str]]:
    at = WHERE[where]
    _X, _Y, _Z = _spot_xyz(at["radius"])
    return [
        ("CamDir:    4    0 -112 FOV: 84 Focal: 0.10 FStop: 64.0", "w"),
        (f"Zone: {at.get('inside', 'ObjectContainer-000')} Pos: 1.00m -2.00m -3.00m", "w"),
        (f"Zone: {at['zone']} Pos: {_X / 1000:.4f}km {_Y / 1000:.4f}km {_Z / 1000:.4f}km", "w"),
        (f"Zone: SolarSystem_926344131032 Pos: -19000000.0000km -2600000.0000km {_Z / 1000:.4f}km", "w"),
        (f"Zone: Root Pos: -19000000.0000km -2600000.0000km {_Z / 1000:.4f}km", "w"),
        ("FPS 53.2 [51..54], - 18.8ms [18.5ms]", "y"),
        ("Session: 00000000-0000-0000-0000-000000000000", "w"),
        ("ShardId: pub_euw1b_00000000_000", "w"),
        ("[100.0|100.0|99.9|99.8|98.8|91.3|25.2]", "y"),
        ("Phys: 0.0ms Stall: 0.0ms Event: 0.0ms", "w"),
        (SERVER_FPS, "small khaki"),
        (SERVER, "small white"),
        ("Net: ping 34.0ms, loss 0.0% BwIn 251.935kbps, BwOut 81.967kbps", "w"),
        ("RL: entities: 18735, tick: 0.29ms, MTSync: 0.77ms", "w"),
        ("ServerTime: Sat Nov 21 00:09:31 2026", "w"),
        ("UniverseTime: Mon May  2 00:57:10 2991", "w"),
        ("Working Set (OS): 20.96 GiB Committed (OS): 44.46 GiB", "o"),
        ("Render: MT: 18.5ms RT: 4.0ms GPU: 18.4ms", "o"),
        ("Graphics Renderer : Vulkan (FSR AA)", "w"),
        ("GI: Off, Reflections: Half-Res, Hardware Tracing", "w"),
        ("VRAM(MB): 10756 / 15569", "w"),
        ("VRAM Demoted: 3113, OSBudget: 15569 MB", "o"),
        (f"Current player location : {at['location']}", "w"),
        (f"Planet:{at['planet']} (Load Complete)", "w"),
        (f"CamPos Planet Zone: {_X:.6f} {_Y:.6f} {_Z:.6f}", "w"),
        (f"Radius: {at['radius']:.6f} ElevationUnderCam: {SPOT['elevation']:.6f} Altitude {SPOT['altitude']:.6f}", "w"),
        ("XYPos: -100000.000000 50000.000000 Page: 0 (-X)", "w"),
    ]


COLOURS = {"w": (235, 235, 235), "y": (232, 214, 96), "o": (236, 150, 60), "small khaki": (240, 230, 140), "small white": (255, 255, 255)}
TEXT_PX, LINE_PX = 12, 13
BASE_PX = 11        # from the top of a line to the baseline of a small one
# The game's face looks like Bitstream Vera Sans Mono: DejaVu Sans Mono is that face, and
# Lucida Console the closest one every Windows has (same width, plain zero).
FONTS = [r"C:\Windows\Fonts\DejaVuSansMono.ttf", r"C:\Windows\Fonts\lucon.ttf", r"C:\Windows\Fonts\consola.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"]


def font(size: int):
    for path in FONTS:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def small_line(img: Image.Image, text: str, base: int, colour: tuple[int, int, int] = (255, 255, 255), right: int | None = None) -> None:
    """One of the server lines on the baseline `base`, as the game draws it: 6.6 px a
    character, the line starting on the last whole pixel that lets it end by `right` (6 px
    from the picture's edge), each character in black one pixel down and to the right and
    then in its colour. A character whose shape is not known (none of those serverline.py
    looks at) is written in the font instead."""
    right = img.width - 6 if right is None else right
    start = (5 * right - 33 * len(text)) // 5
    px, d, f = img.load(), ImageDraw.Draw(img), font(11)
    for j, ch in enumerate(text):
        x0, phase = divmod(5 * start + 33 * j, 5)
        shape = SMALL.get((ch, phase))
        if not shape:
            d.text((x0 + 1, base + 1), ch, font=f, fill=(0, 0, 0), anchor="ls")
            d.text((x0, base), ch, font=f, fill=colour, anchor="ls")
            continue
        for down, drawn in ((1, (0, 0, 0)), (0, colour)):
            for k, c in enumerate(shape):
                x, y, ink = x0 + k % 8 + down, base - 8 + k // 8 + down, int(c, 16) / 15
                if ink and 0 <= x < img.width and 0 <= y < img.height:
                    px[x, y] = tuple(round(v + (to - v) * ink) for v, to in zip(px[x, y], drawn))


BACKDROPS = ("dark", "sky", "nebula")


def _bright(width: int, height: int, backdrop: str) -> Image.Image:
    """A bright picture behind the text: a daylight sky or a cyan nebula, never flat."""
    rnd = random.Random(11)
    if backdrop == "sky":
        top, low = (88, 160, 232), (120, 185, 240)
    else:
        top, low = (40, 150, 170), (70, 190, 205)
    img = Image.new("RGB", (width, height), top)
    d = ImageDraw.Draw(img)
    for y in range(height):
        k = y / max(1, height - 1)
        d.line([0, y, width, y], fill=tuple(round(a + (b - a) * k) for a, b in zip(top, low)))
    # Clouds (sky) or lit wisps (nebula): soft patches, some of them behind the block itself.
    soft = Image.new("L", (width, height), 0)
    sd = ImageDraw.Draw(soft)
    for _ in range(70):
        x, y = rnd.randrange(width), rnd.randrange(height)
        rx, ry = rnd.randrange(80, 520), rnd.randrange(20, 120)
        sd.ellipse([x - rx, y - ry, x + rx, y + ry], fill=rnd.randrange(40, 150))
    from PIL import ImageFilter
    soft = soft.filter(ImageFilter.GaussianBlur(28))
    lit = (236, 242, 250) if backdrop == "sky" else (110, 236, 240)
    return Image.composite(Image.new("RGB", (width, height), lit), img, soft)


def draw(width: int = 2560, height: int = 1440, where: str = "yela", backdrop: str = "dark") -> Image.Image:
    if backdrop != "dark":
        img = _bright(width, height, backdrop)
        d = ImageDraw.Draw(img)
        f = font(TEXT_PX)
        y = 2
        for text, colour in block(where):
            if colour.startswith("small"):
                small_line(img, text, y + BASE_PX, COLOURS[colour])
            else:
                w = d.textlength(text, font=f)
                d.text((width - 4 - w, y), text, font=f, fill=(250, 250, 250) if colour == "w" else COLOURS[colour])
            y += LINE_PX
        return img
    img = Image.new("RGB", (width, height), (10, 9, 9))
    d = ImageDraw.Draw(img)
    rnd = random.Random(7)
    # Behind the text, as in the game: dark panels of uneven shade, a few lit edges, grain.
    for x in range(0, width, 97):
        shade = 10 + (x * 7) % 26
        d.rectangle([x, 0, x + 60, height], fill=(shade, shade - 2, shade - 3))
    for _ in range(40):
        x, y = rnd.randrange(width), rnd.randrange(height)
        d.line([x, y, x + rnd.randrange(40, 400), y + rnd.randrange(-30, 30)], fill=(rnd.randrange(30, 70),) * 3, width=1)
    d.polygon([(int(width * 0.60), 0), (int(width * 0.66), 0), (int(width * 0.92), int(height * 0.45)), (int(width * 0.86), int(height * 0.45))], fill=(70, 22, 18))
    # A lit sign through the middle of the block (lines 6 to 13), as a ship's name plate was on the real screen.
    top = 6 * LINE_PX
    sign = Image.new("RGBA", (640, 92), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sign)
    sd.rectangle([0, 14, 639, 78], fill=(40, 70, 90, 150), outline=(90, 150, 170, 200))
    sd.text((70, 26), "CARGO BAY 03 SERVICE", font=font(34), fill=(150, 200, 221, 235))
    sign = sign.rotate(8, expand=True, resample=Image.BICUBIC)
    img.paste(sign, (width - 700, top - 30), sign)
    tile = Image.frombytes("L", (256, 256), rnd.randbytes(256 * 256)).point(lambda v: v // 12)     # the same grain every time
    grain = Image.new("L", (width, height))
    for gx in range(0, width, 256):
        for gy in range(0, height, 256):
            grain.paste(tile, (gx, gy))
    img = Image.composite(Image.new("RGB", (width, height), (70, 70, 70)), img, grain)
    d = ImageDraw.Draw(img)
    f = font(TEXT_PX)
    y = 2
    for text, colour in block(where):
        if colour.startswith("small"):
            small_line(img, text, y + BASE_PX, COLOURS[colour])
        else:
            w = d.textlength(text, font=f)
            d.text((width - 4 - w, y), text, font=f, fill=COLOURS[colour])
        y += LINE_PX
    return img


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    size = (int(argv[1]), int(argv[2])) if len(argv) >= 3 else (2560, 1440)
    where = argv[3] if len(argv) >= 4 else "yela"
    if where not in WHERE:
        print(f"unknown place {where!r}: one of {', '.join(WHERE)}", file=sys.stderr)
        return 2
    backdrop = argv[4] if len(argv) >= 5 else "dark"
    if backdrop not in BACKDROPS:
        print(f"unknown backdrop {backdrop!r}: one of {', '.join(BACKDROPS)}", file=sys.stderr)
        return 2
    draw(*size, where, backdrop).save(argv[0])
    print(f"wrote {argv[0]} ({size[0]}x{size[1]}, {where}, {backdrop})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
