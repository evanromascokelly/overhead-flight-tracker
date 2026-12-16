"""Render smoke tests and overlap checks for every screen."""

import itertools

import pytest
from conftest import overlaps
from samples import (AIRLINE, BLOCKED, CODESHARE, LONG_NAMES, NO_DETAILS, NOW,
                     PRIVATE, UNKNOWN_ROUTE, flight, weather)

from eink import HEIGHT, WIDTH, render

LAYOUTS = sorted(render.LAYOUTS)
MARKS = ["icon", "wordmark"]
UNITS = ["metric", "imperial"]

FLIGHT_SETS = {
    "0": [],
    "1": [AIRLINE],
    "2": [AIRLINE, CODESHARE],
    "3": [PRIVATE, AIRLINE, BLOCKED],
    "4": [CODESHARE, UNKNOWN_ROUTE, PRIVATE, LONG_NAMES],
    "5": [AIRLINE, CODESHARE, PRIVATE, BLOCKED, UNKNOWN_ROUTE],
    "6 (one dropped)": [AIRLINE, CODESHARE, PRIVATE, BLOCKED, UNKNOWN_ROUTE, LONG_NAMES],
    "blocked first": [BLOCKED, AIRLINE],
    "private first": [PRIVATE],
    "unknown route first": [UNKNOWN_ROUTE, AIRLINE],
    "long names first": [LONG_NAMES, LONG_NAMES, LONG_NAMES],
    "minimal keys": [NO_DETAILS, NO_DETAILS],
    "level and no distance": [flight(vertical_speed=0, distance_km=None, bearing=None)],
}


def assert_frame(image):
    assert image.size == (WIDTH, HEIGHT)
    assert image.mode == "1"


def assert_apart(items, where):
    """No two drawn boxes share any pixels."""
    for a, b in itertools.combinations(items, 2):
        assert not overlaps(a["box"], b["box"]), (
            f"{where}: {a.get('text', a.get('kind'))!r} {a['box']} overlaps "
            f"{b.get('text', b.get('kind'))!r} {b['box']}"
        )


def assert_on_screen(items, where):
    for item in items:
        x0, y0, x1, y1 = item["box"]
        label = item.get("text", item.get("kind"))
        assert 0 <= x0 and x1 <= WIDTH - render.MARGIN + 2, f"{where}: {label!r} off screen"
        assert 0 <= y0 and y1 <= HEIGHT, f"{where}: {label!r} off screen"


# --- smoke --------------------------------------------------------------------


@pytest.mark.parametrize("units", UNITS)
@pytest.mark.parametrize("marks", MARKS)
@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("name", FLIGHT_SETS)
def test_flight_frames(name, layout, marks, units):
    image = render.render(FLIGHT_SETS[name], NOW, weather(), layout, units=units,
                          marks=marks, birthdays=[])
    assert_frame(image)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_layout_functions_with_no_flights(layout):
    assert_frame(render.LAYOUTS[layout]([], NOW))


def test_frame_is_pure_black_and_white():
    image = render.render([AIRLINE, CODESHARE], NOW, weather(), birthdays=[])
    assert sorted(c for _, c in image.convert("L").getcolors()) == [0, 255]


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"weather": weather()},
        {"weather": weather(hourly=False)},
        {"weather": {"temp": None}},
        {"weather": weather(), "last_checked": NOW},
        {"weather": weather(), "birthdays": ["Alex"]},
        {"birthdays": ["Alex", "Sam"]},
    ],
)
def test_idle_frames(kwargs):
    assert_frame(render.render([], NOW, **{"birthdays": [], **kwargs}))


def test_render_dispatch():
    assert render.render([], NOW, birthdays=[]).tobytes() == render.render_idle(
        NOW, birthdays=[]).tobytes()
    assert render.render([AIRLINE], NOW, layout="hero").tobytes() == (
        render.render_flights_hero([AIRLINE], NOW).tobytes())


def test_idle_takes_birthdays_from_config(monkeypatch):
    from eink import birthdays as bday

    plain = render.render_idle(NOW).tobytes()
    monkeypatch.setattr(bday, "CONFIGURED", [("Alex", (NOW.month, NOW.day))])
    assert render.render_idle(NOW).tobytes() != plain
    assert render.render_idle(NOW, birthdays=[]).tobytes() == plain


# --- flight rows --------------------------------------------------------------


def _list_rows(n):
    row_h = (HEIGHT - render.HEADER_H) // 5
    return [(render.HEADER_H + i * row_h, render.HEADER_H + (i + 1) * row_h) for i in range(n)]


def _hero_rows(n):
    top = render.HEADER_H + render.HERO_H + 4
    row_h = (HEIGHT - top) // 4
    return [(render.HEADER_H, render.HEADER_H + render.HERO_H)] + [
        (top + i * row_h, top + (i + 1) * row_h) for i in range(n - 1)
    ]


@pytest.mark.parametrize("units", UNITS)
@pytest.mark.parametrize("marks", MARKS)
@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("name", [k for k, v in FLIGHT_SETS.items() if v])
def test_rows_do_not_overlap(drawn, name, layout, marks, units):
    """Every text and marker in a row (ident, airline, route, arrow, altitude,
    distance, aircraft...) stays clear of the others and on screen."""
    flights = FLIGHT_SETS[name][:5]
    render.render(flights, NOW, weather(), layout, units=units, marks=marks)
    rows = _list_rows(len(flights)) if layout == "list" else _hero_rows(len(flights))
    for i, (top, bottom) in enumerate(rows):
        items = drawn.text_in(top, bottom) + drawn.shapes_in(top, bottom)
        assert items, f"row {i} is empty"
        assert_apart(items, f"row {i}")
        assert_on_screen(items, f"row {i}")


@pytest.mark.parametrize("layout", LAYOUTS)
def test_header(drawn, layout):
    render.render([AIRLINE, CODESHARE], NOW, weather(temp=104), layout)
    header = drawn.text_in(0, render.HEADER_H)
    assert [t["text"] for t in header] == ["OVERHEAD  ·  2 flights nearby", "12:58 PM", "104°"]
    assert_apart(header, "header")
    drawn.texts.clear()
    render.render([AIRLINE], NOW, None, layout)
    assert [t["text"] for t in drawn.text_in(0, render.HEADER_H)] == [
        "OVERHEAD  ·  1 flight nearby", "12:58 PM"]


def _texts(drawn):
    return [t["text"] for t in drawn.texts]


def test_blocked_and_private_rows(drawn):
    render.render([BLOCKED, PRIVATE], NOW, marks="icon")
    texts = _texts(drawn)
    assert "Hidden" in texts
    assert "Private · ID blocked" in texts
    assert "N4821Q" in texts
    assert "Private" in texts


def test_codeshare_row_shows_marketing_number_and_short_name(drawn):
    render.render([CODESHARE], NOW, marks="icon")
    texts = _texts(drawn)
    assert "DL3682" in texts
    assert "Delta" in texts
    drawn.texts.clear()
    render.render([CODESHARE], NOW, marks="wordmark")
    assert "SKW3682" in _texts(drawn)  # callsign beneath the number


@pytest.mark.parametrize("layout", LAYOUTS)
def test_unknown_route(drawn, layout):
    render.render([UNKNOWN_ROUTE, UNKNOWN_ROUTE], NOW, layout=layout)
    assert _texts(drawn).count("Route unknown") == 2


def test_long_names_are_truncated(drawn):
    render.render([LONG_NAMES], NOW)
    assert any(t["text"].endswith("…") for t in drawn.texts)


# --- idle screen ----------------------------------------------------------------


@pytest.mark.parametrize("clock_24h", [False, True])
@pytest.mark.parametrize(
    "now_hm, temp",
    [((12, 58), 104), ((12, 58), -12), ((10, 8), 104), ((10, 8), -40), ((10, 8), 9),
     ((23, 59), -40), ((0, 0), 0)],
)
@pytest.mark.parametrize("birthdays", [[], ["Alex"], ["Alexandra", "Benjamin", "Charlotte"]])
def test_idle_does_not_overlap(monkeypatch, drawn, clock_24h, now_hm, temp, birthdays):
    """Clock, date, temperature (e.g. 104° beside 12:58 PM, or -12°), weather
    icon, forecast strip, birthday banner and footer stay apart."""
    monkeypatch.setattr(render, "CLOCK_24H", clock_24h)
    now = NOW.replace(hour=now_hm[0], minute=now_hm[1])
    image = render.render([], now, weather(temp=temp, label="Thunderstorms"),
                          last_checked=now, birthdays=birthdays)
    assert_frame(image)

    items = drawn.texts + [s for s in drawn.shapes if s["kind"] != "cake"]
    banner_texts = [t for t in drawn.texts if t["text"].startswith("Happy Birthday")
                    or t["text"].endswith("!")]
    # Banner text sits on the banner (not recorded as a box) but clear of the cakes.
    assert_apart([t for t in items if t not in banner_texts], "idle screen")
    for cake in drawn.shapes_in(0, HEIGHT, "cake"):
        for t in banner_texts:
            assert not overlaps(cake["box"], t["box"]), t["text"]
    assert_on_screen(items, "idle screen")


def test_idle_temperature_shrinks_beside_a_wide_clock(drawn):
    render.render([], NOW.replace(hour=10, minute=8), weather(temp=9), birthdays=[])
    roomy = next(t for t in drawn.texts if t["text"] == "9°")["size"]
    drawn.texts.clear()
    render.render([], NOW, weather(temp=104), birthdays=[])
    tight = next(t for t in drawn.texts if t["text"] == "104°")["size"]
    assert tight < roomy


def test_negative_temperature(drawn):
    render.render([], NOW, weather(temp=-12), birthdays=[])
    assert "-12°" in _texts(drawn)


@pytest.mark.parametrize(
    "names, expected",
    [
        (["Alex"], ["Happy Birthday Alex!"]),
        (["Alex", "Sam"], ["Happy Birthday Alex & Sam!"]),
        (["Alexandra", "Benjamin", "Charlotte"],
         ["Happy Birthday", "Alexandra, Benjamin & Charlotte!"]),
    ],
)
def test_birthday_banner_text(drawn, names, expected):
    render.render([], NOW, weather(), birthdays=names)
    texts = _texts(drawn)
    assert [t for t in texts if t in expected] == expected
    # The banner replaces the forecast strip.
    assert "1 PM" not in texts


def test_forecast_strip_without_birthday(drawn):
    render.render([], NOW, weather(), birthdays=[])
    assert {"1 PM", "2 PM", "6 PM"} <= set(_texts(drawn))


@pytest.mark.parametrize("w", [None, "weather"])
def test_idle_notice_replaces_the_footer(drawn, w):
    """A "data delayed" note takes the footer's place, with the last update."""
    image = render.render([], NOW, weather() if w else None, last_checked=NOW.replace(minute=40),
                          birthdays=[], notice="Flight data delayed")
    assert_frame(image)
    texts = _texts(drawn)
    assert "Flight data delayed  ·  last update 12:40 PM" in texts
    assert not any(t.startswith("No flights overhead") for t in texts)
    assert_apart(drawn.texts + drawn.shapes, "idle screen with notice")


def test_idle_footer_without_notice(drawn):
    render.render([], NOW, None, last_checked=NOW, birthdays=[])
    assert "No flights overhead  ·  checked 12:58 PM" in _texts(drawn)


def test_notice_is_ignored_on_the_flights_screen():
    assert render.render([AIRLINE], NOW, notice="Flight data delayed").tobytes() == (
        render.render([AIRLINE], NOW).tobytes())
