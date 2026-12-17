"""The app loop (eink.app) with a fake clock, data source and backend."""

import importlib
import logging
import sys
import threading
from datetime import timedelta

import pytest
from samples import AIRLINE, CODESHARE, NOW, weather

from eink import app as app_module
from eink import render, settings
from eink.app import App, SimulatedSource, WeatherFeed
from eink.birthdays import BirthdayBanner
from eink.display import Display, MemoryBackend
from eink.refresh import FULL, NONE, PARTIAL, RefreshPolicy


class Clock:
    """Wall time and monotonic seconds that move together."""

    def __init__(self, start=NOW):
        self.wall = start
        self.mono = 1000.0

    def now(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def advance(self, seconds):
        self.wall += timedelta(seconds=seconds)
        self.mono += seconds


class FakeSource:
    """Overhead interface; a started fetch finishes when the test says so
    (or at once with `auto`)."""

    def __init__(self, auto=None):
        self.grabs = 0
        self.processing = False
        self.error = None
        self.new_data = False
        self._data = []
        self.auto = auto  # flights to return immediately on every grab

    def grab_data(self):
        if self.processing:
            return False
        self.grabs += 1
        self.processing = True
        self.new_data = False
        self.error = None
        if self.auto is not None:
            self.finish(self.auto)
        return True

    def finish(self, flights):
        self._data, self.new_data, self.error, self.processing = list(flights), True, None, False

    def fail(self, error=None):
        self.new_data, self.error, self.processing = False, error or OSError("timed out"), False

    @property
    def data(self):
        self.new_data = False
        return list(self._data)


class FailingBackend(MemoryBackend):
    def __init__(self):
        super().__init__()
        self.broken = True

    def show(self, image, refresh, bbox=None):
        if self.broken:
            raise OSError("SPI error")
        super().show(image, refresh, bbox)


def make_app(clock, source, backend=None, renders=None, **kwargs):
    backend = backend or MemoryBackend()

    def renderer(*args, **kw):
        if renders is not None:
            renders.append(dict(zip(("flights", "now", "weather"), args), **kw))
        return render.render(*args, **kw)

    kwargs.setdefault("banner", BirthdayBanner(parsed=[]))
    a = App(Display(backend, RefreshPolicy(clock=clock.monotonic, full_every=10,
                                           full_interval=3600, fast_flights=False)),
            source, clock=clock.now, monotonic=clock.monotonic, renderer=renderer,
            layout="list", marks="icon", units="imperial", fetch_interval=30,
            stale_after=300, startup_wait=20, **kwargs)
    return a, backend


@pytest.fixture
def clock():
    return Clock()


def test_startup_waits_for_the_first_fetch(clock):
    source = FakeSource()
    a, screen = make_app(clock, source)
    assert a.step() is None and source.grabs == 1  # fetch started, nothing drawn yet
    clock.advance(1)
    assert a.step() is None
    source.finish([AIRLINE])
    clock.advance(1)
    d = a.step()
    assert (d.refresh, d.reason) == (FULL, "startup")
    assert screen.totals[FULL] == 1 and a.display.policy.mode == "flights"


def test_startup_draws_idle_if_the_first_fetch_is_slow(clock):
    source = FakeSource()
    a, screen = make_app(clock, source)
    a.step()
    clock.advance(19)
    assert a.step() is None
    clock.advance(1)
    assert a.step().refresh == FULL
    assert a.display.policy.mode == "idle"


def test_first_fetch_failure_draws_at_once(clock):
    source = FakeSource()
    a, screen = make_app(clock, source)
    a.step()
    source.fail()
    clock.advance(1)
    assert a.step().refresh == FULL


def test_fetches_every_interval(clock):
    source = FakeSource(auto=[])
    a, _ = make_app(clock, source)
    for _ in range(95):
        a.step()
        clock.advance(1)
    assert source.grabs == 4  # t = 0, 30, 60, 90


def test_no_overlapping_fetches(clock):
    source = FakeSource()
    a, _ = make_app(clock, source)
    a.step()
    clock.advance(45)  # first fetch still running past the next due time
    a.step()
    assert source.grabs == 1
    source.finish([])
    clock.advance(1)
    a.step()
    assert source.grabs == 2  # overdue fetch starts as soon as the last one ends


def test_flights_appearing_is_a_full_refresh_and_minutes_are_partial(clock):
    clock.wall = NOW.replace(second=30)
    source = FakeSource(auto=[])
    a, screen = make_app(clock, source)
    assert a.step().refresh == FULL  # idle
    clock.advance(1)
    assert a.step() is None  # same minute, nothing new: no render

    source.auto = [AIRLINE]
    clock.advance(29)  # next fetch due
    d = a.step()
    assert (d.refresh, d.reason) == (FULL, "mode")

    clock.advance(30)  # new fetch, same flight, same minute: nothing to draw
    assert a.step() is None
    clock.advance(30)  # minute changes on the flights screen
    d = a.step()
    assert d.refresh == PARTIAL and d.bbox[1] < render.HEADER_H  # just the header clock

    source.auto = []
    clock.advance(30)
    d = a.step()
    assert (d.refresh, d.reason) == (FULL, "mode")  # back to idle

    clock.advance(30)
    d = a.step()
    assert d.refresh == PARTIAL  # idle clock (and "checked" time) moved on
    assert screen.totals == {FULL: 3, "fast": 0, PARTIAL: 2}


def test_only_renders_when_inputs_change(clock):
    clock.wall = NOW.replace(second=0)
    renders = []
    source = FakeSource(auto=[AIRLINE])
    a, screen = make_app(clock, source, renders=renders)
    for _ in range(59):
        a.step()
        clock.advance(1)
    # One render at startup; the fetch at t=30 brought identical data.
    assert len(renders) == 1 and source.grabs == 2
    clock.advance(1)  # minute changes
    a.step()
    assert len(renders) == 2


def test_rendered_but_unchanged_frame_is_not_pushed(clock):
    clock.wall = NOW.replace(second=0)
    source = FakeSource(auto=[AIRLINE])
    a, screen = make_app(clock, source)
    a.step()
    moved = dict(AIRLINE, heading=AIRLINE["heading"] + 10)  # not shown on screen
    source.auto = [moved]
    clock.advance(30)
    assert a.step().refresh == NONE
    assert screen.version == 1


def test_failed_fetch_keeps_the_last_data(clock, caplog):
    clock.wall = NOW.replace(second=0)
    source = FakeSource(auto=[AIRLINE])
    a, screen = make_app(clock, source)
    a.step()
    source.auto = None
    clock.advance(30)
    with caplog.at_level(logging.WARNING, logger="flight-tracker"):
        a.step()  # starts fetch
        source.fail(OSError("connection reset"))
        clock.advance(1)
        assert a.step() is None  # nothing changed on screen
    assert a.flights == [AIRLINE] and a.failures == 1
    assert "flight fetch failed" in caplog.text and "connection reset" in caplog.text
    assert a.display.policy.mode == "flights"


def test_failures_are_logged_once(clock, caplog):
    source = FakeSource()
    a, _ = make_app(clock, source)
    a.step()
    source.fail()
    with caplog.at_level(logging.WARNING, logger="flight-tracker"):
        for _ in range(5):
            clock.advance(1)
            a.step()
    assert caplog.text.count("flight fetch failed") == 1


def test_stale_data_shows_a_notice_instead_of_flights(clock):
    clock.wall = NOW.replace(second=0)
    renders = []
    source = FakeSource(auto=[AIRLINE])
    a, screen = make_app(clock, source, renders=renders)
    a.step()
    source.auto = None
    for _ in range(301):  # every fetch fails from now on
        clock.advance(1)
        if source.processing:
            source.fail()
        a.step()
    assert a.stale
    assert renders[-1]["notice"] == app_module.DELAYED_NOTICE
    assert a.display.policy.mode == "idle"
    assert screen.refresh == FULL

    source.auto = [CODESHARE]  # data flows again
    clock.advance(30)
    a.step()
    assert not a.stale and renders[-1]["notice"] is None
    assert a.display.policy.mode == "flights"


def test_stale_without_any_successful_fetch(clock):
    renders = []
    source = FakeSource()
    a, _ = make_app(clock, source, renders=renders)
    for _ in range(302):
        if source.processing:
            source.fail()
        a.step()
        clock.advance(1)
    assert renders[-1]["notice"] == app_module.DELAYED_NOTICE
    assert renders[0]["notice"] is None


def test_birthday_banner_comes_down_after_20_seconds(clock):
    clock.wall = NOW.replace(second=0)
    renders = []
    source = FakeSource(auto=[])
    banner = BirthdayBanner(duration=20, parsed=[("Alex", (NOW.month, NOW.day))])
    a, screen = make_app(clock, source, renders=renders, banner=banner)
    a.step()
    assert renders[-1]["birthdays"] == ["Alex"]
    for _ in range(19):
        clock.advance(1)
        a.step()
    assert renders[-1]["birthdays"] == ["Alex"]
    clock.advance(1)
    a.step()
    assert renders[-1]["birthdays"] == []
    assert screen.refresh == PARTIAL


def test_display_failure_is_retried(clock, caplog):
    source = FakeSource(auto=[])
    backend = FailingBackend()
    a, _ = make_app(clock, source, backend=backend)
    with caplog.at_level(logging.ERROR, logger="flight-tracker"):
        assert a.step() is None
    assert "display update failed" in caplog.text
    backend.broken = False
    clock.advance(5)
    assert a.step() is None  # waiting to retry
    clock.advance(5)
    assert a.step().refresh == FULL
    assert backend.version == 1


def test_weather_is_drawn_and_changes_rerender(clock):
    clock.wall = NOW.replace(second=30)
    renders = []
    current = {"w": weather(temp=9)}
    feed = WeatherFeed(lambda: current["w"], interval=600, clock=clock.monotonic,
                       background=False)
    a, screen = make_app(clock, FakeSource(auto=[]), renders=renders, weather=feed)
    a.step()
    assert renders[-1]["weather"]["temp"] == 9
    current["w"] = weather(temp=11)
    clock.advance(599)
    a.step()  # minute changed; weather not due yet
    assert renders[-1]["weather"]["temp"] == 9
    n = len(renders)
    clock.advance(1)  # same minute, weather due
    assert a.step().refresh == PARTIAL
    assert len(renders) == n + 1 and renders[-1]["weather"]["temp"] == 11


def test_weather_feed_keeps_last_weather_on_failure(clock, caplog):
    calls = []

    def provider():
        calls.append(1)
        if len(calls) == 2:
            raise OSError("offline")
        return weather(temp=len(calls))

    feed = WeatherFeed(provider, interval=600, max_age=3600, clock=clock.monotonic,
                       background=False)
    feed.poll()
    assert feed.current["temp"] == 1
    clock.advance(300)
    feed.poll()
    assert len(calls) == 1
    clock.advance(300)
    with caplog.at_level(logging.WARNING, logger="flight-tracker"):
        feed.poll()
    assert "weather fetch failed" in caplog.text
    assert feed.current["temp"] == 1
    clock.advance(600)
    feed.poll()
    assert feed.current["temp"] == 3


def test_weather_feed_drops_old_weather(clock):
    fail = []

    def provider():
        if fail:
            raise OSError("offline")
        return weather()

    feed = WeatherFeed(provider, interval=600, max_age=3600, clock=clock.monotonic,
                       background=False)
    feed.poll()
    fail.append(True)
    for _ in range(6):
        clock.advance(600)
        feed.poll()
    assert feed.current is not None
    clock.advance(1)
    assert feed.current is None


def test_weather_feed_runs_in_background():
    started, release = threading.Event(), threading.Event()

    def provider():
        started.set()
        release.wait(5)
        return weather()

    feed = WeatherFeed(provider, interval=600)
    feed.poll()
    assert started.wait(5)
    assert feed.current is None  # poll() didn't block
    release.set()
    feed._thread.join(5)
    assert feed.current["temp"] == 9


def test_no_weather_provider():
    feed = WeatherFeed(None)
    feed.poll()
    assert feed.current is None


def test_idle_screen_without_weather(clock):
    a, screen = make_app(clock, FakeSource(auto=[]))
    assert a.step().refresh == FULL
    assert screen.frame.size == (800, 480)


def test_bad_settings_fall_back(clock, caplog):
    with caplog.at_level(logging.WARNING, logger="flight-tracker"):
        a = App(Display(MemoryBackend()), FakeSource(), layout="grid", marks="x",
                units="kelvin", clock=clock.now, monotonic=clock.monotonic)
    assert (a.layout, a.marks, a.units) == ("list", "icon", "imperial")
    assert "LAYOUT" in caplog.text


def test_simulated_source():
    source = SimulatedSource(seed=3)
    assert source.grab_data() and source.new_data and not source.processing
    flights = source.data
    assert not source.new_data
    if flights:
        flights[0]["altitude"] = -1
        assert source.sim.flights[0]["altitude"] != -1  # a copy


def test_run_stops_on_event(clock):
    a, screen = make_app(clock, FakeSource(auto=[]))
    stop = threading.Event()
    stop.set()
    a.run(stop)  # returns at once


def test_settings_defaults_and_overrides(monkeypatch):
    assert settings.LAYOUT == "list" and settings.FETCH_INTERVAL == 30
    assert settings.TAR1090_URL is None
    monkeypatch.setattr(sys.modules["config"], "LAYOUT", "hero", raising=False)
    monkeypatch.setattr(sys.modules["config"], "FETCH_INTERVAL", 60, raising=False)
    try:
        reloaded = importlib.reload(settings)
        assert reloaded.LAYOUT == "hero" and reloaded.FETCH_INTERVAL == 60
        assert reloaded.UNITS == "imperial"
    finally:
        monkeypatch.undo()
        importlib.reload(settings)
    assert settings.LAYOUT == "list"


def test_make_source_picks_tar1090(monkeypatch):
    monkeypatch.setattr(settings, "TAR1090_URL", "http://localhost:8080/data/aircraft.json")
    source = app_module.make_source()
    assert type(source).__module__ == "utilities.overhead_tar1090"
    assert source.url == "http://localhost:8080/data/aircraft.json"
    assert (source.zone, source.home) == (settings.ZONE_HOME, settings.LOCATION_HOME)
    assert (source.min_altitude, source.max_altitude) == (
        settings.MIN_ALTITUDE, settings.MAX_ALTITUDE)
    monkeypatch.setattr(settings, "TAR1090_URL", None)
    source = app_module.make_source()
    assert type(source).__module__ == "utilities.overhead_fr24"
    assert source.min_altitude == settings.MIN_ALTITUDE
