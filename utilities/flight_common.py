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
