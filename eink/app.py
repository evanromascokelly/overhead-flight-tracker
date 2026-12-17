"""The e-ink flight tracker's main loop.

    collect data -> render a frame -> push it only if it changed

Every tick (~1 s) the app picks up finished flight data, builds the state
(flights, weather, birthday banner, time), renders a frame when any of that
changed, and hands it to the display, whose refresh policy decides between
no push, a partial refresh and a full one. Flight data is fetched every
FETCH_INTERVAL seconds and weather every WEATHER_INTERVAL seconds, both in
background threads, so a slow network never stalls the clock.

Run from the repo root:

    python flight-tracker.py                      # the real panel
    python flight-tracker.py --dry-run            # PNGs in ./frames instead
    python flight-tracker.py --dry-run --simulate # ... with simulated flights

With SCREENSAVER_ENABLED the idle screen alternates with pictures from
SCREENSAVER_DIR (eink/screensaver.py); off by default.

Settings come from config.py; see eink/settings.py for the list and defaults.
"""

import argparse
import copy
import importlib.util
import logging
import signal
import threading
import time
from datetime import datetime

from eink import render, screensaver, settings
from eink.birthdays import BirthdayBanner
from eink.display import Display, make_backend
from eink.refresh import RefreshPolicy

logger = logging.getLogger("flight-tracker")

TICK = 1.0  # seconds between ticks
STARTUP_WAIT = 20  # s to wait for the first flight fetch before drawing anything
RETRY_AFTER = 10  # s before retrying a frame the panel failed to show
DELAYED_NOTICE = "Flight data delayed"
STATS_EVERY = 3600  # s between refresh-count summaries in the log


# --- weather ------------------------------------------------------------------


class WeatherFeed:
    """Fetches weather every `interval` seconds in a background thread.

    `provider` is the weather seam: a callable taking no arguments that
    returns the dict render_idle() expects, in the configured UNITS, or None
    when there's no weather to show:

        {"temp": 7, "condition": "rain", "label": "Light rain",
         "high": 10, "low": 3, "location": "Seattle",
         "hourly": [{"hour": 14, "temp": 8, "condition": "cloudy"}, ...]}

    condition is one of eink.icons' weather names (sun, partly, cloudy, rain,
    snow, fog, thunder, ...). An exception from the provider is logged and the
    last good weather is kept, until it's older than `max_age` seconds.
    """

    def __init__(self, provider, interval=settings.WEATHER_INTERVAL, max_age=3 * 3600,
                 clock=time.monotonic, background=True):
        self.provider = provider
        self.interval = interval
        self.max_age = max_age
        self.clock = clock
        self.background = background
        self._lock = threading.Lock()
        self._weather = None
        self._fetched_at = None
        self._next = None
        self._thread = None

    def poll(self):
        """Start a fetch if one is due (call every tick)."""
        if self.provider is None:
            return
        now = self.clock()
        if self._next is not None and now < self._next:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._next = now + self.interval
        if self.background:
            self._thread = threading.Thread(target=self._fetch, name="weather", daemon=True)
            self._thread.start()
        else:
            self._fetch()

    def _fetch(self):
        start = time.monotonic()
        try:
            weather = self.provider()
        except Exception as e:  # noqa: BLE001 - any failure keeps the last weather
            logger.warning("weather fetch failed: %s: %s", type(e).__name__, e)
            return
        with self._lock:
            self._weather = weather
            self._fetched_at = self.clock()
        logger.info("weather fetched in %.1f s: %s", time.monotonic() - start,
                    "none" if weather is None else
                    f"{weather.get('temp')}° {weather.get('condition')}")

    @property
    def current(self):
        with self._lock:
            if self._weather is None:
                return None
            if self.max_age and self.clock() - self._fetched_at > self.max_age:
                return None
            return self._weather


def default_weather_provider():
    """utilities.weather.get_weather (None if that module is missing)."""
    if importlib.util.find_spec("utilities.weather") is None:
        return None
    module = importlib.import_module("utilities.weather")
    return getattr(module, "get_weather", None)


# --- flight data ----------------------------------------------------------------


def make_source():
    """FR24 by default; a local tar1090 receiver when TAR1090_URL is set."""
    kwargs = dict(
        zone=settings.ZONE_HOME,
        home=settings.LOCATION_HOME,
        min_altitude=settings.MIN_ALTITUDE,
        max_altitude=settings.MAX_ALTITUDE,
    )
    if settings.TAR1090_URL:
        from utilities.overhead_tar1090 import Overhead

        logger.info("flight data: tar1090")
        return Overhead(url=settings.TAR1090_URL, **kwargs)
    from utilities.overhead_fr24 import Overhead

    logger.info("flight data: FlightRadar24")
    return Overhead(**kwargs)


class SimulatedSource:
    """mockup.mock_data.Simulation behind the Overhead interface: each
    grab_data() is one simulated 30-second step, finished at once."""

    def __init__(self, seed=1):
        from mockup.mock_data import Simulation

        self.sim = Simulation(seed=seed)
        self.processing = False
        self.error = None
        self.new_data = False

    def grab_data(self):
        self.sim.step()
        self.new_data = True
        return True

    @property
    def data(self):
        self.new_data = False
        return copy.deepcopy(self.sim.flights)  # the simulation mutates its dicts


# --- the app ------------------------------------------------------------------


class App:
    """Ties data, rendering and the display together; call step() every tick.

    Everything time-related is injectable for tests: `clock` gives the local
    wall time (datetime) shown on screen, `monotonic` the seconds used for
    scheduling. `source` follows utilities.overhead_*'s Overhead interface:
    grab_data() starts a background fetch; processing, error, new_data and
    data report on it.
    """

    def __init__(self, display, source, weather=None, *, layout=settings.LAYOUT,
                 marks=settings.LOGO_STYLE, units=settings.UNITS,
                 fetch_interval=settings.FETCH_INTERVAL, stale_after=settings.STALE_AFTER,
                 startup_wait=STARTUP_WAIT, banner=None, clock=datetime.now,
                 monotonic=time.monotonic, renderer=render.render, screensaver=None,
                 screensaver_bar=settings.SCREENSAVER_BAR):
        self.display = display
        self.source = source
        self.weather = weather or WeatherFeed(None)
        self.layout = _check("LAYOUT", layout, render.LAYOUTS, "list")
        self.marks = _check("LOGO_STYLE", marks, ("icon", "wordmark"), "icon")
        self.units = _check("UNITS", units, ("imperial", "metric"), "imperial")
        self.fetch_interval = fetch_interval
        self.stale_after = stale_after
        self.banner = banner or BirthdayBanner()
        self.clock = clock
        self.monotonic = monotonic
        self.renderer = renderer
        self.screensaver = screensaver  # eink.screensaver.Screensaver, or None (off)
        self.screensaver_bar = _check("SCREENSAVER_BAR", screensaver_bar,
                                      render.SCREENSAVER_BARS, "bottom")

        start = monotonic()
        self.started = start
        self.startup_wait = startup_wait
        self.flights = []
        self.last_success = start  # monotonic time of the last good fetch (or start)
        self.last_checked = None  # wall time of the last good fetch
        self.fetches = 0
        self.failures = 0
        self._next_fetch = start
        self._fetch_started = None  # monotonic start of the running fetch
        self._inputs = None  # what the frame on screen was rendered from
        self._retry_at = None
        self.renders = 0
        self.render_seconds = 0.0
        self.pushes = {}  # refresh -> count
        self._stats_at = start

    # --- data ---

    def _collect(self, mono, now):
        """Pick up the result of a finished fetch, once."""
        source = self.source
        if self._fetch_started is None or source.processing:
            return
        took = mono - self._fetch_started
        self._fetch_started = None
        error = source.error
        if error is not None:
            self.failures += 1
            logger.warning("flight fetch failed after %.1f s: %s: %s",
                           took, type(error).__name__, error)
        elif source.new_data:
            self.flights = source.data
            self.fetches += 1
            self.last_success = mono
            self.last_checked = now
            logger.info("fetched %d flight%s in %.1f s%s", len(self.flights),
                        "" if len(self.flights) == 1 else "s", took,
                        (": " + ", ".join(_label(f) for f in self.flights)) if self.flights else "")

    def _maybe_fetch(self, mono):
        if mono < self._next_fetch or self._fetch_started is not None:
            return
        try:
            started = self.source.grab_data()
        except Exception:  # noqa: BLE001 - never let the data source stop the loop
            logger.exception("could not start a flight fetch")
            started = False
        self._next_fetch = mono + self.fetch_interval
        if started:
            self._fetch_started = mono

    @property
    def stale(self):
        return self.monotonic() - self.last_success > self.stale_after

    # --- one tick ---

    def step(self):
        """Collect data, then render and push a frame if anything changed.
        Returns the display's Decision, or None if nothing was rendered."""
        mono = self.monotonic()
        now = self.clock()

        self._collect(mono, now)
        self._maybe_fetch(mono)
        self._collect(mono, now)  # a fetch may finish at once (simulation, tests)
        self.weather.poll()
        self._log_stats(mono)

        # Hold the first frame until the first fetch is in (or takes too
        # long), so startup isn't a full refresh of the idle screen followed
        # at once by another for the flights screen.
        if self.fetches == 0 and self.failures == 0 and mono - self.started < self.startup_wait:
            return None

        stale = mono - self.last_success > self.stale_after
        flights = [] if stale else self.flights
        weather = self.weather.current
        birthdays = self.banner.names(now, idle=not flights)
        notice = DELAYED_NOTICE if stale else None
        picture = None
        if self.screensaver is not None:
            picture = self.screensaver.picture(idle=not flights, banner=bool(birthdays))
        mode = "flights" if flights else "screensaver" if picture else "idle"
        scene = picture.name if picture else None

        inputs = (
            mode,
            scene,
            flights,
            now.replace(second=0, microsecond=0),
            weather,
            tuple(birthdays),
            notice,
            self.last_checked.replace(second=0, microsecond=0)
            if (self.last_checked and not flights) else None,
        )
        if inputs == self._inputs:
            return None
        if self._retry_at is not None and mono < self._retry_at:
            return None

        t = time.perf_counter()
        frame = self.renderer(flights, now, weather, layout=self.layout,
                              last_checked=self.last_checked, units=self.units,
                              marks=self.marks, birthdays=birthdays, notice=notice,
                              picture=picture.image if picture else None,
                              caption=picture.caption if picture else "",
                              bar=self.screensaver_bar)
        render_time = time.perf_counter() - t
        self.renders += 1
        self.render_seconds += render_time

        t = time.perf_counter()
        try:
            decision = self.display.update(frame, mode, scene=scene)
        except Exception:  # noqa: BLE001 - keep running; retry the frame later
            logger.exception("display update failed; retrying in %d s", RETRY_AFTER)
            self._inputs = None
            self._retry_at = mono + RETRY_AFTER
            return None
        push_time = time.perf_counter() - t
        self._inputs = inputs
        self._retry_at = None

        if decision.push:
            self.pushes[decision.refresh] = self.pushes.get(decision.refresh, 0) + 1
            logger.info("push %s (%s)%s %s: render %.2f s, push %.2f s",
                        decision.refresh, decision.reason,
                        f" {decision.bbox}" if decision.bbox else "",
                        f"screensaver {scene}" if scene else mode,
                        render_time, push_time)
        else:
            logger.debug("frame unchanged (render %.2f s)", render_time)
        return decision

    def _log_stats(self, mono, force=False):
        if not force and mono - self._stats_at < STATS_EVERY:
            return
        self._stats_at = mono
        avg = self.render_seconds / self.renders if self.renders else 0
        logger.info("stats: %d fetches, %d failed, %d renders (avg %.2f s), pushes %s%s",
                    self.fetches, self.failures, self.renders, avg,
                    ", ".join(f"{k} {v}" for k, v in sorted(self.pushes.items())) or "none",
                    f", screensaver pictures {self.screensaver.shown}"
                    if self.screensaver is not None else "")

    # --- running ---

    def run(self, stop=None):
        """Tick until `stop` (a threading.Event) is set."""
        stop = stop or threading.Event()
        logger.info("running: layout %s, marks %s, units %s, fetch every %s s",
                    self.layout, self.marks, self.units, self.fetch_interval)
        while not stop.is_set():
            try:
                self.step()
            except Exception:  # noqa: BLE001 - the loop never crashes
                logger.exception("tick failed")
            # Tick just after each whole second so the minute turns over promptly.
            stop.wait(TICK - (time.time() % TICK) + 0.01)
        self._log_stats(self.monotonic(), force=True)

    def close(self):
        """Leave the last image on the panel; the panel is already asleep
        between updates, close() releases SPI/GPIO."""
        try:
            self.display.close()
        except Exception:  # noqa: BLE001 - best effort on shutdown
            logger.exception("could not close the display")


def _check(name, value, allowed, default):
    if value in allowed:
        return value
    logger.warning("%s=%r is not one of %s; using %r", name, value, list(allowed), default)
    return default


def _label(flight):
    ident = flight.get("number") or flight.get("callsign") or flight.get("registration") or "?"
    return f"{ident} {flight.get('origin') or '?'}-{flight.get('destination') or '?'}"


# --- command line -------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(description="E-ink overhead flight tracker.")
    parser.add_argument("--dry-run", action="store_true",
                        help="write frames as PNGs instead of driving the panel")
    parser.add_argument("--out", default="frames",
                        help="directory for --dry-run frames (default: ./frames)")
    parser.add_argument("--latest-only", action="store_true",
                        help="with --dry-run, keep only latest.png")
    parser.add_argument("--simulate", action="store_true",
                        help="simulated flights and weather instead of the network")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("PIL", "urllib3", "curl_cffi", "FlightRadarAPI"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if args.dry_run:
        backend = make_backend("png", directory=args.out, keep_all=not args.latest_only)
        logger.info("dry run: frames go to %s", args.out)
    else:
        backend = make_backend("epaper", version=settings.EPD_VERSION)

    source = SimulatedSource() if args.simulate else make_source()

    if args.simulate:
        sim = source.sim
        provider = lambda: sim.weather(datetime.now(), settings.UNITS,  # noqa: E731
                                       settings.WEATHER_LOCATION)
        logger.info("weather: simulated")
    else:
        provider = default_weather_provider()
        logger.info("weather: %s", settings.WEATHER_PROVIDER if provider else "none")

    saver = screensaver.from_settings(settings, render.screensaver_size())
    if saver is not None:
        library = saver.library
        logger.info("screensaver: %d picture%s in %s", len(library.names()),
                    "" if len(library.names()) == 1 else "s", library.directory)
        # Convert any new pictures now, so the first switch doesn't wait for it.
        threading.Thread(target=library.warm, name="screensaver", daemon=True).start()

    app = App(Display(backend, RefreshPolicy()), source, WeatherFeed(provider),
              screensaver=saver)

    stop = threading.Event()

    def on_signal(signum, frame):
        logger.info("%s: stopping", signal.Signals(signum).name)
        stop.set()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        app.run(stop)
    finally:
        app.close()
        logger.info("stopped")


if __name__ == "__main__":
    main()
