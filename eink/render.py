"""Screen layouts for the 800x480 e-ink display.

Each render_* function returns a mode "1" (pure black/white) PIL image.
Drawing happens on an 8-bit canvas so text is anti-aliased, then a hard
threshold produces the 1-bit frame: crisper than drawing in 1-bit directly.

Flight dicts carry the keys produced by utilities/overhead_*.py
(callsign, plane, origin, destination, altitude, vertical_speed) plus these
optional extras: number (marketing flight number), registration, private,
blocked, airline_icao, airline_name, origin_name, destination_name,
distance_km, bearing (from home, degrees) and heading (track, degrees).
"""

from PIL import Image, ImageDraw, features

from eink import HEIGHT, WIDTH, icons
from eink import birthdays as bday
from eink.airlines import airline_icao, airline_name
from eink.fonts import font
from eink.logos import draw_airline_icon, draw_airline_mark
from eink.settings import CLOCK_24H, DATE_DAY_FIRST

BLACK = icons.BLACK
WHITE = icons.WHITE

MARGIN = 24
HEADER_H = 52
UNKNOWN_AIRPORT = "?"

COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def _time(t):
    """'6:12 PM', or '18:12' with CLOCK_24H."""
    if CLOCK_24H:
        return t.strftime("%H:%M")
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def _date(d):
    """'December 16, 2026', or '16 December 2026' with DATE_DAY_FIRST."""
    if DATE_DAY_FIRST:
        return f"{d.day} {d:%B} {d.year}"
    return f"{d:%B} {d.day}, {d.year}"


def _hour(hour):
    """Forecast column label: '3 PM', or '15:00' with CLOCK_24H."""
    if CLOCK_24H:
        return f"{hour:02d}:00"
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


# --- helpers ---------------------------------------------------------------


def _canvas():
    image = Image.new("L", (WIDTH, HEIGHT), WHITE)
    return image, ImageDraw.Draw(image)


def _to_1bit(image):
    return image.point(lambda p: 255 if p >= 128 else 0).convert("1", dither=None)


def _fit(draw, text, fnt, max_width):
    """Truncate text with an ellipsis so it fits max_width pixels."""
    text = text or ""
    if draw.textlength(text, font=fnt) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=fnt) > max_width:
        text = text[:-1]
    return text.rstrip() + "…"


def _altitude(ft):
    if ft is None:
        return ""
    return f"{int(round(ft, -1)):,} ft"


def _distance(flight, units="metric"):
    km = flight.get("distance_km")
    if km is None:
        return ""
    bearing = flight.get("bearing")
    direction = f" {COMPASS[round(bearing / 45) % 8]}" if bearing is not None else ""
    if units == "imperial":
        return f"{km * 0.621371:.1f} mi{direction}"
    return f"{km:.1f} km{direction}"


def _with_airline(flight):
    """Fill in airline details from the callsign when the source lacks them."""
    if "private" in flight:
        return flight
    icao = flight.get("airline_icao") or airline_icao(flight.get("callsign"))
    return {
        **flight,
        "airline_icao": icao,
        "airline_name": flight.get("airline_name") or airline_name(icao),
        "private": not icao,
    }


def _ident(flight):
    """Main identifier: marketing flight number, else callsign, else registration."""
    ident = flight.get("number") or flight.get("callsign") or flight.get("registration")
    return ident or ("Hidden" if flight.get("blocked") else "—")


def _subline(flight):
    if flight.get("blocked"):
        return "ID blocked"
    ident = _ident(flight)
    for extra in (flight.get("callsign"), flight.get("registration")):
        if extra and extra != ident:
            return extra
    return ""


def _short_airline(name):
    """'Alaska Airlines' -> 'Alaska'; 'British Airways' is left alone."""
    for suffix in (" Airlines", " Air Lines"):
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def _airline_line(draw, flight, fnt, max_width):
    """The airline's name under the flight number (no second ID, so the name
    has room). Private flights say so; hidden ones note the blocked ID."""
    if flight.get("blocked"):
        text = "Private · ID blocked"
    elif flight.get("private"):
        text = "Private"
    else:
        text = _short_airline(flight.get("airline_name") or "") or _subline(flight)
    return _fit(draw, text, fnt, max_width)


def _code(code):
    return code or UNKNOWN_AIRPORT


def _route(draw, x, baseline, flight, size, arrow_len, weight="black", measure=False):
    """Draw 'ORG -> DST' with a drawn arrow. Returns the x after the text.
    With measure=True nothing is drawn (used to plan the number columns)."""
    if not flight.get("origin") and not flight.get("destination"):
        fnt = font(int(size * 0.7), "semibold")
        if not measure:
            draw.text((x, baseline), "Route unknown", font=fnt, fill=BLACK, anchor="ls")
        return x + draw.textlength("Route unknown", font=fnt)

    fnt = font(size, weight)
    origin = _code(flight.get("origin"))
    destination = _code(flight.get("destination"))
    if not measure:
        draw.text((x, baseline), origin, font=fnt, fill=BLACK, anchor="ls")
    x += draw.textlength(origin, font=fnt) + size * 0.3
    if not measure:
        # Centre the arrow on the cap height (~0.36 of size above the baseline).
        icons.arrow_right(
            draw, x, baseline - size * 0.36, arrow_len, thickness=max(2, size // 12)
        )
    x += arrow_len + size * 0.3
    if not measure:
        draw.text((x, baseline), destination, font=fnt, fill=BLACK, anchor="ls")
    return x + draw.textlength(destination, font=fnt)


# Font for the altitude/distance figures: a family from eink.fonts and any
# OpenType features (e.g. ["tnum"] for Inter's equal-width digits).
NUMBERS_FAMILY = "inter"
NUMBERS_FEATURES = ["tnum"]

# Features need Pillow's libraqm layout engine; without it Pillow raises
# KeyError, so they're skipped (Inter's default digits are proportional, but
# the columns still line up on their right edges).
HAS_RAQM = features.check_feature("raqm")


def _numfont(size, weight):
    return font(size, weight, NUMBERS_FAMILY)


def _nfeatures():
    return NUMBERS_FEATURES if HAS_RAQM else None


def _ntext(draw, xy, text, size, weight, anchor):
    draw.text(xy, text, font=_numfont(size, weight), fill=BLACK, anchor=anchor,
              features=_nfeatures())


def _nlen(draw, text, size, weight):
    return draw.textlength(text, font=_numfont(size, weight), features=_nfeatures())


def _distance_parts(flight, units):
    """(number, unit, direction), e.g. ('10.2', 'mi', 'SW'); blanks if unknown."""
    km = flight.get("distance_km")
    if km is None:
        return "", "", ""
    value, unit = (km * 0.621371, "mi") if units == "imperial" else (km, "km")
    bearing = flight.get("bearing")
    direction = COMPASS[round(bearing / 45) % 8] if bearing is not None else ""
    return f"{value:.1f}", unit, direction


def _number_columns(draw, flights, units, size, weight, right, min_left):
    """Shared columns for '▲ 9,880 ft · 10.2 mi SW' so every row lines up:
    arrows, altitudes (right-aligned on 'ft'), separators, distances
    (right-aligned on the digits), then unit and direction.

    The block ends at `right` and must start after `min_left`: if it doesn't
    fit, the compass direction is dropped for every row, then the text shrinks.
    """
    altitudes = [_altitude(f.get("altitude")) for f in flights]
    parts = [_distance_parts(f, units) for f in flights]
    any_distance = any(p[0] for p in parts)
    any_direction = any(p[2] for p in parts)

    def plan(sz, show_direction):
        marker_w = sz * 0.8 if any(f.get("vertical_speed") is not None for f in flights) else 0
        alt_w = max(_nlen(draw, a, sz, weight) for a in altitudes)
        sep_w = _nlen(draw, " · ", sz, "medium") if any_distance else 0
        num_w = max((_nlen(draw, p[0], sz, "medium") for p in parts if p[0]), default=0)
        unit_w = max((_nlen(draw, f" {p[1]}", sz, "medium") for p in parts if p[0]), default=0)
        # Sized for the widest of all compass labels (2-letter "SW", "NW"...),
        # not just the ones on screen, so the block doesn't shift sideways
        # when a flight's direction changes from "W" to "SW".
        dir_w = (
            max(_nlen(draw, f" {c}", sz, "medium") for c in COMPASS)
            if show_direction and any_direction else 0
        )
        total = marker_w + alt_w + sep_w + num_w + unit_w + dir_w
        start = right - total
        return {
            "size": sz,
            "weight": weight,
            "show_direction": show_direction and any_direction,
            "total": total,
            "marker_cx": start + sz * 0.275,
            "alt_right": start + marker_w + alt_w,
            "sep_cx": start + marker_w + alt_w + sep_w / 2,
            "num_right": start + marker_w + alt_w + sep_w + num_w,
            "unit_left": start + marker_w + alt_w + sep_w + num_w,
            "dir_left": start + marker_w + alt_w + sep_w + num_w + unit_w,
        }

    available = right - min_left
    columns = plan(size, True)
    if columns["total"] > available:
        columns = plan(size, False)
    while columns["total"] > available and size > 14:
        size -= 1
        columns = plan(size, False)
    return columns


def _draw_numbers(draw, columns, baseline, flight, units):
    size, weight = columns["size"], columns["weight"]
    _ntext(draw, (columns["alt_right"], baseline), _altitude(flight.get("altitude")),
           size, weight, "rs")
    marker = size * 0.55
    icons.vertical_trend(draw, columns["marker_cx"], baseline - size * 0.36, marker,
                         flight.get("vertical_speed"))

    number, unit, direction = _distance_parts(flight, units)
    if not number:
        return
    _ntext(draw, (columns["sep_cx"], baseline), "·", size, "medium", "ms")
    _ntext(draw, (columns["num_right"], baseline), number, size, "medium", "rs")
    _ntext(draw, (columns["unit_left"], baseline), f" {unit}", size, "medium", "ls")
    if columns["show_direction"] and direction:
        _ntext(draw, (columns["dir_left"], baseline), f" {direction}", size, "medium", "ls")


def _row_route_x(compact, marks):
    if marks == "icon":
        return 292 if compact else 302
    return 310 if compact else 338


ROUTE_SIZE = {False: 28, True: 26}
NUMBER_SIZE = {False: 22, True: 19}


def _list_columns(draw, flights, units, compact, marks):
    """Number columns for a set of list rows, clear of the longest route."""
    rx = _row_route_x(compact, marks)
    route_end = max(
        _route(draw, rx, 0, _with_airline(f), ROUTE_SIZE[compact], 26, measure=True)
        for f in flights
    )
    return _number_columns(draw, flights, units, NUMBER_SIZE[compact], "semibold",
                           WIDTH - MARGIN, route_end + 16)


def _header(draw, title, now, weather, top=0):
    """Black bar with a title (left) and temperature + clock (right), from
    y=top. The flights screens draw it at the top, the screensaver at the
    bottom."""
    draw.rectangle((0, top, WIDTH, top + HEADER_H - 1), fill=BLACK)
    mid = top + HEADER_H / 2
    clock, clock_font = _time(now), font(24, "bold")
    temp, temp_font = "", font(22, "semibold")
    if weather and weather.get("temp") is not None:
        temp = f"{round(weather['temp'])}°"
    clock_x = WIDTH - MARGIN
    temp_x = clock_x - draw.textlength(clock, font=clock_font) - 28
    title_right = temp_x - (draw.textlength(temp, font=temp_font) + 28 if temp else 0)

    title_font = font(22, "bold")
    draw.text((MARGIN, mid), _fit(draw, title, title_font, title_right - MARGIN),
              font=title_font, fill=WHITE, anchor="lm")
    draw.text((clock_x, mid), clock, font=clock_font, fill=WHITE, anchor="rm")
    if temp:
        draw.text((temp_x, mid), temp, font=temp_font, fill=WHITE, anchor="rm")


def _flight_count_title(n):
    return f"OVERHEAD  ·  {n} flight{'s' if n != 1 else ''} nearby"


# --- flights: list layout --------------------------------------------------


def _list_row(image, draw, y0, row_h, flight, units, columns, compact=False, marks="icon"):
    flight = _with_airline(flight)
    cy = y0 + row_h / 2
    line1, line2 = cy - 2, cy + 22
    right = WIDTH - MARGIN
    id_font = font(22 if compact else 26, "bold")

    if marks == "icon":
        size = 42 if compact else 54
        draw_airline_icon(image, draw, (MARGIN, cy - size / 2, MARGIN + size, cy + size / 2), flight)
        x = MARGIN + size + 16
        sub = None
    else:
        mark_w, mark_h = (120, 30) if compact else (150, 38)
        draw_airline_mark(
            image, draw, (MARGIN, cy - mark_h / 2, MARGIN + mark_w, cy + mark_h / 2),
            flight, text_size=18 if compact else 20,
        )
        x = MARGIN + mark_w + 18
        sub = _subline(flight)
    rx = _row_route_x(compact, marks)

    # Flight number / callsign, with airline and secondary ID beneath
    id_width = rx - x - 14
    draw.text((x, line1), _fit(draw, _ident(flight), id_font, id_width),
              font=id_font, fill=BLACK, anchor="ls")
    sub = _airline_line(draw, flight, font(16), id_width) if sub is None else _fit(
        draw, sub, font(16), id_width
    )
    draw.text((x, line2), sub, font=font(16), fill=BLACK, anchor="ls")

    # Route
    _route(draw, rx, line1, flight, ROUTE_SIZE[compact], 26)
    origin_name, destination_name = flight.get("origin_name"), flight.get("destination_name")
    names = (
        f"{origin_name or '?'} → {destination_name or '?'}"
        if origin_name or destination_name
        else ""
    )
    draw.text((rx, line2), _fit(draw, names, font(16), right - 200 - 14 - rx),
              font=font(16), fill=BLACK, anchor="ls")

    # Altitude · distance (in columns shared with the other rows), aircraft beneath
    _draw_numbers(draw, columns, line1, flight, units)
    draw.text((right, line2), _fit(draw, flight.get("plane") or "", font(16), 200),
              font=font(16), fill=BLACK, anchor="rs")


def render_flights_list(flights, now, weather=None, max_rows=5, units="metric", marks="icon"):
    image, draw = _canvas()
    flights = flights[:max_rows]
    _header(draw, _flight_count_title(len(flights)), now, weather)

    row_h = (HEIGHT - HEADER_H) // max_rows
    columns = _list_columns(draw, flights, units, False, marks) if flights else None
    for i, flight in enumerate(flights):
        y0 = HEADER_H + i * row_h
        _list_row(image, draw, y0, row_h, flight, units, columns, marks=marks)
        if i < len(flights) - 1:
            draw.line(
                (MARGIN, y0 + row_h, WIDTH - MARGIN, y0 + row_h), fill=BLACK, width=1
            )

    return _to_1bit(image)


# --- flights: hero layout --------------------------------------------------

HERO_H = 188


def _hero(image, draw, flight, units, marks="icon"):
    flight = _with_airline(flight)
    y0 = HEADER_H
    right = WIDTH - MARGIN

    plane = _fit(draw, flight.get("plane") or "", font(22), 330)
    details_x = right - draw.textlength(plane, font=font(22))

    if marks == "icon":
        # Icon beside the flight number, airline name beneath
        size = 88
        draw_airline_icon(image, draw, (MARGIN, y0 + 16, MARGIN + size, y0 + 16 + size), flight)
        x = MARGIN + size + 20
        draw.text((x, y0 + 62), _fit(draw, _ident(flight), font(44, "black"), 260),
                  font=font(44, "black"), fill=BLACK, anchor="ls")
        line = _airline_line(draw, flight, font(20, "medium"), details_x - 24 - x)
        draw.text((x, y0 + 96), line, font=font(20, "medium"), fill=BLACK, anchor="ls")
    else:
        # Wordmark above the flight number
        draw_airline_mark(image, draw, (MARGIN, y0 + 16, MARGIN + 230, y0 + 56),
                          flight, text_size=26)
        draw.text((MARGIN, y0 + 106), _fit(draw, _ident(flight), font(44, "black"), 250),
                  font=font(44, "black"), fill=BLACK, anchor="ls")
        sub = _subline(flight)
        if sub:
            ident_w = draw.textlength(_ident(flight), font=font(44, "black"))
            draw.text((MARGIN + ident_w + 14, y0 + 106), _fit(draw, sub, font(20), 150),
                      font=font(20), fill=BLACK, anchor="ls")

    ident_right = (MARGIN + 108 if marks == "icon" else MARGIN) + draw.textlength(
        _ident(flight), font=font(44, "black"))
    columns = _number_columns(draw, [flight], units, 34, "black", right,
                              ident_right + 24 if marks == "icon" else 0)
    _draw_numbers(draw, columns, y0 + 62, flight, units)
    draw.text((right, y0 + 96), plane, font=font(22), fill=BLACK, anchor="rs")

    # Big route, with airport names alongside
    baseline = y0 + 170
    end = _route(draw, MARGIN, baseline, flight, 52, 50)
    nx = end + 28
    origin_name = flight.get("origin_name")
    destination_name = flight.get("destination_name")
    if origin_name or destination_name:
        max_w = right - nx
        f = font(20)
        draw.text((nx, baseline - 26), _fit(draw, f"from {origin_name or 'unknown'}", f, max_w),
                  font=f, fill=BLACK, anchor="ls")
        draw.text((nx, baseline), _fit(draw, f"to {destination_name or 'unknown'}", f, max_w),
                  font=f, fill=BLACK, anchor="ls")


def render_flights_hero(flights, now, weather=None, max_rows=5, units="metric", marks="icon"):
    image, draw = _canvas()
    flights = flights[:max_rows]
    _header(draw, _flight_count_title(len(flights)), now, weather)

    if not flights:
        return _to_1bit(image)

    _hero(image, draw, flights[0], units, marks)
    top = HEADER_H + HERO_H
    draw.rectangle((0, top, WIDTH, top + 3), fill=BLACK)

    others = flights[1:]
    area_top = top + 4
    row_h = (HEIGHT - area_top) // 4

    if not others:
        draw.text(
            (WIDTH / 2, area_top + (HEIGHT - area_top) / 2),
            "No other flights nearby",
            font=font(22), fill=BLACK, anchor="mm",
        )

    columns = _list_columns(draw, others, units, True, marks) if others else None
    for i, flight in enumerate(others):
        y0 = area_top + i * row_h
        _list_row(image, draw, y0, row_h, flight, units, columns, compact=True, marks=marks)
        if i < len(others) - 1:
            draw.line(
                (MARGIN, y0 + row_h, WIDTH - MARGIN, y0 + row_h), fill=BLACK, width=1
            )

    return _to_1bit(image)


LAYOUTS = {
    "list": render_flights_list,
    "hero": render_flights_hero,
}


# --- idle: clock + weather -------------------------------------------------


def _birthday_banner(draw, names, top, bottom):
    """Black banner with 'Happy Birthday <names>!' between two cakes."""
    draw.rounded_rectangle((MARGIN, top, WIDTH - MARGIN, bottom), radius=18, fill=BLACK)
    cy = (top + bottom) / 2
    cake_size = min(76, bottom - top - 28)
    pad = 26
    for x in (MARGIN + pad, WIDTH - MARGIN - pad - cake_size):
        icons.cake(draw, (x, cy - cake_size / 2, x + cake_size, cy + cake_size / 2),
                   fill=WHITE, background=BLACK)

    max_w = WIDTH - 2 * (MARGIN + pad + cake_size + 22)

    def fitted_size(text, start, smallest):
        size = start
        while size > smallest and draw.textlength(text, font=font(size, "black")) > max_w:
            size -= 2
        return size

    names_text = f"{bday.join_names(names)}!"
    one_line = f"Happy Birthday {names_text}"
    size = fitted_size(one_line, 46, 36)
    if draw.textlength(one_line, font=font(size, "black")) <= max_w:
        draw.text((WIDTH / 2, cy), one_line, font=font(size, "black"), fill=WHITE, anchor="mm")
        return

    # Too long for one line: greeting above, names (as large as fit) below.
    size = fitted_size(names_text, 44, 22)
    draw.text((WIDTH / 2, cy - 8), "Happy Birthday",
              font=font(28, "bold"), fill=WHITE, anchor="ms")
    draw.text((WIDTH / 2, cy + 8), _fit(draw, names_text, font(size, "black"), max_w),
              font=font(size, "black"), fill=WHITE, anchor="mt")


def render_idle(now, weather=None, last_checked=None, birthdays=None, notice=None):
    """Clock + weather. birthdays: names to celebrate today; None = look them
    up from config BIRTHDAYS. notice: a short note (e.g. "Flight data
    delayed") shown in bold in the footer instead of "No flights overhead"."""
    image, draw = _canvas()
    if birthdays is None:
        birthdays = bday.birthdays_on(now, bday.CONFIGURED)

    # Clock and date (left)
    big = font(150, "black")
    if CLOCK_24H:
        clock, meridiem = now.strftime("%H:%M"), ""
    else:
        clock, meridiem = _time(now).split(" ")
    draw.text((MARGIN + 8, 180), clock, font=big, fill=BLACK, anchor="ls")
    clock_right = MARGIN + 8 + draw.textlength(clock, font=big)
    if meridiem:
        # Small AM/PM aligned with the top of the digits
        digits_top = draw.textbbox((MARGIN + 8, 180), clock, font=big, anchor="ls")[1]
        draw.text((clock_right + 10, digits_top), meridiem,
                  font=font(34, "bold"), fill=BLACK, anchor="lt")
        clock_right += 10 + draw.textlength(meridiem, font=font(34, "bold"))
    draw.text((MARGIN + 14, 232), now.strftime("%A"),
              font=font(36, "bold"), fill=BLACK, anchor="ls")
    draw.text((MARGIN + 14, 270), _date(now),
              font=font(28), fill=BLACK, anchor="ls")

    right = WIDTH - MARGIN - 8

    if weather:
        # Current conditions (right): the icon sits just left of the
        # temperature, and the temperature shrinks if both won't fit beside
        # the clock (e.g. "104°F" or "-12°C").
        icon_w, icon_h, gap = 110, 92, 14
        temp = f"{round(weather['temp'])}°" if weather.get("temp") is not None else ""
        available = right - max(clock_right + 28, 430) - icon_w - gap
        size = 104
        while size > 64 and draw.textlength(temp, font=font(size, "black")) > available:
            size -= 4
        temp_left = right - draw.textlength(temp, font=font(size, "black"))
        # Still too wide at the smallest size (e.g. "104°" beside "12:58 PM"):
        # shrink the icon to the space left rather than run into the clock.
        icon_min_left = clock_right + 8
        if temp_left - gap - icon_w < icon_min_left:
            scale = max(0, temp_left - gap - icon_min_left) / icon_w
            icon_w, icon_h = icon_w * scale, icon_h * scale
        icon_cy = 150 - size * 0.36  # middle of the digits' cap height
        if icon_w >= 32:
            icons.weather(
                draw,
                (temp_left - gap - icon_w, icon_cy - icon_h / 2,
                 temp_left - gap, icon_cy + icon_h / 2),
                weather.get("condition", "cloudy"),
            )
        if temp:
            draw.text((right, 150), temp, font=font(size, "black"), fill=BLACK, anchor="rs")
        if weather.get("label"):
            draw.text((right, 204), _fit(draw, weather["label"], font(28, "semibold"), 300),
                      font=font(28, "semibold"), fill=BLACK, anchor="rs")
        if weather.get("high") is not None and weather.get("low") is not None:
            draw.text((right, 240), f"H {round(weather['high'])}°   L {round(weather['low'])}°",
                      font=font(24), fill=BLACK, anchor="rs")

        # Upcoming hours strip (a birthday banner takes its place)
        hourly = (weather.get("hourly") or [])[:6]
        if hourly and not birthdays:
            top = 300
            draw.line((MARGIN, top, WIDTH - MARGIN, top), fill=BLACK, width=2)
            col_w = (WIDTH - 2 * MARGIN) / len(hourly)
            for i, hour in enumerate(hourly):
                cx = MARGIN + col_w * i + col_w / 2
                draw.text((cx, top + 32), _hour(hour["hour"]),
                          font=font(18, "medium"), fill=BLACK, anchor="ms")
                icons.weather(draw, (cx - 26, top + 42, cx + 26, top + 84),
                              hour.get("condition", "cloudy"))
                draw.text((cx, top + 114), f"{round(hour['temp'])}°",
                          font=font(24, "semibold"), fill=BLACK, anchor="ms")

    if birthdays:
        _birthday_banner(draw, birthdays, 310, 436)

    # Footer
    if notice:
        footer, footer_font = notice, font(16, "bold")
        if last_checked is not None:
            footer += f"  ·  last update {_time(last_checked)}"
    else:
        footer, footer_font = "No flights overhead", font(16)
        if last_checked is not None:
            footer += f"  ·  checked {_time(last_checked)}"
    draw.text((MARGIN, HEIGHT - 16), _fit(draw, footer, footer_font, 460), font=footer_font,
              fill=BLACK, anchor="ls")
    if weather and weather.get("location"):
        draw.text((WIDTH - MARGIN, HEIGHT - 16), weather["location"],
                  font=font(16), fill=BLACK, anchor="rs")

    return _to_1bit(image)


# --- screensaver: a picture with a clock bar ---------------------------------

SCREENSAVER_BARS = ("bottom", "top")


def screensaver_size():
    """(width, height) of the picture area above/below the bar."""
    return (WIDTH, HEIGHT - HEADER_H)


def render_screensaver(picture, now, weather=None, caption="", bar="bottom"):
    """A screensaver picture (already 1-bit and screensaver_size(), see
    eink/screensaver.py) with a slim black bar showing the caption, the
    temperature and the clock, at the bottom (or top) of the screen."""
    image, draw = _canvas()
    bar_top = 0 if bar == "top" else HEIGHT - HEADER_H
    picture_top = HEADER_H if bar == "top" else 0
    if picture is not None:
        image.paste(picture.convert("L"), (0, picture_top))
    _header(draw, caption or "", now, weather, top=bar_top)
    return _to_1bit(image)


def render(flights, now, weather=None, layout="list", last_checked=None,
           units="metric", marks="icon", birthdays=None, notice=None,
           picture=None, caption="", bar="bottom"):
    """Pick the screen for the current state. marks: 'icon' or 'wordmark'.
    birthdays: names to celebrate on the idle screen (None = from config).
    notice: footer note for the idle screen (e.g. "Flight data delayed").
    picture: a screensaver picture to show instead of the idle screen, with
    `caption` in its bar (the notice, if any, replaces the caption)."""
    if flights:
        return LAYOUTS[layout](flights, now, weather, units=units, marks=marks)
    if picture is not None:
        return render_screensaver(picture, now, weather, notice or caption, bar)
    return render_idle(now, weather, last_checked, birthdays, notice)
