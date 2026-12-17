"""utilities/overhead_fr24: FR24 responses -> flight dicts, with a stub API.

Fixtures in fixtures/fr24/ hold a raw feed row (as FR24's feed.js returns it)
and the flight-details response, trimmed and anonymised.
"""

import json
import os

import pytest
from conftest import FIXTURES
from samples import NOW

pytest.importorskip("FlightRadarAPI")
from FlightRadarAPI.entities.flight import Flight  # noqa: E402

from eink import render  # noqa: E402
from utilities import overhead_fr24 as fr24  # noqa: E402

HOME = (47.6062, -122.3321)  # downtown Seattle
ZONE = {"tl_y": 47.75, "tl_x": -122.55, "br_y": 47.45, "br_x": -122.10}


def load(name):
    with open(os.path.join(FIXTURES, "fr24", f"{name}.json")) as f:
        data = json.load(f)
    return Flight(data["id"], data["feed"]), data["details"]


class StubAPI:
    """Stands in for FlightRadar24API: serves fixtures, records calls."""

    def __init__(self, flights, details):
        self.flights = flights
        self.details = details
        self.detail_calls = []
        self.bounds = None

    def get_bounds(self, zone):
        return "{tl_y},{br_y},{tl_x},{br_x}".format(**zone)

    def get_flights(self, bounds=None):
        self.bounds = bounds
        return list(self.flights)

    def get_flight_details(self, flight):
        self.detail_calls.append(flight.id)
        return self.details[flight.id]

    def get_airline_logo(self, iata, icao):
        raise AssertionError("no logo downloads in tests")


@pytest.fixture
def overhead(monkeypatch):
    """An Overhead wired to a StubAPI; call it with fixture names."""
    monkeypatch.setattr(fr24, "sleep", lambda s: None)
    monkeypatch.setattr(fr24, "ensure_icon", lambda iata, icao: None)

    def make(names=(), flights=(), **kwargs):
        loaded = [load(n) for n in names]
        all_flights = [f for f, _ in loaded] + list(flights)
        details = {f.id: d for f, d in loaded}
        monkeypatch.setattr(fr24, "FlightRadar24API", lambda: StubAPI(all_flights, details))
        kwargs = {"zone": ZONE, "home": HOME, "min_altitude": 0, "max_altitude": 10000,
                  "logo_dir": None, **kwargs}
        return fr24.Overhead(**kwargs)

    return make


def entry(overhead, name):
    o = overhead([name])
    o.refresh()
    assert o.error is None
    (data,) = o.data
    return data


def test_airline_flight(overhead):
    e = entry(overhead, "airline")
    assert e["callsign"] == "ASA1074"
    assert e["number"] == "AS1074"
    assert e["registration"] == "N500XA"
    assert e["aircraft_code"] == "B738"
    assert e["plane"] == "Boeing 737-890"
    assert (e["airline_icao"], e["airline_iata"], e["airline_name"]) == (
        "ASA", "AS", "Alaska Airlines")
    assert (e["origin"], e["destination"]) == ("SFO", "SEA")
    assert (e["origin_name"], e["destination_name"]) == ("San Francisco", "Seattle")
    assert e["private"] is False and e["blocked"] is False
    assert (e["altitude"], e["vertical_speed"], e["heading"], e["ground_speed"]) == (
        4200, -704, 5, 255)
    # 47.6205, -122.3493 is ~2 km north-west of HOME
    assert e["distance_km"] == pytest.approx(2.05, abs=0.05)
    assert e["bearing"] == pytest.approx(321, abs=2)
    assert render._distance_parts(e, "metric") == ("2.0", "km", "NW")


def test_codeshare_skywest_delta(overhead):
    """Operated by SkyWest (callsign SKW...), sold as Delta (DL number)."""
    e = entry(overhead, "codeshare_skywest_delta")
    assert e["callsign"] == "SKW3682"
    assert e["number"] == "DL3682"
    assert (e["airline_icao"], e["airline_iata"], e["airline_name"]) == ("DAL", "DL", "Delta")
    assert (e["origin"], e["destination"]) == ("SEA", "YVR")
    assert e["destination_name"] == "Vancouver"
    assert e["plane"] == "Embraer E175LR"
    assert e["private"] is False


def test_private_ga_flight(overhead):
    e = entry(overhead, "private_ga")
    assert e["callsign"] == "N4821Q"
    assert e["registration"] == "N4821Q"
    assert e["number"] == ""
    assert e["airline_icao"] == "" and e["airline_iata"] == ""  # feed says "N/A"
    assert e["airline_name"] == ""  # not "Private owner"
    assert e["private"] is True and e["blocked"] is False
    assert (e["origin"], e["destination"]) == ("BFI", "")
    assert (e["origin_name"], e["destination_name"]) == ("Seattle", "")
    assert e["plane"] == "Cessna 150F"


def test_owner_blocked_flight(overhead):
    e = entry(overhead, "blocked")
    # The feed's callsign is the aircraft type, not an identity.
    assert e["callsign"] == "" and e["number"] == "" and e["registration"] == ""
    assert e["aircraft_code"] == "GLF5"
    assert e["plane"] == "Gulfstream G550"
    assert e["blocked"] is True and e["private"] is True
    assert e["airline_name"] == ""
    assert (e["origin"], e["destination"], e["origin_name"]) == ("", "", "")


def test_entries_render(overhead, drawn):
    o = overhead(["airline", "codeshare_skywest_delta", "private_ga", "blocked"])
    o.refresh()
    flights = o.data
    assert len(flights) == 4
    for layout in render.LAYOUTS:
        image = render.render(flights, NOW, layout=layout)
        assert image.size == (800, 480)
    texts = [t["text"] for t in drawn.texts]
    assert {"AS1074", "DL3682", "N4821Q", "Hidden", "Route unknown"} <= set(texts)


def test_only_bounding_box_sent_and_details_rate_limited(overhead):
    o = overhead(["airline", "private_ga"], max_flights=1)
    o.refresh()
    api = o._api
    assert api.bounds == "47.75,47.45,-122.55,-122.1"
    assert len(api.detail_calls) == 1  # max_flights


def feed_flight(fid, lat, lon, altitude, on_ground=0):
    row = ["", lat, lon, 0, altitude, 150, "", "", "C172", "N1" + fid[-3:], 0, "BFI", "",
           "", on_ground, 0, "N1" + fid[-3:], 0, ""]
    return Flight(fid, row)


def test_altitude_and_ground_filter(overhead, monkeypatch):
    flights = [
        feed_flight("3b000001", 47.61, -122.33, 9000),
        feed_flight("3b000002", 47.61, -122.33, 12000),  # above max
        feed_flight("3b000003", 47.61, -122.33, 0, on_ground=1),
        feed_flight("3b000004", 47.61, -122.33, 300),  # below min
    ]
    o = overhead(flights=flights, min_altitude=500)
    monkeypatch.setattr(o._api, "details", {f.id: {} for f in flights})
    o.refresh()
    assert o._api.detail_calls == ["3b000001"]


def test_closer_flight_sorts_first_regardless_of_altitude(overhead, monkeypatch):
    """Regression: home's third element used to be read as a radius from the
    Earth's centre, so flights were effectively sorted by altitude."""
    high_near = feed_flight("3b000010", 47.6152, -122.3321, 9000)  # ~1 km N
    low_far = feed_flight("3b000011", 47.6962, -122.3321, 500)  # ~10 km N
    o = overhead(flights=[low_far, high_near], home=(47.6062, -122.3321, 0.018))
    monkeypatch.setattr(o._api, "details", {"3b000010": {}, "3b000011": {}})
    o.refresh()
    assert o._api.detail_calls == ["3b000010", "3b000011"]
    near, far = o.data
    assert near["distance_km"] == pytest.approx(1.0, abs=0.05)
    assert far["distance_km"] == pytest.approx(10.0, abs=0.1)


def test_distance_from_flight_to_home():
    f = feed_flight("3b000020", 47.6062, -122.3321, 10000)
    # Directly overhead: the distance is the height (10,000 ft = 3.048 km).
    assert fr24.distance_from_flight_to_home(f, HOME) == pytest.approx(3.048, abs=1e-3)
    assert fr24.distance_from_flight_to_home(f, (*HOME, 0.018)) == pytest.approx(3.048, abs=1e-3)
    assert fr24.distance_from_flight_to_home(object(), HOME) == 1e6


@pytest.mark.parametrize(
    "to, bearing",
    [((47.7, -122.3321), 0), ((47.6062, -122.2), 90), ((47.5, -122.3321), 180),
     ((47.6062, -122.45), 270)],
)
def test_bearing(to, bearing):
    assert fr24.bearing_deg(*HOME, *to) == pytest.approx(bearing, abs=0.1)


def test_ground_distance():
    # One degree of latitude is ~111.2 km.
    assert fr24.ground_distance_km(47.0, -122.0, 48.0, -122.0) == pytest.approx(111.19, abs=0.01)


@pytest.mark.parametrize(
    "value, cleaned",
    [(None, ""), ("", ""), ("N/A", ""), ("none", ""), ("  SEA ", "SEA"), (0, "0"), (123, "123")],
)
def test_clean_field(value, cleaned):
    assert fr24._clean_field(value) == cleaned


def test_errors_are_reported_not_raised(overhead, monkeypatch):
    o = overhead()

    def boom(bounds=None):
        raise RuntimeError("feed down")

    monkeypatch.setattr(o._api, "get_flights", boom)
    o.refresh()
    assert isinstance(o.error, RuntimeError)
    assert not o.processing and not o.new_data


def test_background_grab(overhead):
    o = overhead(["airline"])
    assert o.grab_data()
    assert o.wait(timeout=5)
    assert o.new_data
    assert [f["callsign"] for f in o.data] == ["ASA1074"]
    assert not o.new_data


@pytest.mark.parametrize("error", [PermissionError("read-only"), TypeError("bad logo")])
def test_artwork_failure_keeps_flight_once(overhead, monkeypatch, error):
    """Icons are cosmetic: a failure caching one keeps the flight, exactly once."""
    def broken(iata, icao):
        raise error

    monkeypatch.setattr(fr24, "ensure_icon", broken)
    o = overhead(["airline"])
    o.refresh()
    assert o.error is None
    assert len(o.data) == 1
