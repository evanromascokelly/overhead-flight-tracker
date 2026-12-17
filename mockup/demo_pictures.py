"""Procedurally drawn stand-in pictures for the screensaver.

The real pictures live in assets/screensaver/ (git-ignored); when that
folder is empty, the mockup shows these instead so the feature is visible.
Everything is drawn with PIL: no third-party artwork.
"""

import math
import os

from PIL import Image, ImageDraw, ImageFilter


def _plane(draw, cx, cy, span, fill, angle=0.0):
    """Top-down airliner silhouette centred on (cx, cy), nose towards `angle`
    (radians, 0 = up)."""
    s = span / 2
    shape = [  # unit coordinates, nose at (0, -1)
        (0, -1.0), (0.07, -0.9), (0.08, -0.25), (1.0, 0.12), (1.0, 0.2), (0.08, 0.05),
        (0.06, 0.62), (0.36, 0.82), (0.36, 0.88), (0.0, 0.8),
    ]
    shape = shape + [(-x, y) for x, y in reversed(shape[1:-1])]
    c, si = math.cos(angle), math.sin(angle)
    draw.polygon([(cx + s * (x * c - y * si), cy + s * (x * si + y * c)) for x, y in shape],
                 fill=fill)


def sky(size=(1600, 900)):
    """A photo-like scene: graded sky, soft clouds, a plane climbing away."""
    w, h = size
    image = Image.new("L", size)
    draw = ImageDraw.Draw(image)
    for y in range(h):
        draw.line((0, y, w, y), fill=int(90 + 130 * y / h))
    clouds = Image.new("L", size, 0)
    cd = ImageDraw.Draw(clouds)
    for i, (fx, fy, r) in enumerate([(0.15, 0.7, 0.16), (0.3, 0.78, 0.2), (0.55, 0.85, 0.22),
                                     (0.8, 0.75, 0.18), (0.95, 0.82, 0.15), (0.7, 0.3, 0.08)]):
        cd.ellipse((w * fx - w * r, h * fy - h * r * 0.9, w * fx + w * r, h * fy + h * r * 0.9),
                   fill=200 + 10 * (i % 3))
    clouds = clouds.filter(ImageFilter.GaussianBlur(w / 60))
    image = Image.composite(Image.new("L", size, 250), image, clouds)
    draw = ImageDraw.Draw(image)
    _plane(draw, w * 0.62, h * 0.38, w * 0.22, 25, angle=0.9)
    draw.line((w * 0.05, h * 0.62, w * 0.5, h * 0.44), fill=235, width=max(2, w // 300))
    return image


def runway(size=(1600, 900)):
    """Line art: a runway in perspective at dusk, an airliner on final."""
    w, h = size
    image = Image.new("L", size, 255)
    draw = ImageDraw.Draw(image)
    horizon = h * 0.45
    for y in range(int(horizon)):  # dusk sky, darker towards the top
        draw.line((0, y, w, y), fill=int(70 + 170 * (y / horizon) ** 1.5))
    draw.rectangle((0, horizon, w, h), fill=60)  # ground
    vx = w / 2
    near_l, near_r = w * 0.18, w * 0.82
    far_l, far_r = vx - w * 0.03, vx + w * 0.03
    draw.polygon([(near_l, h), (far_l, horizon), (far_r, horizon), (near_r, h)], fill=30)
    for t in [i / 14 for i in range(14)]:  # centre-line dashes, closer together far away
        y0 = horizon + (h - horizon) * t ** 2
        y1 = horizon + (h - horizon) * (t + 0.035) ** 2
        width = 1 + 6 * t
        draw.polygon([(vx - width, y1), (vx - width * 0.6, y0), (vx + width * 0.6, y0),
                      (vx + width, y1)], fill=255)
    for side in (-1, 1):  # edge lights
        for i in range(12):
            t = (i / 12) ** 2
            x = vx + side * (w * 0.03 + (w * 0.32 - w * 0.03) * t)
            y = horizon + (h - horizon) * t
            r = 1 + 5 * t
            draw.ellipse((x - r, y - r, x + r, y + r), fill=255)
    draw.line((0, horizon, w, horizon), fill=255, width=2)
    _plane(draw, w * 0.5, h * 0.2, w * 0.2, 0, angle=math.pi)  # head-on-ish, nose down
    return image


def test_pattern(size=(1600, 900)):
    """Grey ramp, circles and fine lines: shows how dithering renders tones."""
    w, h = size
    image = Image.new("L", size, 255)
    draw = ImageDraw.Draw(image)
    for x in range(w):
        draw.line((x, 0, x, h * 0.35), fill=int(255 * x / (w - 1)))
    steps = 9
    for i in range(steps):
        draw.rectangle((w * i / steps, h * 0.35, w * (i + 1) / steps, h * 0.55),
                       fill=int(255 * i / (steps - 1)))
    for i, r in enumerate(range(int(h * 0.2), 0, -int(h * 0.025))):
        cx, cy = w * 0.25, h * 0.78
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255 if i % 2 else 0)
    for i in range(40):
        x = w * 0.5 + i * w * 0.012
        draw.line((x, h * 0.6, x + w * 0.04, h * 0.95), fill=0, width=1 + i % 3)
    _plane(draw, w * 0.88, h * 0.78, h * 0.3, 0)
    return image


DEMOS = {
    "climb-out_over_the_clouds.png": sky,
    "runway_at_dusk.png": runway,
    "dithering_test_pattern.png": test_pattern,
}


def write_demos(directory):
    """Write the demo pictures to `directory` (if missing); returns it."""
    os.makedirs(directory, exist_ok=True)
    for name, draw in DEMOS.items():
        path = os.path.join(directory, name)
        if not os.path.exists(path):
            draw().save(path)
    return directory
