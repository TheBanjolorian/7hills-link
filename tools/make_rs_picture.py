#!/usr/bin/env python3
"""Draw a stand-in for a game screenshot with a mining RS number above the crosshair.

    python tools/make_rs_picture.py out.png [backdrop [number]]

backdrop: dark (default), sky, snow, or hud (snow with pale HUD text behind the number).
For `7HillsLink.exe --rs-test out.png 4270` and the build. The place of the number is the one on a
real 2560 x 1440 screen (2026-12-15); its face and colour are drawn from the description, not copied.
"""

from __future__ import annotations

import random
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ORANGE = (255, 160, 50)
BACK = {"dark": ((34, 30, 28), 14), "sky": ((120, 170, 225), 8), "snow": ((226, 230, 236), 14), "hud": ((205, 214, 224), 12)}


def draw(backdrop: str = "dark", number: str = "25,620") -> Image.Image:
    rnd = random.Random(7)
    (r, g, b), rough = BACK[backdrop]
    small = Image.new("RGB", (160, 90))
    small.putdata([tuple(max(0, min(255, v + d)) for v in (r, g, b)) for d in (rnd.randint(-rough, rough) for _ in range(160 * 90))])
    img = small.resize((2560, 1440), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(3))
    d = ImageDraw.Draw(img)
    if backdrop == "hud":
        d.text((1225, 470), "SHUBIN MINE", font=ImageFont.load_default(34), fill=(240, 250, 255))
    d.polygon([(1268, 515), (1290, 515), (1279, 532)], fill=ORANGE)
    d.text((1279, 488), number, font=ImageFont.load_default(24), fill=ORANGE, anchor="mm")
    return img


if __name__ == "__main__":
    draw(*sys.argv[2:4]).save(sys.argv[1])
