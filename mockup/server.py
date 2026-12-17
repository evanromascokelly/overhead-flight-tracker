"""Browser mockup of the e-ink flight tracker.

Run from the repo root:

    python -m mockup.server [--port 8080] [--home LAT,LON] [--host ADDR] [--allow-host NAME]

then open http://localhost:8080. The page shows exactly the 1-bit frames the
real panel would receive, rendered by the eink package from either simulated
flights, live FlightRadar24 data or your own ADS-B receiver (via
utilities/overhead_fr24.py / overhead_tar1090.py, the same code the tracker
uses). Weather is simulated, or live from the configured
provider (utilities/weather.py) for the home point, rounded to ~1 km.

Frames go through the same refresh policy as the real panel
(eink.refresh.RefreshPolicy) into an in-memory backend: a frame is only
"pushed" when its pixels change; a push is a full refresh (with flicker) on
startup, when switching between flights, idle and the screensaver, on each
new screensaver picture, after N partial refreshes or hourly, and a partial refresh of the changed (8-px snapped) box otherwise.
"""

import argparse
import json
import os
import socket
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from eink import fonts, render, screensaver, settings
from eink.birthdays import BirthdayBanner
from eink.display import Display, MemoryBackend
from eink.refresh import FAST, FULL
from mockup import demo_pictures
from mockup.mock_data import Simulation

HERE = os.path.dirname(os.path.abspath(__file__))

# Candidate fonts for the altitude/distance figures. Monospace ones are
# system fonts (Debian packages fonts-jetbrains-mono, fonts-firacode,
# fonts-dejavu-core); only offered if installed.
_J = "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-"
_F = "/usr/share/fonts/truetype/firacode/FiraCode-"
_D = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono"
NUMBER_FONTS = {"inter": ("Inter", "inter", None), "inter_tnum": ("Inter tabular", "inter", ["tnum"])}
for key, label, weights in [
    ("jetbrains", "JetBrains Mono", {"medium": _J + "Medium.ttf", "semibold": _J + "SemiBold.ttf",
                                     "bold": _J + "Bold.ttf", "black": _J + "ExtraBold.ttf"}),
    ("fira", "Fira Code", {"medium": _F + "Medium.ttf", "semibold": _F + "SemiBold.ttf",
                           "bold": _F + "Bold.ttf"}),
    ("dejavu", "DejaVu Mono", {"regular": _D + ".ttf", "bold": _D + "-Bold.ttf"}),
]:
    if all(os.path.exists(p) for p in weights.values()):
        fonts.register_family(key, weights)
        NUMBER_FONTS[key] = (label, key, None)

# Bounding boxes for live data. Only the box is sent to FlightRadar24.
ZONES = {
    "seattle": {
        "label": "Seattle",
        "zone": {"tl_y": 47.68, "tl_x": -122.45, "br_y": 47.54, "br_x": -122.25},
    },
    "puget": {
        "label": "Central Puget Sound",
        "zone": {"tl_y": 47.95, "tl_x": -122.85, "br_y": 47.35, "br_x": -122.10},
    },
}
MAX_ALTITUDES = [10000, 20000, 50000]
LIVE_SOURCES = ("live", "tar1090")  # FR24, your own receiver
WEATHER_INTERVAL = 900  # s between live weather fetches
DEFAULT_HOME = (47.6062, -122.3321)  # downtown Seattle; used locally only
DEFAULT_LOCATION_NAME = "Seattle"

# Your own area, if config.py (git-ignored) defines it, becomes the default.
try:
    from config import ZONE_HOME  # noqa: F401 (settings has it as corners)

    ZONES = {"home": {"label": "Home (config.py)", "zone": settings.ZONE_HOME}, **ZONES}
except (ModuleNotFoundError, NameError, ImportError):
    pass
try:
    from config import LOCATION_HOME

    DEFAULT_HOME = (LOCATION_HOME[0], LOCATION_HOME[1])
except (ModuleNotFoundError, NameError, ImportError, IndexError, TypeError):
    pass
try:
    from config import WEATHER_LOCATION as DEFAULT_LOCATION_NAME
except (ModuleNotFoundError, NameError, ImportError):
    pass


class Mockup:
    def __init__(self, home=DEFAULT_HOME):
        self.lock = threading.Lock()
        self.sim = Simulation(seed=1)
        self.home = home
        self.source = "sim"
        self.zone = next(iter(ZONES))
        self.max_altitude = 10000
        self.tar1090_url = settings.TAR1090_URL or ""
        self.overhead = None
        self.live_flights = []
        self.live_error = None
        self.live_fetches = 0

        self.weather_source = "sim"
        self.live_weather = None  # last good live weather, in weather_units
        self.weather_units = None
        self.weather_error = None
        self.weather_fetched = None  # local time of the last good fetch
        self.weather_busy = False
        self.weather_next = 0.0  # time.monotonic() of the next live fetch

        self.layout = "list"
        self.units = "imperial"
        self.marks = "icon"
        self.birthday_preview = []  # names to show regardless of date
        self.birthday_banner = BirthdayBanner()
        self.number_font = "inter_tnum"
        self.tz_offset = timedelta(0)
        self.last_checked = None

        self.screen = MemoryBackend()
        self.display = Display(self.screen)
        self.force = None  # FULL or FAST for the next frame

        # Screensaver: pictures from SCREENSAVER_DIR, or generated demo
        # pictures when that folder has none. Short intervals for previewing.
        self.screensaver_enabled = bool(settings.SCREENSAVER_ENABLED)
        self.screensaver_bar = settings.SCREENSAVER_BAR
        self.screensaver_fit = (settings.SCREENSAVER_FIT
                                if settings.SCREENSAVER_FIT in screensaver.FITS else "cover")
        self.screensaver = screensaver.Screensaver(
            self._library(), weather_interval=30, interval=30)

    def now(self):
        return datetime.now(timezone.utc).replace(tzinfo=None) + self.tz_offset

    def _library(self):
        directory = screensaver.resolve_dir(settings.SCREENSAVER_DIR)
        library = screensaver.Library(directory, render.screensaver_size(),
                                      self.screensaver_fit)
        self.screensaver_demo = not library.names()
        if self.screensaver_demo:
            demo_dir = os.path.join(tempfile.gettempdir(), "flight-tracker-demo-pictures")
            library = screensaver.Library(demo_pictures.write_demos(demo_dir),
                                          render.screensaver_size(), self.screensaver_fit)
        return library

    # --- data sources ---

    def _make_overhead(self):
        # Imported lazily so simulated mode works without FlightRadarAPI.
        if self.source == "tar1090":
            from utilities.overhead_tar1090 import Overhead

            extra = {"url": self.tar1090_url}
        else:
            from utilities.overhead_fr24 import Overhead

            extra = {}
        self.overhead = Overhead(
            zone=ZONES[self.zone]["zone"],
            home=self.home,
            min_altitude=100,
            max_altitude=self.max_altitude,
            **extra,
        )

    def _reset_live(self):
        """Drop the live source and its flights (new source, area or URL)."""
        self.overhead = None
        self.live_flights = []
        self.live_error = None

    def tick(self):
        if self.source in LIVE_SOURCES:
            if self.overhead is None:
                try:
                    self._make_overhead()
                except Exception as e:  # e.g. FlightRadarAPI not installed
                    self.live_error = f"{type(e).__name__}: {e}"
                    return
            self.overhead.grab_data()  # no-op if a grab is already running
        else:
            self.sim.step()
            self.last_checked = self.now()

    def _collect_live(self):
        o = self.overhead
        if o is None or o.processing:
            return
        if o.error is not None:
            self.live_error = f"{type(o.error).__name__}: {o.error}"
        elif o.new_data:
            self.live_flights = o.data
            self.live_error = None
            self.live_fetches += 1
            self.last_checked = self.now()

    def poll_weather(self, force=False):
        """Start a live weather fetch in the background if one is due: every
        WEATHER_INTERVAL s, when the units change, or when forced."""
        if self.weather_source != "live" or self.weather_busy:
            return
        if not (force or time.monotonic() >= self.weather_next
                or self.weather_units != self.units):
            return
        self.weather_busy = True
        self.weather_next = time.monotonic() + WEATHER_INTERVAL
        units = self.units
        threading.Thread(target=self._fetch_weather, args=(units,), daemon=True).start()

    def _fetch_weather(self, units):
        from utilities import weather

        try:
            result = weather.fetch_weather(
                self.home[0], self.home[1], units, DEFAULT_LOCATION_NAME,
                provider=settings.WEATHER_PROVIDER, api_key=settings.OPENWEATHER_API_KEY,
            )
            error = None
        except Exception as e:  # noqa: BLE001 - shown in the panel
            result, error = None, f"{type(e).__name__}: {e}"
        with self.lock:
            self.weather_busy = False
            self.weather_error = error
            if error is None:
                self.live_weather, self.weather_units = result, units
                self.weather_fetched = self.now()
            elif self.weather_units != units:
                # Keep last good weather only if it's in the units on show.
                self.live_weather, self.weather_units = None, units

    def weather(self, now):
        if self.weather_source == "sim":
            return self.sim.weather(now, self.units, DEFAULT_LOCATION_NAME)
        return self.live_weather if self.weather_units == self.units else None

    @property
    def flights(self):
        return self.live_flights if self.source in LIVE_SOURCES else self.sim.flights

    def configure(self, cfg):
        if cfg.get("layout") in render.LAYOUTS:
            self.layout = cfg["layout"]
        if cfg.get("number_font") in NUMBER_FONTS:
            self.number_font = cfg["number_font"]
        if "birthday_preview" in cfg:
            names = str(cfg["birthday_preview"] or "")
            self.birthday_preview = [n.strip() for n in names.split(",") if n.strip()][:6]
            self.birthday_banner.restart()
        if cfg.get("marks") in ("icon", "wordmark"):
            self.marks = cfg["marks"]
        if cfg.get("units") in ("metric", "imperial"):
            self.units = cfg["units"]
        if cfg.get("weather_source") in ("sim", "live"):
            self.weather_source = cfg["weather_source"]
        if cfg.get("weather_refresh"):
            self.poll_weather(force=True)
        if "count" in cfg:
            count = cfg["count"]
            self.sim.target_count = None if count in (None, "auto") else int(count)
            if self.source == "sim":
                self.tick()
        if "tar1090_url" in cfg:
            url = str(cfg["tar1090_url"] or "").strip()
            if url != self.tar1090_url:
                self.tar1090_url = url
                if self.source == "tar1090":
                    self._reset_live()
                    self.tick()
        if cfg.get("source") in ("sim", *LIVE_SOURCES) and cfg["source"] != self.source:
            self.source = cfg["source"]
            self._reset_live()
            self.tick()
        if cfg.get("zone") in ZONES or cfg.get("max_altitude") in MAX_ALTITUDES:
            self.zone = cfg.get("zone") if cfg.get("zone") in ZONES else self.zone
            if cfg.get("max_altitude") in MAX_ALTITUDES:
                self.max_altitude = cfg["max_altitude"]
            self._reset_live()
            if self.source in LIVE_SOURCES:
                self.tick()
        if "full_every" in cfg:
            self.display.policy.full_every = max(1, int(cfg["full_every"]))
        if "fast_flights" in cfg:
            self.display.policy.fast_flights = bool(cfg["fast_flights"])
        if "tz_offset_minutes" in cfg:
            self.tz_offset = timedelta(minutes=int(cfg["tz_offset_minutes"]))
            self.last_checked = self.now()
        if "screensaver" in cfg:
            self.screensaver_enabled = bool(cfg["screensaver"])
            self.screensaver.reset()
        if "screensaver_weather" in cfg:
            self.screensaver.weather_interval = max(0, float(cfg["screensaver_weather"]))
        if "screensaver_interval" in cfg:
            self.screensaver.interval = max(1, float(cfg["screensaver_interval"]))
        if cfg.get("screensaver_bar") in render.SCREENSAVER_BARS:
            self.screensaver_bar = cfg["screensaver_bar"]
        if cfg.get("screensaver_fit") in screensaver.FITS:
            self.screensaver_fit = cfg["screensaver_fit"]
            self.screensaver.library = self._library()
            self.screensaver.reset()
        if cfg.get("screensaver_next") and self.screensaver_enabled:
            if self.screensaver.phase is None:
                self.screensaver.picture(idle=True)  # not idle yet: start the cycle
            self.screensaver.skip()
        if cfg.get("force_full"):
            self.force = FULL
        if cfg.get("force_fast"):
            self.force = FAST

    # --- frames ---

    def update_frame(self):
        """Render the current screen; 'push' it if any pixels changed."""
        self._collect_live()
        self.poll_weather()
        now = self.now()
        flights = self.flights
        _, render.NUMBERS_FAMILY, render.NUMBERS_FEATURES = NUMBER_FONTS[self.number_font]
        birthdays = self.birthday_banner.names(
            now, idle=not flights, today=self.birthday_preview or None
        )
        picture = None
        if self.screensaver_enabled:
            picture = self.screensaver.picture(idle=not flights, banner=bool(birthdays))
        frame = render.render(
            flights,
            now,
            self.weather(now),
            layout=self.layout,
            last_checked=self.last_checked,
            units=self.units,
            marks=self.marks,
            birthdays=birthdays,
            picture=picture.image if picture else None,
            caption=picture.caption if picture else "",
            bar=self.screensaver_bar,
        )
        mode = "flights" if flights else "screensaver" if picture else "idle"
        self.display.update(frame, mode, force=self.force,
                            scene=picture.name if picture else None)
        self.force = None

    def _weather_summary(self):
        w = self.weather(self.now())
        if not w:
            return None
        hours = " ".join(f"{h['hour']}h {round(h['temp'])}° {h['condition']}"
                         for h in w.get("hourly") or [])
        return (f"{round(w['temp'])}° {w['condition']} \u201c{w['label']}\u201d · "
                f"H {round(w['high'])}° L {round(w['low'])}° · {hours}")

    def _screensaver_state(self):
        saver = self.screensaver
        remaining = None
        if self.screensaver_enabled and saver.phase is not None:
            length = saver.interval if saver.phase == screensaver.PICTURE else saver.weather_interval
            remaining = max(0, round(saver.started + length - time.monotonic()))
        return {
            "enabled": self.screensaver_enabled,
            "weather": saver.weather_interval,
            "interval": saver.interval,
            "bar": self.screensaver_bar,
            "fit": self.screensaver_fit,
            "phase": saver.phase if self.screensaver_enabled else None,
            "remaining": remaining,
            "showing": saver.current.caption if saver.current else None,
            "pictures": len(saver.library.names()),
            "demo": self.screensaver_demo,
            "shown": saver.shown,
        }

    @property
    def png(self):
        return self.screen.png

    def state(self):
        self.update_frame()
        km_to = 0.621371 if self.units == "imperial" else 1
        unit = "mi" if self.units == "imperial" else "km"
        return {
            "version": self.screen.version,
            "refresh": self.screen.refresh,
            "bbox": self.screen.bbox,
            "mode": self.display.policy.mode,
            "layout": self.layout,
            "layouts": list(render.LAYOUTS),
            "units": self.units,
            "marks": self.marks,
            "birthday_preview": ", ".join(self.birthday_preview),
            "banner_seconds": self.birthday_banner.duration,
            "number_font": self.number_font,
            "number_fonts": {k: v[0] for k, v in NUMBER_FONTS.items()},
            "source": self.source,
            "zone": self.zone,
            "zones": {k: v["label"] for k, v in ZONES.items()},
            "max_altitude": self.max_altitude,
            "max_altitudes": MAX_ALTITUDES,
            "tar1090_url": self.tar1090_url,
            "live_busy": bool(self.overhead and self.overhead.processing),
            "live_error": self.live_error,
            "live_fetches": self.live_fetches,
            "weather_source": self.weather_source,
            "weather_provider": settings.WEATHER_PROVIDER,
            "weather_busy": self.weather_busy,
            "weather_error": self.weather_error,
            "weather_fetched": self.weather_fetched.strftime("%H:%M:%S")
            if self.weather_fetched
            else None,
            "weather_shown": self._weather_summary(),
            "count": self.sim.target_count,
            "full_every": self.display.policy.full_every,
            "fast_flights": self.display.policy.fast_flights,
            "partials_since_full": self.display.policy.partials,
            "totals": self.screen.totals,
            "screensaver": self._screensaver_state(),
            "last_checked": self.last_checked.strftime("%H:%M:%S")
            if self.last_checked
            else None,
            "flights": [
                {
                    "id": f.get("number") or f.get("callsign") or f.get("registration") or "(hidden)",
                    "route": f"{f['origin'] or '?'} → {f['destination'] or '?'}",
                    "altitude": round(f["altitude"]),
                    "vertical_speed": f["vertical_speed"],
                    "distance": f"{f['distance_km'] * km_to:.1f} {unit}",
                    "plane": f.get("plane") or "",
                }
                for f in self.flights
            ],
        }


MOCKUP = None

# Host names the server answers to. Anything else is refused, which stops DNS
# rebinding (a web page pointing its own domain at this machine). Extend with
# --allow-host to open the mockup from another computer.
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
ALLOWED_HOSTS = set(LOCAL_HOSTS)


def _hostname(value):
    """'localhost:8080' -> 'localhost', '[::1]:8080' -> '::1'; None if unparsable."""
    try:
        return urlsplit("//" + value.strip()).hostname
    except ValueError:
        return None


def host_allowed(host_header, allowed=None):
    """Is the request's Host header one of the allowed names?"""
    allowed = ALLOWED_HOSTS if allowed is None else allowed
    return bool(host_header) and _hostname(host_header) in allowed


def origin_allowed(origin, allowed=None):
    """Is a POST's Origin this mockup's own page? No Origin (curl, scripts) is
    fine: browsers always send one on cross-site POSTs."""
    if not origin:
        return True
    allowed = ALLOWED_HOSTS if allowed is None else allowed
    try:
        parts = urlsplit(origin)
        return parts.scheme == "http" and parts.hostname in allowed
    except ValueError:
        return False


def is_local_bind(host):
    return host in LOCAL_HOSTS


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data):
        self._send(200, json.dumps(data).encode(), "application/json")

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length) or b"{}")

    def _refuse(self, why):
        self._send(403, why.encode(), "text/plain")

    def _host_ok(self):
        if host_allowed(self.headers.get("Host")):
            return True
        self._refuse("unexpected Host header; see --allow-host")
        return False

    def do_GET(self):
        if not self._host_ok():
            return
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif path == "/frame.png":
            with MOCKUP.lock:
                self._send(200, MOCKUP.png, "image/png")
        elif path == "/api/state":
            with MOCKUP.lock:
                self._json(MOCKUP.state())
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if not self._host_ok():
            return
        # Only the mockup's own page may change settings: a JSON content type
        # can't be sent cross-site without a CORS preflight, which this server
        # never answers, and a cross-site Origin is refused outright.
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        if content_type != "application/json":
            self._refuse("Content-Type must be application/json")
            return
        if not origin_allowed(self.headers.get("Origin")):
            self._refuse("cross-origin request refused")
            return
        path = self.path.split("?")[0]
        try:
            body = self._body()
        except ValueError:
            self._send(400, b"bad json", "text/plain")
            return

        with MOCKUP.lock:
            if path == "/api/tick":
                MOCKUP.tick()
            elif path == "/api/config":
                MOCKUP.configure(body)
            else:
                self._send(404, b"not found", "text/plain")
                return
            self._json(MOCKUP.state())

    def log_message(self, fmt, *args):
        pass  # keep the console quiet; the page polls every second


class DualStackServer(ThreadingHTTPServer):
    """Listens on IPv6 and IPv4 at once when bound to '::'."""

    address_family = socket.AF_INET6

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        except (AttributeError, OSError):
            pass
        super().server_bind()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--host", default="localhost",
        help="address to listen on (default localhost). '::' = all IPv4 + IPv6 "
        "interfaces, e.g. inside a container whose port is published",
    )
    parser.add_argument(
        "--allow-host", action="append", default=[], metavar="NAME",
        help="extra Host name the server answers to (repeatable), e.g. this "
        "machine's LAN name or IP when opening the mockup from another computer",
    )
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--home", default=",".join(map(str, DEFAULT_HOME)),
        help="LAT,LON used to sort flights by distance and, rounded to 2 decimals, "
        "for live weather; "
        "defaults to LOCATION_HOME in config.py, else downtown Seattle",
    )
    args = parser.parse_args()

    global MOCKUP
    MOCKUP = Mockup(home=tuple(float(v) for v in args.home.split(",")))

    ALLOWED_HOSTS.update(name.strip("[]").lower() for name in args.allow_host)

    server_class = DualStackServer if ":" in args.host else ThreadingHTTPServer
    server = server_class((args.host, args.port), Handler)
    if not is_local_bind(args.host):
        print(
            f"Warning: listening on {args.host!r}, not just this machine. The mockup "
            "has no login; only requests addressed to "
            f"{', '.join(sorted(ALLOWED_HOSTS))} are answered."
        )
    print(f"E-ink mockup on http://localhost:{args.port}  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
