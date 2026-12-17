"""Helpers shared by the flight data sources (overhead_fr24, overhead_tar1090)."""

import math

EARTH_RADIUS_KM = 6371
FEET_TO_KM = 0.0003048
BLANK_FIELDS = ["", "N/A", "NONE"]


def clean_field(value):
    """Strip a text field; None and placeholders like "N/A" become ""."""
    if value is None:
        return ""

    try:
        value = value.strip()
    except AttributeError:
        value = str(value).strip()

    if value.upper() in BLANK_FIELDS:
        return ""

    return value


def ground_distance_km(lat1, lon1, lat2, lon2):
    """Great-circle (haversine) distance."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def bearing_deg(lat1, lon1, lat2, lon2):
    """Initial compass bearing from point 1 to point 2."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def slant_distance_km(home, lat, lon, altitude_ft):
    """Straight-line distance (km) from home to an aircraft, altitude included.

    Only home's latitude/longitude are used: its third element (if any) is
    not a radius from the Earth's centre.
    """
    ground = ground_distance_km(home[0], home[1], lat, lon)
    return math.hypot(ground, FEET_TO_KM * altitude_ft)


def in_zone(lat, lon, zone):
    """True if the point is inside the bounding box {tl_y, tl_x, br_y, br_x}."""
    return zone["br_y"] <= lat <= zone["tl_y"] and zone["tl_x"] <= lon <= zone["br_x"]


MILES_PER_DEGREE_LAT = 69.09  # EARTH_RADIUS_KM / 1.609344 * pi / 180
CORNER_KEYS = ("tl_y", "tl_x", "br_y", "br_x")
DEFAULT_ZONE_MILES = 10
ZONE_DECIMALS = 2  # a miles-form box's corners, ~1 km


def zone_box(zone, home=None):
    """ZONE_HOME, in any of its accepted forms, as {tl_y, tl_x, br_y, br_x}.

    The forms:
      {"tl_y": .., "tl_x": .., "br_y": .., "br_x": ..}   four corners (degrees)
      {"center": (lat, lon), "width_mi": .., "height_mi": ..}
      {"top_left": (lat, lon), "width_mi": .., "height_mi": ..}

    In the miles forms, "center" defaults to home (LOCATION_HOME) and each
    size to DEFAULT_ZONE_MILES, so {} is a 10 x 10 mi box centred on home.
    Its corners are rounded outward to 2 decimal places (~1 km), so the box
    is up to about 0.7 mi bigger each way and its centre is only near home.
    Four corners are used exactly as given.
    A bad ZONE_HOME raises ValueError naming what's wrong.
    """
    if not isinstance(zone, dict):
        raise ValueError(f"ZONE_HOME must be a dict, not {zone!r}")

    if any(key in zone for key in CORNER_KEYS):
        missing = [key for key in CORNER_KEYS if key not in zone]
        extra = sorted(set(zone) - set(CORNER_KEYS))
        if missing or extra:
            raise ValueError(
                f"ZONE_HOME corners need exactly {', '.join(CORNER_KEYS)}"
                + (f"; missing {', '.join(missing)}" if missing else "")
                + (f"; unexpected {', '.join(extra)}" if extra else ""))
        box = {key: float(zone[key]) for key in CORNER_KEYS}
        if not (box["br_y"] < box["tl_y"] and box["tl_x"] < box["br_x"]):
            raise ValueError(
                "ZONE_HOME: the top-left corner must be north-west of the "
                f"bottom-right one, got {zone!r}")
        return box

    extra = sorted(set(zone) - {"center", "top_left", "width_mi", "height_mi"})
    if extra:
        raise ValueError(f"ZONE_HOME: unexpected {', '.join(extra)}")
    if "center" in zone and "top_left" in zone:
        raise ValueError("ZONE_HOME: give either center or top_left, not both")

    width = float(zone.get("width_mi", DEFAULT_ZONE_MILES))
    height = float(zone.get("height_mi", DEFAULT_ZONE_MILES))
    if width <= 0 or height <= 0:
        raise ValueError("ZONE_HOME: width_mi and height_mi must be more than 0")

    d_lat = height / MILES_PER_DEGREE_LAT
    if "top_left" in zone:
        top, left = (float(v) for v in zone["top_left"][:2])
        mid_lat = top - d_lat / 2
    else:
        anchor = zone.get("center", home)
        if anchor is None:
            raise ValueError("ZONE_HOME: give center or top_left (no home point to centre on)")
        mid_lat, mid_lon = (float(v) for v in anchor[:2])
        top = mid_lat + d_lat / 2

    if not -85 <= mid_lat <= 85:
        raise ValueError(f"ZONE_HOME: latitude {mid_lat} is out of range")
    # Width is measured along the box's middle latitude.
    d_lon = width / (MILES_PER_DEGREE_LAT * math.cos(math.radians(mid_lat)))
    if "top_left" not in zone:
        left = mid_lon - d_lon / 2

    # Corners go to FlightRadar24. Rounded outward to 2 decimals (~1 km, as
    # the weather request), so a box centred on home doesn't give home away
    # to the metre, and the box only ever grows.
    return {
        "tl_y": _round_out(top, up=True),
        "tl_x": _round_out(left, up=False),
        "br_y": _round_out(top - d_lat, up=False),
        "br_x": _round_out(left + d_lon, up=True),
    }


def _round_out(value, up):
    """value to ZONE_DECIMALS places, rounding up or down (not to nearest)."""
    scale = 10 ** ZONE_DECIMALS
    # round() first, so 47.68 * 100 = 4768.000000000001 isn't pushed to 4769.
    scaled = round(value * scale, 6)
    return round((math.ceil(scaled) if up else math.floor(scaled)) / scale, ZONE_DECIMALS)
