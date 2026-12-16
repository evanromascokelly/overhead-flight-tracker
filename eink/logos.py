"""Airline marks: logo wordmarks, with text fallbacks.

Logos are looked up by airline ICAO code, first in assets/logos/<ICAO>.png
(your own artwork, which wins) and then in assets/logos/fr24/<ICAO>.png
(downloaded from FlightRadar24 by utilities/overhead_fr24.py). FR24's logos
are wide wordmarks, so the mark occupies a wide, short slot.

Without a logo the airline's name is set in bold; private flights get an
aircraft (plane or helicopter) silhouette pointing along the flight's heading.
"""

import os
from functools import lru_cache

from PIL import Image, ImageChops, ImageFilter, ImageOps

from eink import icons
from eink.aircraft import is_rotorcraft
from eink.fonts import font
from eink.icon_overrides import DEFAULT_THRESHOLD, icon_override
from utilities.airline_icons import cached_source

_ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "logos")
LOGO_DIRS = [_ASSETS, os.path.join(_ASSETS, "fr24")]

# Anything not close to white becomes black: keeps coloured wordmarks bold.
THRESHOLD = 200


@lru_cache(maxsize=256)
def load_logo(icao, max_w, max_h):
    """Return the logo as a black/white 'L' image fitted to max_w x max_h, or None."""
    if not icao:
        return None

    for directory in LOGO_DIRS:
        path = os.path.join(directory, f"{icao}.png")
        if os.path.exists(path):
            break
    else:
        return None

    try:
        logo = Image.open(path).convert("RGBA")
    except OSError:
        return None

    background = Image.new("RGBA", logo.size, (255, 255, 255, 255))
    logo = Image.alpha_composite(background, logo).convert("L")

    # Trim surrounding white space so logos line up on their left edge.
    bbox = ImageOps.invert(logo).point(lambda p: 255 if p > 255 - THRESHOLD else 0).getbbox()
    if bbox:
        logo = logo.crop(bbox)

    scale = min(max_w / logo.width, max_h / logo.height)
    size = (max(1, round(logo.width * scale)), max(1, round(logo.height * scale)))
    logo = logo.resize(size, Image.LANCZOS)
    return logo.point(lambda p: 255 if p >= THRESHOLD else 0)


def draw_airline_mark(image, draw, box, flight, text_size=20):
    """Draw the airline's logo (or a fallback) left-aligned inside box."""
    x0, y0, x1, y1 = (round(v) for v in box)
    w, h = x1 - x0, y1 - y0
    cy = (y0 + y1) / 2

    if flight.get("private"):
        size = min(h, round(w * 0.3))
        icons.aircraft(draw, (x0, cy - size / 2, x0 + size, cy + size / 2),
                       flight.get("heading") or 0, is_rotorcraft(flight))
        draw.text((x0 + size + 10, cy), "PRIVATE",
                  font=font(text_size - 2, "black"), fill=icons.BLACK, anchor="lm")
        return

    logo = load_logo(flight.get("airline_icao"), w, h)
    if logo is not None:
        image.paste(logo, (x0, round(cy - logo.height / 2)))
        return

    # No logo: set the airline name, shrinking it (then trimming) to fit.
    name = flight.get("airline_name") or flight.get("airline_icao") or ""
    size = text_size
    while size > 13 and draw.textlength(name, font=font(size, "black")) > w:
        size -= 1
    fnt = font(size, "black")
    while name and draw.textlength(name, font=fnt) > w:
        name = name[:-1]
    draw.text((x0, cy), name, font=fnt, fill=icons.BLACK, anchor="lm")


# --- square icons ------------------------------------------------------------

ICON_DIRS = [_ASSETS, os.path.join(_ASSETS, "icons")]


def _icon_choice(icao, alias_ok=True):
    """(path, threshold, mode) for the airline's square icon, or None.

    Your own assets/logos/<ICAO>-icon.png wins; then an alias's icon (see
    eink/icon_overrides.py), then the downloaded assets/logos/icons/<ICAO>.png.
    A "tile" override means no icon (the code tile is drawn instead).
    """
    override = icon_override(icao)

    def settings_for(source):
        applies = override.get("source") in (None, source)
        return (
            override.get("threshold", DEFAULT_THRESHOLD) if applies else DEFAULT_THRESHOLD,
            override.get("mode", "fill") if applies else "fill",
        )

    local = os.path.join(ICON_DIRS[0], f"{icao}-icon.png")
    if os.path.exists(local):
        return (local, *settings_for("local"))
    if override.get("tile"):
        return None
    alias = override.get("alias")
    if alias and alias_ok and alias != icao:
        choice = _icon_choice(alias, alias_ok=False)
        if choice:
            return choice
    downloaded = os.path.join(ICON_DIRS[1], f"{icao}.png")
    if os.path.exists(downloaded):
        return (downloaded, *settings_for(cached_source(icao, ICON_DIRS[1])))
    return None


def load_icon(icao, size):
    """Square airline icon as a size x size black/white 'L' image, or None."""
    if not icao:
        return None
    choice = _icon_choice(icao)
    if choice is None:
        return None
    path, threshold, mode = choice
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    return convert_icon(path, mtime, size, threshold, mode)


@lru_cache(maxsize=256)
def convert_icon(path, mtime, size, threshold=DEFAULT_THRESHOLD, mode="fill"):
    """1-bit square icon from an image file (mtime keys the cache, so an
    upgraded download is picked up). mode "outline" keeps the shapes' edges."""
    try:
        icon = Image.open(path).convert("RGBA")
    except OSError:
        return None

    background = Image.new("RGBA", icon.size, (255, 255, 255, 255))
    icon = Image.alpha_composite(background, icon).convert("L")

    bbox = ImageOps.invert(icon).point(lambda p: 255 if p > 255 - threshold else 0).getbbox()
    if bbox:
        icon = icon.crop(bbox)

    scale = min(size / icon.width, size / icon.height)
    fitted = icon.resize(
        (max(1, round(icon.width * scale)), max(1, round(icon.height * scale))),
        Image.LANCZOS,
    )
    square = Image.new("L", (size, size), 255)
    square.paste(fitted, ((size - fitted.width) // 2, (size - fitted.height) // 2))
    square = square.point(lambda p: 255 if p >= threshold else 0)

    if mode == "outline":
        # A white border first, so shapes touching the edge get an edge too.
        ink = ImageOps.expand(ImageOps.invert(square), border=1, fill=0)
        inner = ink.filter(ImageFilter.MinFilter(3 if size < 70 else 5))
        square = ImageOps.invert(ImageChops.subtract(ink, inner)).crop((1, 1, size + 1, size + 1))
    return square


def _code_tile(draw, x0, y0, size, code):
    radius = max(4, size // 7)
    draw.rounded_rectangle((x0, y0, x0 + size, y0 + size), radius=radius, fill=icons.BLACK)
    draw.text((x0 + size / 2, y0 + size / 2), code,
              font=font(max(10, int(size * (0.42 if len(code) <= 2 else 0.3))), "black"),
              fill=icons.WHITE, anchor="mm")


def draw_airline_icon(image, draw, box, flight):
    """Square mark: airline icon, else a code tile; private flights get a
    plane (or a helicopter) pointing along their heading."""
    x0, y0, x1, y1 = (round(v) for v in box)
    size = min(x1 - x0, y1 - y0)
    radius = max(4, size // 7)

    if flight.get("private"):
        stroke = max(2, size // 22)
        draw.rounded_rectangle((x0, y0, x0 + size, y0 + size), radius=radius,
                               outline=icons.BLACK, width=stroke)
        rotorcraft = is_rotorcraft(flight)
        pad = size * (0.1 if rotorcraft else 0.2)
        icons.aircraft(draw, (x0 + pad, y0 + pad, x0 + size - pad, y0 + size - pad),
                       flight.get("heading") or 0, rotorcraft)
        return

    icon = load_icon(flight.get("airline_icao"), size)
    if icon is not None:
        image.paste(icon, (x0, y0))
        return

    _code_tile(draw, x0, y0, size, flight.get("airline_iata") or flight.get("airline_icao") or "?")
