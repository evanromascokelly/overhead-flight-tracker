"""utilities/weather.py against hand-built provider responses (see
tests/fixtures/weather/README.md)."""

import io
import json
import os
import urllib.error
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import FIXTURES
from PIL import Image, ImageDraw

from eink import icons, render, settings
from utilities import weather

PST = timezone(timedelta(hours=-8))
FETCHED = datetime(2026, 12, 16, 13, 45, tzinfo=PST)  # when the fixtures were "fetched"


def fixture(name):
    with open(os.path.join(FIXTURES, "weather", name), encoding="utf-8") as f:
        return json.load(f)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@pytest.fixture
def requests(monkeypatch):
    """Stub urlopen: serves `requests.reply` (a dict, or an exception to
    raise) and records each Request."""

    class Log(list):
        reply = None

    log = Log()

    def fake_urlopen(request, timeout=None):
        log.append({"request": request, "timeout": timeout})
        if isinstance(log.reply, Exception):
            raise log.reply
        body = log.reply if isinstance(log.reply, bytes) else json.dumps(log.reply).encode()
        return FakeResponse(body)

    monkeypatch.setattr(weather, "urlopen", fake_urlopen)
    return log


def query(request):
    parts = urlsplit(request.full_url)
    return {k: v[0] for k, v in parse_qs(parts.query).items()}


# --- Open-Meteo -----------------------------------------------------------------


def test_open_meteo_fahrenheit():
    w = weather.parse_open_meteo(fixture("open_meteo_seattle_f.json"), "Seattle", now=FETCHED)
    assert w == {
        "temp": 44,
        "condition": "rain",
        "label": "Light rain",
        "high": 46,  # 45.5 rounds to even; render_idle rounds the same way
        "low": 36,
        "location": "Seattle",
        "hourly": [
            {"hour": 14, "temp": 45, "condition": "rain"},
            {"hour": 15, "temp": 46, "condition": "cloudy"},
            {"hour": 16, "temp": 45, "condition": "partly"},  # sunset 16:18
            {"hour": 17, "temp": 45, "condition": "partly_night"},
            {"hour": 18, "temp": 44, "condition": "partly_night"},
            {"hour": 19, "temp": 43, "condition": "night"},
        ],
    }
    assert all(isinstance(v, int) for v in (w["temp"], w["high"], w["low"]))
    assert all(isinstance(h["hour"], int) and isinstance(h["temp"], int) for h in w["hourly"])


def test_open_meteo_celsius():
    w = weather.parse_open_meteo(fixture("open_meteo_seattle_c.json"), "Seattle", now=FETCHED)
    assert (w["temp"], w["high"], w["low"]) == (7, 8, 2)
    assert [h["temp"] for h in w["hourly"]] == [7, 8, 7, 7, 7, 6]


def test_unit_is_requested_from_the_provider():
    imperial = query(type("R", (), {"full_url": weather.open_meteo_url(47.6, -122.3, "imperial")}))
    metric = query(type("R", (), {"full_url": weather.open_meteo_url(47.6, -122.3, "metric")}))
    assert imperial["temperature_unit"] == "fahrenheit"
    assert metric["temperature_unit"] == "celsius"


@pytest.mark.parametrize("local, first_hour", [
    (datetime(2026, 12, 16, 13, 0), 14),  # on the hour -> the next one
    (datetime(2026, 12, 16, 13, 59, 59), 14),
    (datetime(2026, 12, 16, 22, 10), 23),  # runs into tomorrow
    (datetime(2026, 12, 16, 23, 30), 0),
])
def test_hourly_strip_starts_at_the_next_full_hour(local, first_hour):
    w = weather.parse_open_meteo(fixture("open_meteo_seattle_f.json"),
                                 now=local.replace(tzinfo=PST))
    hours = [h["hour"] for h in w["hourly"]]
    assert hours == [(first_hour + i) % 24 for i in range(6)]


def test_hourly_strip_uses_the_locations_time_not_the_devices():
    # Same instant seen from a device set to UTC: 21:45 UTC is 13:45 in Seattle.
    utc = FETCHED.astimezone(timezone.utc)
    assert utc.hour == 21
    w = weather.parse_open_meteo(fixture("open_meteo_seattle_f.json"), now=utc)
    assert w["hourly"][0]["hour"] == 14
    assert w["high"] == 46  # today's (16 Dec) in Seattle


def test_high_low_follow_the_local_date():
    w = weather.parse_open_meteo(fixture("open_meteo_seattle_f.json"),
                                 now=datetime(2026, 12, 17, 9, 0, tzinfo=PST))
    assert (w["high"], w["low"]) == (44, 34)  # 17 Dec: 43.5 / 34.5 round to even


def test_hourly_strip_is_short_at_the_end_of_the_forecast():
    w = weather.parse_open_meteo(fixture("open_meteo_seattle_f.json"),
                                 now=datetime(2026, 12, 17, 20, 30, tzinfo=PST))
    assert [h["hour"] for h in w["hourly"]] == [21, 22, 23]


def test_night_from_sunrise_and_sunset_when_is_day_is_missing():
    data = fixture("open_meteo_seattle_f.json")
    del data["hourly"]["is_day"]
    del data["current"]["is_day"]
    w = weather.parse_open_meteo(data, now=FETCHED)
    assert [h["condition"] for h in w["hourly"]] == [
        "rain", "cloudy", "partly", "partly_night", "partly_night", "night"]
    data["current"]["weather_code"] = 2
    late = weather.parse_open_meteo(data, now=datetime(2026, 12, 16, 16, 30, tzinfo=PST))
    assert late["condition"] == "partly_night"  # 16:30 is after the 16:18 sunset


def test_current_conditions_at_night():
    data = fixture("open_meteo_seattle_f.json")
    data["current"].update(weather_code=0, is_day=0)
    w = weather.parse_open_meteo(data, now=FETCHED)
    assert (w["condition"], w["label"]) == ("night", "Clear")
    data["current"].update(weather_code=2, is_day=0)
    w = weather.parse_open_meteo(data, now=FETCHED)
    assert (w["condition"], w["label"]) == ("partly_night", "Partly cloudy")


def test_hours_without_a_temperature_are_skipped():
    data = fixture("open_meteo_seattle_f.json")
    data["hourly"]["temperature_2m"][15] = None
    w = weather.parse_open_meteo(data, now=FETCHED)
    assert [h["hour"] for h in w["hourly"]] == [14, 16, 17, 18, 19, 20]


@pytest.mark.parametrize("break_it", [
    lambda d: d.pop("current"),
    lambda d: d["current"].update(temperature_2m=None),
    lambda d: d["daily"].update(temperature_2m_max=[]),
    lambda d: d["hourly"].update(time="nonsense"),
])
def test_unusable_responses_raise(break_it):
    data = fixture("open_meteo_seattle_f.json")
    break_it(data)
    with pytest.raises(weather.WeatherError):
        weather.parse_open_meteo(data, now=FETCHED)


# --- conditions -----------------------------------------------------------------


def test_every_wmo_code_maps_to_a_drawable_icon():
    for code in weather.WMO_CODES:
        for day in (True, False):
            condition, label = weather.wmo_condition(code, day)
            assert condition in icons.WEATHER_CONDITIONS
            assert label and len(label) <= 18
            image = Image.new("L", (60, 60), 255)
            icons.weather(ImageDraw.Draw(image), (4, 4, 56, 56), condition)
            assert image.getextrema()[0] == 0  # drew something


@pytest.mark.parametrize("code, day, expected", [
    (0, True, ("sun", "Sunny")),
    (0, False, ("night", "Clear")),
    (2, True, ("partly", "Sunny intervals")),
    (2, False, ("partly_night", "Partly cloudy")),
    (3, False, ("cloudy", "Overcast")),
    (45, True, ("fog", "Fog")),
    (61, False, ("rain", "Light rain")),
    (75, True, ("snow", "Heavy snow")),
    (95, True, ("thunder", "Thunderstorms")),
    (42, True, ("cloudy", "")),  # not a WMO code
    (None, True, ("cloudy", "")),
])
def test_wmo_conditions(code, day, expected):
    assert weather.wmo_condition(code, day) == expected


@pytest.mark.parametrize("code, day, expected", [
    (800, True, ("sun", "Sunny")),
    (800, False, ("night", "Clear")),
    (802, False, ("partly_night", "Partly cloudy")),
    (803, True, ("cloudy", "Mostly cloudy")),
    (500, True, ("rain", "Light rain")),
    (311, True, ("rain", "Drizzle")),
    (601, True, ("snow", "Snow")),
    (741, True, ("fog", "Fog")),
    (721, True, ("fog", "Haze")),
    (211, True, ("thunder", "Thunderstorms")),
    (999, True, ("cloudy", "")),
])
def test_openweather_conditions(code, day, expected):
    assert weather.openweather_condition(code, day) == expected


# --- OpenWeather ------------------------------------------------------------------


def test_openweather_one_call():
    w = weather.parse_openweather(fixture("openweather_onecall_seattle.json"), "Seattle",
                                  now=FETCHED)
    assert w == {
        "temp": 44,
        "condition": "rain",
        "label": "Light rain",
        "high": 46,
        "low": 36,
        "location": "Seattle",
        "hourly": [
            {"hour": 14, "temp": 45, "condition": "rain"},
            {"hour": 15, "temp": 46, "condition": "cloudy"},
            {"hour": 16, "temp": 45, "condition": "partly"},  # sunset 16:18
            {"hour": 17, "temp": 45, "condition": "partly_night"},
            {"hour": 18, "temp": 44, "condition": "partly_night"},
            {"hour": 19, "temp": 43, "condition": "night"},
        ],
    }


def test_openweather_request(requests):
    requests.reply = fixture("openweather_onecall_seattle.json")
    weather.fetch_weather(47.60621, -122.33207, "metric", provider="openweather",
                          api_key="KEY", now=FETCHED)
    q = query(requests[0]["request"])
    assert requests[0]["request"].full_url.startswith(weather.OPENWEATHER_URL + "?")
    assert (q["lat"], q["lon"], q["units"], q["appid"]) == ("47.61", "-122.33", "metric", "KEY")


def test_openweather_needs_a_key(requests):
    with pytest.raises(weather.WeatherError, match="OPENWEATHER_API_KEY"):
        weather.fetch_weather(47.6, -122.3, provider="openweather", api_key=None)
    assert requests == []


# --- fetching -------------------------------------------------------------------


def test_request_rounds_coordinates_and_sends_nothing_personal(requests):
    requests.reply = fixture("open_meteo_seattle_f.json")
    w = weather.fetch_weather(47.606249, -122.332079, "imperial", "Seattle", now=FETCHED)
    assert w["temp"] == 44
    (call,) = requests
    request = call["request"]
    assert request.full_url.startswith(weather.OPEN_METEO_URL + "?")
    q = query(request)
    assert (q["latitude"], q["longitude"]) == ("47.61", "-122.33")
    assert "47.6062" not in request.full_url and "122.3320" not in request.full_url
    assert q["timezone"] == "auto" and q["forecast_days"] == "2"
    assert q["current"] == q["hourly"] == "temperature_2m,weather_code,is_day"
    assert request.get_header("User-agent") == weather.USER_AGENT
    assert call["timeout"] == weather.TIMEOUT


@pytest.mark.parametrize("lat, lon, sent", [
    (47.606249, -122.332079, ("47.61", "-122.33")),
    (47.604, -122.336, ("47.60", "-122.34")),
    (0.004, -0.004, ("0.00", "0.00")),
    (-33.8688, 151.2093, ("-33.87", "151.21")),
])
def test_coordinate_rounding(lat, lon, sent):
    q = query(type("R", (), {"full_url": weather.open_meteo_url(lat, lon)}))
    assert (q["latitude"], q["longitude"]) == sent


def test_bad_coordinates_are_not_sent(requests):
    with pytest.raises(ValueError):
        weather.fetch_weather(147.6, -122.3)
    assert requests == []


@pytest.mark.parametrize("failure", [
    urllib.error.URLError("blocked"),
    urllib.error.HTTPError("https://example.invalid", 403, "Forbidden", {}, None),
    TimeoutError("timed out"),
])
def test_network_failures_raise(requests, failure):
    requests.reply = failure
    with pytest.raises(type(failure)):
        weather.fetch_weather(47.6, -122.3)


def test_non_json_raises(requests):
    requests.reply = b"<html>Blocked</html>"
    with pytest.raises(ValueError):
        weather.fetch_weather(47.6, -122.3)


def test_unknown_provider(requests):
    with pytest.raises(weather.WeatherError, match="WEATHER_PROVIDER"):
        weather.fetch_weather(47.6, -122.3, provider="taps-aff")


def test_get_weather_uses_settings(requests, monkeypatch):
    requests.reply = fixture("open_meteo_seattle_c.json")
    monkeypatch.setattr(settings, "LOCATION_HOME", [47.6062, -122.3321, 0])
    monkeypatch.setattr(settings, "UNITS", "metric")
    monkeypatch.setattr(settings, "WEATHER_LOCATION", "Seattle")
    monkeypatch.setattr(settings, "WEATHER_PROVIDER", "open-meteo")
    w = weather.get_weather()
    assert w["location"] == "Seattle"
    q = query(requests[0]["request"])
    assert (q["latitude"], q["longitude"], q["temperature_unit"]) == ("47.61", "-122.33", "celsius")


def test_failures_keep_the_last_weather_in_the_app(requests, caplog):
    from eink.app import WeatherFeed

    t = [0.0]
    requests.reply = fixture("open_meteo_seattle_f.json")
    feed = WeatherFeed(lambda: weather.fetch_weather(47.6, -122.3, location="Seattle",
                                                     now=FETCHED),
                       interval=900, clock=lambda: t[0], background=False)
    feed.poll()
    good = feed.current
    assert good["temp"] == 44
    requests.reply = urllib.error.URLError("blocked")
    t[0] = 900
    feed.poll()
    assert feed.current is good
    assert "weather fetch failed" in caplog.text


def test_parsed_weather_renders(drawn):
    w = weather.parse_open_meteo(fixture("open_meteo_seattle_f.json"), "Seattle", now=FETCHED)
    render.render_idle(datetime(2026, 12, 16, 13, 45), w)
    texts = [t["text"] for t in drawn.texts]
    assert "44°" in texts and "Light rain" in texts and "4 PM" in texts
    assert len(drawn.shapes_in(0, 480, "weather")) == 7  # current + 6 hours


# --- mockup "Live weather" switch -------------------------------------------------


def _wait_for_weather(mockup):
    import time

    for _ in range(200):
        with mockup.lock:
            if not mockup.weather_busy:
                return
        time.sleep(0.01)
    raise AssertionError("weather fetch never finished")


def test_mockup_live_weather(requests):
    from mockup.server import Mockup

    requests.reply = fixture("open_meteo_seattle_f.json")
    mockup = Mockup(home=(47.606249, -122.332079))
    mockup.configure({"count": 0, "weather_source": "live"})
    mockup.state()  # starts the fetch
    _wait_for_weather(mockup)
    state = mockup.state()
    assert state["weather_error"] is None and state["weather_fetched"]
    assert state["weather_shown"].startswith("44° rain")  # parsed at the real now: temp fixed
    q = query(requests[0]["request"])
    assert (q["latitude"], q["longitude"], q["temperature_unit"]) == ("47.61", "-122.33", "fahrenheit")

    # Switching units refetches in the new units; nothing stale is shown meanwhile.
    requests.reply = fixture("open_meteo_seattle_c.json")
    mockup.configure({"units": "metric"})
    assert mockup.weather(mockup.now()) is None
    mockup.state()
    _wait_for_weather(mockup)
    assert query(requests[1]["request"])["temperature_unit"] == "celsius"
    assert mockup.state()["weather_shown"].startswith("7° rain")


def test_mockup_live_weather_failure_is_shown(requests):
    from mockup.server import Mockup

    requests.reply = urllib.error.URLError("Tunnel connection failed: 403 Forbidden")
    mockup = Mockup()
    mockup.configure({"count": 0, "weather_source": "live"})
    mockup.state()
    _wait_for_weather(mockup)
    state = mockup.state()
    assert "URLError" in state["weather_error"] and "403" in state["weather_error"]
    assert state["weather_shown"] is None  # idle screen without weather, no crash
    assert state["mode"] == "idle"

    # Back to simulated weather.
    mockup.configure({"weather_source": "sim"})
    assert mockup.state()["weather_shown"]
