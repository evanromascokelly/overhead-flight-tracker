"""ZONE_HOME in its three forms (utilities.flight_common.zone_box)."""

import pytest

from utilities.flight_common import ground_distance_km, in_zone, zone_box

HOME = [47.6062, -122.3321, 0]  # downtown Seattle
CORNERS = {"tl_y": 47.68, "tl_x": -122.45, "br_y": 47.54, "br_x": -122.25}
KM_PER_MILE = 1.609344


def size_mi(box):
    """Width along the middle latitude and height, in miles."""
    mid = (box["tl_y"] + box["br_y"]) / 2
    width = ground_distance_km(mid, box["tl_x"], mid, box["br_x"]) / KM_PER_MILE
    height = ground_distance_km(box["tl_y"], box["tl_x"], box["br_y"], box["tl_x"]) / KM_PER_MILE
    return width, height


def test_corners_pass_through():
    assert zone_box(CORNERS, HOME) == CORNERS


def assert_size(box, width, height):
    """At least the size asked for, and at most 0.01 degree more each way."""
    got_w, got_h = size_mi(box)
    assert width - 1e-6 <= got_w <= width + 1.05 and height - 1e-6 <= got_h <= height + 1.4


def assert_two_decimals(box):
    assert all(round(v, 2) == v for v in box.values())


def test_default_is_ten_miles_around_home():
    box = zone_box({}, HOME)
    assert_size(box, 10, 10)
    assert_two_decimals(box)
    assert (box["tl_y"] + box["br_y"]) / 2 == pytest.approx(HOME[0], abs=0.01)
    assert (box["tl_x"] + box["br_x"]) / 2 == pytest.approx(HOME[1], abs=0.01)


def test_rounding_hides_home():
    # Two homes ~100 m apart give the same box: it doesn't pinpoint either.
    near = [HOME[0] + 0.0004, HOME[1] + 0.0006]
    assert zone_box({}, HOME) == zone_box({}, near)


def test_rounding_only_grows_the_box():
    exact_lat = 10 / 69.09 / 2
    box = zone_box({}, HOME)
    assert box["tl_y"] >= HOME[0] + exact_lat and box["br_y"] <= HOME[0] - exact_lat


def test_round_numbers_stay_put():
    # 47.68 * 100 is 4768.000000000001 in floating point: not rounded up to 47.69.
    box = zone_box({"top_left": (47.68, -122.45), "width_mi": 9.3, "height_mi": 9.6}, None)
    assert (box["tl_y"], box["tl_x"]) == (47.68, -122.45)


def test_centre_and_size():
    box = zone_box({"center": (47.65, -122.35), "width_mi": 6, "height_mi": 4}, HOME)
    assert_size(box, 6, 4)
    assert_two_decimals(box)
    assert in_zone(47.65, -122.35, box) and not in_zone(*HOME[:2], box)


def test_top_left_and_size():
    box = zone_box({"top_left": [47.7, -122.5], "width_mi": 8, "height_mi": 5}, None)
    assert (box["tl_y"], box["tl_x"]) == (47.7, -122.5)
    assert_size(box, 8, 5)
    assert_two_decimals(box)


def test_corners_keep_their_precision():
    corners = {"tl_y": 47.6812, "tl_x": -122.4523, "br_y": 47.5431, "br_x": -122.2509}
    assert zone_box(corners, HOME) == corners


@pytest.mark.parametrize("zone", [
    {"tl_y": 47.68, "tl_x": -122.45, "br_y": 47.54},  # a corner missing
    {**CORNERS, "width_mi": 5},  # forms mixed
    {"tl_y": 47.54, "tl_x": -122.45, "br_y": 47.68, "br_x": -122.25},  # upside down
    {"center": (47.6, -122.3), "top_left": (47.7, -122.4)},
    {"width_mi": 0},
    {"width_miles": 5},
    [47.68, -122.45, 47.54, -122.25],
])
def test_bad_zones_are_refused(zone):
    with pytest.raises(ValueError, match="ZONE_HOME"):
        zone_box(zone, HOME)


def test_centre_needs_a_home():
    with pytest.raises(ValueError, match="center or top_left"):
        zone_box({"width_mi": 5}, None)
