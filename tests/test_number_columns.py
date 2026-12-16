"""The altitude / distance block ('▲ 9,880 ft · 10.2 mi SW') lines up across rows."""

import re

import pytest
from PIL import Image, ImageDraw
from samples import AIRLINE, BLOCKED, CODESHARE, LONG_NAMES, NOW, PRIVATE, UNKNOWN_ROUTE, flight

from eink import HEIGHT, WIDTH, render

RIGHT = WIDTH - render.MARGIN
DIRECTIONS = {f" {c}" for c in render.COMPASS}
NUMBER = re.compile(r"^\d+\.\d$")

# Different digit counts, units, climbing/descending/level, 1- and 2-letter directions.
ROWS = [
    flight(altitude=425, vertical_speed=1500, distance_km=0.4, bearing=270),  # W
    flight(altitude=9990, vertical_speed=-900, distance_km=15.95, bearing=225),  # SW
    flight(altitude=12000, vertical_speed=0, distance_km=1.11, bearing=0),  # N
    flight(altitude=4200, vertical_speed=None, distance_km=8.88, bearing=135),  # SE
    flight(altitude=2200, vertical_speed=-256, distance_km=10.0, bearing=90),  # E
]


@pytest.fixture
def draw():
    return ImageDraw.Draw(Image.new("L", (WIDTH, HEIGHT)))


def _pieces(drawn, top=render.HEADER_H):
    texts = [t for t in drawn.texts if t["box"][1] >= top]
    return {
        "alt": [t for t in texts if t["text"].endswith(" ft")],
        "sep": [t for t in texts if t["text"] == "·"],
        "num": [t for t in texts if NUMBER.match(t["text"])],
        "unit": [t for t in texts if t["text"] in (" km", " mi")],
        "dir": [t for t in texts if t["text"] in DIRECTIONS],
        "arrow": [s for s in drawn.shapes if s["kind"] == "vertical_trend" and s["box"][1] >= top],
    }


def _same(values, what, tolerance=0.01):
    assert not values or max(values) - min(values) <= tolerance, f"{what} not aligned: {values}"


def _assert_aligned(p, rows, units):
    assert len(p["alt"]) == len(rows)
    assert len(p["num"]) == len(p["sep"]) == len(p["unit"]) == len(rows)
    _same([t["xy"][0] for t in p["alt"]], "altitudes")
    # Pillow snaps each text's start to whole pixels: right edges may be 1 px apart.
    _same([t["box"][2] for t in p["alt"]], "'ft'", tolerance=1)
    _same([t["xy"][0] for t in p["sep"]], "separators")
    _same([t["xy"][0] for t in p["num"]], "distances")
    _same([t["box"][2] for t in p["num"]], "distance digits", tolerance=1)
    _same([t["xy"][0] for t in p["unit"]], "units")
    assert {t["text"] for t in p["unit"]} == {" mi" if units == "imperial" else " km"}
    _same([t["xy"][0] for t in p["dir"]], "directions")
    _same([(s["box"][0] + s["box"][2]) / 2 for s in p["arrow"]], "arrows")
    assert all(t["anchor"] == "rs" for t in p["alt"] + p["num"])
    assert all(t["anchor"] == "ls" for t in p["unit"] + p["dir"])
    # Everything on a row shares its baseline.
    for row in zip(p["alt"], p["sep"], p["num"], p["unit"]):
        _same([t["xy"][1] for t in row], "baselines")


@pytest.mark.parametrize("units", ["metric", "imperial"])
@pytest.mark.parametrize("marks", ["icon", "wordmark"])
def test_list_columns_line_up(drawn, units, marks):
    render.render(ROWS, NOW, layout="list", units=units, marks=marks)
    p = _pieces(drawn)
    _assert_aligned(p, ROWS, units)
    # All rows or none (the wordmark layout's routes start further right, so
    # wide figures may leave no room for directions there).
    assert len(p["dir"]) in ((5,) if marks == "icon" else (0, 5))
    assert len(p["arrow"]) == 2  # level (|v/s| <= 300 ft/min) and unknown get none
    # The block ends at the right margin.
    assert max(t["box"][2] for t in p["dir"] + p["unit"]) <= RIGHT + 1


@pytest.mark.parametrize("units", ["metric", "imperial"])
@pytest.mark.parametrize("marks", ["icon", "wordmark"])
def test_hero_rows_line_up(drawn, units, marks):
    render.render([AIRLINE] + ROWS[:4], NOW, layout="hero", units=units, marks=marks)
    top = render.HEADER_H + render.HERO_H
    _assert_aligned(_pieces(drawn, top), ROWS[:4], units)


def test_decimal_points_line_up(drawn, draw):
    """With tabular digits every distance's decimal point is at the same x."""
    if not render.HAS_RAQM:
        pytest.skip("tabular digits need Pillow with libraqm")
    render.render(ROWS, NOW, layout="list")
    nums = _pieces(drawn)["num"]
    size = nums[0]["size"]
    points = [t["xy"][0] - render._nlen(draw, t["text"][t["text"].index("."):], size, "medium")
              for t in nums]
    _same(points, "decimal points")
    widths = {render._nlen(draw, d, size, "medium") for d in "0123456789"}
    assert len(widths) == 1


def test_rows_without_distance_keep_altitude_column(drawn):
    rows = [ROWS[0], flight(distance_km=None, bearing=None, altitude=3000)]
    render.render(rows, NOW)
    p = _pieces(drawn)
    _same([t["xy"][0] for t in p["alt"]], "altitudes")
    assert len(p["num"]) == 1


# --- planning the columns ------------------------------------------------------------


def test_direction_column_sized_for_two_letters(draw):
    """The block doesn't move when a flight turns from 'W' to 'SW'."""
    west = render._number_columns(draw, [flight(bearing=270)], "metric", 22, "semibold", RIGHT, 0)
    south_west = render._number_columns(
        draw, [flight(bearing=225)], "metric", 22, "semibold", RIGHT, 0)
    assert west == south_west
    assert west["show_direction"]
    widest = max(render._nlen(draw, f" {c}", 22, "medium") for c in render.COMPASS)
    assert widest == pytest.approx(render._nlen(draw, " NW", 22, "medium"), abs=2)
    assert west["dir_left"] == pytest.approx(RIGHT - widest)


def test_no_direction_column_without_bearings(draw):
    columns = render._number_columns(
        draw, [flight(bearing=None)], "metric", 22, "semibold", RIGHT, 0)
    assert not columns["show_direction"]
    assert columns["dir_left"] == pytest.approx(RIGHT)


def _widths(draw, rows, size=22):
    full = render._number_columns(draw, rows, "metric", size, "semibold", RIGHT, 0)
    bare = render._number_columns(draw, rows, "metric", size, "semibold", RIGHT, RIGHT)
    return full["total"], bare


def test_direction_dropped_before_text_shrinks(draw):
    full, bare = _widths(draw, ROWS)
    # A little short of room: directions go, size stays.
    columns = render._number_columns(draw, ROWS, "metric", 22, "semibold", RIGHT, RIGHT - full + 3)
    assert not columns["show_direction"]
    assert columns["size"] == 22
    # Shorter still: then the text shrinks (still without directions).
    no_dir = render._number_columns(
        draw, [{**f, "bearing": None} for f in ROWS], "metric", 22, "semibold", RIGHT, 0)["total"]
    columns = render._number_columns(
        draw, ROWS, "metric", 22, "semibold", RIGHT, RIGHT - no_dir + 3)
    assert not columns["show_direction"]
    assert columns["size"] < 22
    assert columns["total"] <= no_dir - 3
    # Never below 14 px, however tight.
    assert bare["size"] == 14


def test_directions_dropped_for_all_rows_together(monkeypatch, drawn, draw):
    """When one long route squeezes the block, no row shows a direction, and
    the numbers keep their size."""
    full, _ = _widths(draw, ROWS)
    route_w = render._route(draw, 0, 0, ROWS[0], render.ROUTE_SIZE[False], 26, measure=True)
    # Put the routes where they leave just too little room for the directions.
    rx = RIGHT - full + 4 - 16 - route_w
    monkeypatch.setattr(render, "_row_route_x", lambda compact, marks: rx)
    render.render(ROWS, NOW)
    p = _pieces(drawn)
    assert p["dir"] == []
    assert {t["size"] for t in p["alt"]} == {render.NUMBER_SIZE[False]}
    _assert_aligned(p, ROWS, "metric")


@pytest.mark.parametrize("units", ["metric", "imperial"])
@pytest.mark.parametrize("marks", ["icon", "wordmark"])
@pytest.mark.parametrize("compact", [False, True])
def test_number_block_clears_routes(draw, units, marks, compact):
    rows = [AIRLINE, CODESHARE, PRIVATE, BLOCKED, UNKNOWN_ROUTE, LONG_NAMES] + ROWS
    columns = render._list_columns(draw, rows, units, compact, marks)
    rx = render._row_route_x(compact, marks)
    route_end = max(render._route(draw, rx, 0, render._with_airline(f), render.ROUTE_SIZE[compact],
                                  26, measure=True) for f in rows)
    assert RIGHT - columns["total"] >= route_end + 16
