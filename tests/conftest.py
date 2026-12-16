"""Shared test setup.

The repo's config.py is git-ignored and personal (home location, birthdays,
clock style...). Tests must give the same results with or without it, so an
empty stand-in `config` module is installed before anything imports it: every
`from config import X` then falls back to the code's defaults.
"""

import os
import socket
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules["config"] = types.ModuleType("config")

from eink import birthdays, logos, render  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


@pytest.fixture(autouse=True)
def _defaults(monkeypatch, tmp_path):
    """Default formatting, no configured birthdays, no cached airline artwork
    (so a developer's downloaded logos can't change the frames)."""
    monkeypatch.setattr(render, "CLOCK_24H", False)
    monkeypatch.setattr(render, "DATE_DAY_FIRST", False)
    monkeypatch.setattr(birthdays, "CONFIGURED", [])
    monkeypatch.setattr(logos, "LOGO_DIRS", [str(tmp_path / "logos")])
    monkeypatch.setattr(logos, "ICON_DIRS", [str(tmp_path / "logos"), str(tmp_path / "icons")])
    logos.load_logo.cache_clear()
    logos.convert_icon.cache_clear()
    yield
    logos.load_logo.cache_clear()
    logos.convert_icon.cache_clear()


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


# --- recording what the renderer draws ---------------------------------------


class Drawn:
    """Text and icons drawn during a render, with their bounding boxes."""

    def __init__(self):
        self.texts = []  # dicts: text, xy, anchor, box, size
        self.shapes = []  # dicts: kind, box

    def text_in(self, top, bottom):
        return [t for t in self.texts if top <= (t["box"][1] + t["box"][3]) / 2 < bottom]

    def shapes_in(self, top, bottom, kind=None):
        return [
            s for s in self.shapes
            if top <= (s["box"][1] + s["box"][3]) / 2 < bottom and kind in (None, s["kind"])
        ]


@pytest.fixture
def drawn(monkeypatch):
    from PIL import ImageDraw

    from eink import icons

    log = Drawn()
    text = ImageDraw.ImageDraw.text

    def recording_text(self, xy, txt, fill=None, font=None, anchor=None, *args, **kwargs):
        if txt:
            box = self.textbbox(xy, txt, font=font, anchor=anchor,
                                features=kwargs.get("features"))
            log.texts.append({"text": txt, "xy": xy, "anchor": anchor, "box": box,
                              "size": getattr(font, "size", None)})
        return text(self, xy, txt, fill, font, anchor, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", recording_text)

    def record(kind, box_of):
        original = getattr(icons, kind)

        def wrapper(*args, **kwargs):
            box = box_of(*args, **kwargs)
            if box is not None:
                log.shapes.append({"kind": kind, "box": box})
            return original(*args, **kwargs)

        monkeypatch.setattr(icons, kind, wrapper)

    def arrow_box(draw, x0, cy, length, thickness=4, head=None, **kw):
        head = head or thickness * 3
        return (x0, cy - head * 0.6, x0 + length, cy + head * 0.6)

    def trend_box(draw, cx, cy, size, vertical_speed, **kw):
        if vertical_speed is None or abs(vertical_speed) <= 300:
            return None
        return (cx - size / 2, cy - size * 0.435, cx + size / 2, cy + size * 0.435)

    record("arrow_right", arrow_box)
    record("vertical_trend", trend_box)
    record("weather", lambda draw, box, condition: tuple(box))
    record("cake", lambda draw, box, **kw: tuple(box))
    return log


def overlaps(a, b, tolerance=1):
    """True if boxes (x0, y0, x1, y1) share area. Text boxes are laid out with
    fractional advances, so pieces set end to end (e.g. " mi" then " SW") may
    touch by a fraction of a pixel: up to `tolerance` px is allowed."""
    t = tolerance
    return a[0] + t < b[2] and b[0] + t < a[2] and a[1] + t < b[3] and b[1] + t < a[3]
