"""utilities/overhead_tar1090: a receiver's aircraft.json + adsb.im routes ->
flight dicts, with the HTTP layer stubbed.

Fixtures in fixtures/tar1090/: aircraft.json (made-up aircraft around
Seattle, including ones every filter should drop) and routes.json (an
adsb.im routeset response for the airline flights in it).
"""

import json
import os
import urllib.error

import pytest
from conftest import FIXTURES
from samples import NOW

from eink import render
from utilities import overhead_tar1090 as tar1090

HOME = (47.6062, -122.3321)  # downtown Seattle
ZONE = {"tl_y": 47.75, "tl_x": -122.55, "br_y": 47.45, "br_x": -122.10}
URL = "http://receiver.local/tar1090/data/aircraft.json"


def fixture(name):
    with open(os.path.join(FIXTURES, "tar1090", name)) as f:
        return json.load(f)


class StubHTTP:
    """Stands in for _get_json: serves the receiver and route API, records calls."""

    def __init__(self, aircraft=None, routes=None):
        self.aircraft = fixture("aircraft.json") if aircraft is None else aircraft
        self.routes = fixture("routes.json")["response"] if routes is None else routes
        self.feed_calls = []
        self.route_calls = []  # the callsigns asked for, per request

    def __call__(self, url, payload=None):
        if url == tar1090.ROUTE_API:
            self.route_calls.append([p["callsign"] for p in payload["planes"]])
            if isinstance(self.routes, Exception):
                raise self.routes
            asked = set(self.route_calls[-1])
            return [r for r in self.routes if r["callsign"] in asked]
        self.feed_calls.append(url)
        if isinstance(self.aircraft, Exception):
            raise self.aircraft
        return self.aircraft


@pytest.fixture
def overhead(monkeypatch):
    """An Overhead wired to a StubHTTP; returns (overhead, stub)."""
    icons = []
    monkeypatch.setattr(tar1090, "ensure_icon", lambda iata, icao: icons.append((iata, icao)))

    def make(stub=None, **kwargs):
        stub = stub or StubHTTP()
        monkeypatch.setattr(tar1090, "_get_json", stub)
        kwargs = {"zone": ZONE, "home": HOME, "min_altitude": 0, "max_altitude": 10000,
                  "url": URL, **kwargs}
        o = tar1090.Overhead(**kwargs)
        o.icons = icons
        return o, stub

    return make


def fetch(overhead, **kwargs):
    o, stub = overhead(**kwargs)
    o.refresh()
    assert o.error is None
    return {f["registration"]: f for f in o.data}


def test_airline_flight(overhead):
    e = fetch(overhead)["N500XA"]
    assert e["callsign"] == "ASA1074"
    assert e["number"] == "AS1074"
    assert e["aircraft_code"] == "B738"
    assert e["plane"] == "Boeing 737-800"
    assert (e["airline_icao"], e["airline_iata"], e["airline_name"]) == (
        "ASA", "AS", "Alaska Airlines")
    assert (e["origin"], e["destination"]) == ("SFO", "SEA")
    assert (e["origin_name"], e["destination_name"]) == ("San Francisco", "Seattle")
    assert e["private"] is False and e["blocked"] is False
    assert (e["altitude"], e["vertical_speed"], e["heading"], e["ground_speed"]) == (
        4200, -704, 5.1, 255.2)
    # Same position as the FR24 fixture: ~2 km north-west of HOME.
    assert e["distance_km"] == pytest.approx(2.05, abs=0.05)
    assert e["bearing"] == pytest.approx(321, abs=2)
    assert render._distance_parts(e, "metric") == ("2.0", "km", "NW")


def test_regional_flight(overhead):
    e = fetch(overhead)["N600XB"]
    assert e["number"] == "OO3682"
    assert (e["airline_icao"], e["airline_iata"], e["airline_name"]) == ("SKW", "OO", "SkyWest")
    assert (e["origin"], e["destination"], e["destination_name"]) == ("SEA", "YVR", "Vancouver")
    assert e["plane"] == "Embraer ERJ-170-200 LR"


def test_unknown_route_falls_back_to_callsign(overhead):
    e = fetch(overhead)["N700XC"]
    assert e["callsign"] == "QXE2064"
    assert e["number"] == "QXE2064"  # adsb.im said "unknown"
    assert (e["origin"], e["destination"], e["origin_name"]) == ("", "", "")
    assert e["airline_name"] == "Horizon Air" and e["private"] is False
    assert e["plane"] == "De Havilland Canada DHC-8-400"
    # No track or baro_rate in the message: true heading and geometric rate.
    assert (e["heading"], e["vertical_speed"]) == (180.0, -960)


def test_private_ga_flight(overhead):
    e = fetch(overhead)["N4821Q"]
    assert e["callsign"] == "N4821Q" and e["number"] == "N4821Q"
    assert e["private"] is True and e["blocked"] is False
    assert (e["airline_icao"], e["airline_iata"], e["airline_name"]) == ("", "", "")
    assert e["plane"] == "Cessna 150"  # mixed case is kept as is
    assert (e["origin"], e["destination"]) == ("", "")


def test_no_callsign(overhead):
    e = fetch(overhead)["N12345"]
    assert e["callsign"] == "" and e["number"] == ""
    assert e["private"] is True
    assert render._ident(e) == "N12345"
    assert (e["aircraft_code"], e["category"]) == ("R44", "A7")  # a helicopter


@pytest.mark.parametrize(
    "callsign, private",
    [("ASA1074", False), ("RYR4LT", False), ("N4821Q", True), ("N123AB", True),
     ("CGABC", True), ("GBXYZ", True), ("", True), (None, True)],
)
def test_is_private(callsign, private):
    assert tar1090.is_private(callsign) is private


def test_filters_and_nearest_first(overhead):
    o, _ = overhead()
    o.refresh()
    # Dropped: on the ground, no position, outside the zone, too high, stale position.
    assert [f["registration"] for f in o.data] == [
        "N500XA", "N12345", "N600XB", "N4821Q", "N700XC"]
    distances = [f["distance_km"] for f in o.data]
    assert distances == sorted(distances)


def test_altitude_limits_and_max_flights(overhead):
    o, _ = overhead(min_altitude=1000, max_altitude=5000)
    o.refresh()
    assert [f["registration"] for f in o.data] == ["N500XA", "N4821Q"]
    o, _ = overhead(max_flights=2)
    o.refresh()
    assert [f["registration"] for f in o.data] == ["N500XA", "N12345"]


def aircraft(hex_, lat, lon, alt, callsign="N1"):
    return {"hex": hex_, "flight": callsign, "r": hex_.upper(), "alt_baro": alt,
            "lat": lat, "lon": lon, "seen_pos": 0.5}


def test_closer_flight_sorts_first_regardless_of_altitude(overhead):
    """Regression: home's third element used to be read as a radius from the
    Earth's centre, so flights were effectively sorted by altitude."""
    feed = {"aircraft": [
        aircraft("a00020", 47.6962, -122.3321, 500),  # ~10 km N, low
        aircraft("a00021", 47.6152, -122.3321, 9000),  # ~1 km N, high
    ]}
    o, _ = overhead(StubHTTP(aircraft=feed, routes=[]), home=(*HOME, 0.018))
    o.refresh()
    near, far = o.data
    assert near["registration"] == "A00021"
    assert near["distance_km"] == pytest.approx(1.0, abs=0.05)
    assert far["distance_km"] == pytest.approx(10.0, abs=0.1)


def test_routes_batched_and_cached(overhead):
    o, stub = overhead()
    o.refresh()
    # One request, airline callsigns only (no GA, no blank callsigns).
    assert stub.route_calls == [["ASA1074", "SKW3682", "QXE2064"]]
    o.refresh()
    o.refresh()
    assert len(stub.route_calls) == 1  # found routes and misses are both cached
    assert stub.feed_calls == [URL] * 3


def test_route_cache_expires(overhead, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(tar1090, "monotonic", lambda: clock[0])
    o, stub = overhead()
    o.refresh()
    clock[0] += tar1090.ROUTE_MISS_TTL + 1
    o.refresh()
    assert stub.route_calls[-1] == ["QXE2064"]  # the miss is asked about again
    clock[0] += tar1090.ROUTE_CACHE_TTL
    o.refresh()
    assert stub.route_calls[-1] == ["ASA1074", "SKW3682", "QXE2064"]


def test_route_api_failure_backs_off(overhead, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(tar1090, "monotonic", lambda: clock[0])
    stub = StubHTTP(routes=urllib.error.URLError("route API down"))
    o, _ = overhead(stub)
    o.refresh()
    assert o.error is None  # flights still shown, without routes
    e = {f["registration"]: f for f in o.data}["N500XA"]
    assert (e["origin"], e["number"]) == ("", "ASA1074")
    o.refresh()
    assert len(stub.route_calls) == 1  # left alone for a while
    clock[0] += tar1090.ROUTE_RETRY_AFTER + 1
    stub.routes = fixture("routes.json")["response"]
    o.refresh()
    assert len(stub.route_calls) == 2
    e = {f["registration"]: f for f in o.data}["N500XA"]
    assert (e["origin"], e["number"]) == ("SFO", "AS1074")


def test_icons_requested_like_fr24(overhead):
    o, _ = overhead()
    o.refresh()
    assert ("AS", "ASA") in o.icons and ("OO", "SKW") in o.icons
    assert ("", "") in o.icons  # private flights: ensure_icon ignores them


def test_entries_render(overhead, drawn):
    o, _ = overhead()
    o.refresh()
    flights = o.data
    for layout in render.LAYOUTS:
        image = render.render(flights[:4], NOW, layout=layout)
        assert image.size == (800, 480)
    texts = [t["text"] for t in drawn.texts]
    assert {"AS1074", "OO3682", "N4821Q", "N12345"} <= set(texts)


@pytest.mark.parametrize(
    "url, full",
    [("http://r.local/tar1090/data/aircraft.json", "http://r.local/tar1090/data/aircraft.json"),
     ("http://r.local/tar1090/", "http://r.local/tar1090/data/aircraft.json"),
     ("http://r.local:8080", "http://r.local:8080/data/aircraft.json")],
)
def test_aircraft_url(url, full):
    assert tar1090.aircraft_url(url) == full


def test_url_required(overhead, monkeypatch):
    from eink import settings

    monkeypatch.setattr(settings, "TAR1090_URL", None)
    o, stub = overhead(url=None)
    o.refresh()
    assert isinstance(o.error, ValueError)
    assert stub.feed_calls == []


def test_errors_are_reported_not_raised(overhead):
    o, _ = overhead(StubHTTP(aircraft=urllib.error.URLError("no route to host")))
    o.refresh()
    assert isinstance(o.error, urllib.error.URLError)
    assert not o.processing and not o.new_data and o.data_is_empty


def test_background_grab(overhead):
    o, _ = overhead()
    assert o.grab_data()
    assert o.wait(timeout=5)
    assert o.new_data
    assert o.data[0]["callsign"] == "ASA1074"
    assert not o.new_data


def test_icon_failure_keeps_flights(overhead, monkeypatch):
    """A read-only or full disk while saving an icon mustn't lose the flights."""
    def broken(iata, icao):
        raise PermissionError("read-only")

    monkeypatch.setattr(tar1090, "ensure_icon", broken)
    o, _ = overhead()
    o.refresh()
    assert o.error is None
    assert o.data


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd?.json", "ftp://r.local/aircraft.json", "r.local:8080", "http://"]
)
def test_aircraft_url_only_http(url):
    with pytest.raises(ValueError):
        tar1090.aircraft_url(url)
