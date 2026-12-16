from datetime import datetime

import pytest

from eink import render


@pytest.mark.parametrize(
    "hour, minute, twelve, twenty_four",
    [
        (0, 5, "12:05 AM", "00:05"),
        (9, 0, "9:00 AM", "09:00"),
        (11, 59, "11:59 AM", "11:59"),
        (12, 58, "12:58 PM", "12:58"),
        (18, 12, "6:12 PM", "18:12"),
        (23, 1, "11:01 PM", "23:01"),
    ],
)
def test_time(monkeypatch, hour, minute, twelve, twenty_four):
    t = datetime(2026, 12, 16, hour, minute)
    assert render._time(t) == twelve
    monkeypatch.setattr(render, "CLOCK_24H", True)
    assert render._time(t) == twenty_four


@pytest.mark.parametrize(
    "hour, twelve, twenty_four",
    [(0, "12 AM", "00:00"), (7, "7 AM", "07:00"), (12, "12 PM", "12:00"), (15, "3 PM", "15:00")],
)
def test_forecast_hour(monkeypatch, hour, twelve, twenty_four):
    assert render._hour(hour) == twelve
    monkeypatch.setattr(render, "CLOCK_24H", True)
    assert render._hour(hour) == twenty_four


def test_date(monkeypatch):
    d = datetime(2026, 12, 6)
    assert render._date(d) == "December 6, 2026"
    monkeypatch.setattr(render, "DATE_DAY_FIRST", True)
    assert render._date(d) == "6 December 2026"


@pytest.mark.parametrize(
    "name, short",
    [
        ("Alaska Airlines", "Alaska"),
        ("United Airlines", "United"),
        ("Delta Air Lines", "Delta"),
        ("British Airways", "British Airways"),
        ("Delta", "Delta"),
        ("Airlines", "Airlines"),
        ("", ""),
    ],
)
def test_short_airline(name, short):
    assert render._short_airline(name) == short


@pytest.mark.parametrize(
    "ft, text", [(None, ""), (0, "0 ft"), (10004, "10,000 ft"), (433, "430 ft"), (9876, "9,880 ft")]
)
def test_altitude(ft, text):
    assert render._altitude(ft) == text


@pytest.mark.parametrize(
    "bearing, direction",
    [(0, "N"), (22, "N"), (23, "NE"), (180, "S"), (225, "SW"), (337.6, "N"), (359.9, "N")],
)
def test_distance_parts_direction(bearing, direction):
    assert render._distance_parts({"distance_km": 1, "bearing": bearing}, "metric")[2] == direction


def test_distance_parts_units():
    flight = {"distance_km": 16.4, "bearing": 225}
    assert render._distance_parts(flight, "metric") == ("16.4", "km", "SW")
    assert render._distance_parts(flight, "imperial") == ("10.2", "mi", "SW")
    assert render._distance_parts({"distance_km": 3}, "metric") == ("3.0", "km", "")
    assert render._distance_parts({}, "metric") == ("", "", "")


def test_ident_and_subline():
    airline = {"number": "AS1074", "callsign": "ASA1074", "registration": "N500XA"}
    assert render._ident(airline) == "AS1074"
    assert render._subline(airline) == "ASA1074"
    ga = {"number": "", "callsign": "N4821Q", "registration": "N4821Q"}
    assert render._ident(ga) == "N4821Q"
    assert render._subline(ga) == ""
    blocked = {"blocked": True, "callsign": "", "number": "", "registration": ""}
    assert render._ident(blocked) == "Hidden"
    assert render._subline(blocked) == "ID blocked"
    assert render._ident({}) == "—"


def test_with_airline_fills_from_callsign():
    flight = render._with_airline({"callsign": "BAW49"})
    assert flight["airline_icao"] == "BAW"
    assert flight["airline_name"] == "British Airways"
    assert flight["private"] is False
    assert render._with_airline({"callsign": "N4821Q"})["private"] is True
    # A source that already decided is left alone.
    explicit = {"callsign": "N4821Q", "private": False, "airline_name": "Example Air"}
    assert render._with_airline(explicit) is explicit


def test_header_uses_clock_setting(monkeypatch, drawn):
    now = datetime(2026, 12, 16, 18, 12)
    render.render([{"callsign": "ASA1074"}], now)
    assert "6:12 PM" in [t["text"] for t in drawn.texts]
    drawn.texts.clear()
    monkeypatch.setattr(render, "CLOCK_24H", True)
    render.render([{"callsign": "ASA1074"}], now)
    assert "18:12" in [t["text"] for t in drawn.texts]


def test_idle_uses_date_and_clock_settings(monkeypatch, drawn):
    now = datetime(2026, 12, 16, 18, 12)
    render.render([], now, birthdays=[])
    texts = [t["text"] for t in drawn.texts]
    assert {"6:12", "PM", "Wednesday", "December 16, 2026"} <= set(texts)
    drawn.texts.clear()
    monkeypatch.setattr(render, "CLOCK_24H", True)
    monkeypatch.setattr(render, "DATE_DAY_FIRST", True)
    render.render([], now, birthdays=[])
    texts = [t["text"] for t in drawn.texts]
    assert {"18:12", "16 December 2026"} <= set(texts)
    assert "PM" not in texts
