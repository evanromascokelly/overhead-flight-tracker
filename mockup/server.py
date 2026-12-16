"""Browser mockup of the e-ink flight tracker.

Run from the repo root:

    python -m mockup.server [--port 8080] [--home LAT,LON]

then open http://localhost:8080. The page shows exactly the 1-bit frames the
real panel would receive, rendered by the eink package from either simulated
flights or live FlightRadar24 data (via utilities/overhead_fr24.py, the same
code the tracker uses). Weather is always simulated for now.

The server also emulates the planned refresh policy: a frame is only "pushed"
when its pixels change; a push is a full refresh (with flicker) when switching
between flights and idle or after FULL_EVERY partial refreshes, and a partial
refresh otherwise.
"""

import argparse
import io
import json
import os
import socket
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import ImageChops

from eink import fonts, render
from eink.birthdays import BirthdayBanner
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
DEFAULT_HOME = (47.6062, -122.3321)  # downtown Seattle; used locally only
DEFAULT_LOCATION_NAME = "Seattle"

# Your own area, if config.py (git-ignored) defines it, becomes the default.
try:
    from config import ZONE_HOME

    ZONES = {"home": {"label": "Home (config.py)", "zone": ZONE_HOME}, **ZONES}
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
        self.overhead = None
        self.live_flights = []
        self.live_error = None
        self.live_fetches = 0

        self.layout = "list"
        self.units = "imperial"
        self.marks = "icon"
        self.birthday_preview = []  # names to show regardless of date
        self.birthday_banner = BirthdayBanner()
        self.number_font = "inter_tnum"
        self.full_every = 10
        self.tz_offset = timedelta(0)
        self.last_checked = None

        self.version = 0
        self.frame = None
        self.png = b""
        self.mode = None
        self.refresh = None
        self.bbox = None
        self.partials = 0
        self.totals = {"full": 0, "partial": 0}
        self.force_full = False

    def now(self):
        return datetime.now(timezone.utc).replace(tzinfo=None) + self.tz_offset

    # --- data sources ---

    def _make_overhead(self):
        # Imported lazily so simulated mode works without FlightRadarAPI.
        from utilities.overhead_fr24 import Overhead

        self.overhead = Overhead(
            zone=ZONES[self.zone]["zone"],
            home=self.home,
            min_altitude=100,
            max_altitude=self.max_altitude,
        )

    def tick(self):
        if self.source == "live":
            if self.overhead is None:
                self._make_overhead()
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

    @property
    def flights(self):
        return self.live_flights if self.source == "live" else self.sim.flights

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
        if "count" in cfg:
            count = cfg["count"]
            self.sim.target_count = None if count in (None, "auto") else int(count)
            if self.source == "sim":
                self.tick()
        if cfg.get("source") in ("sim", "live") and cfg["source"] != self.source:
            self.source = cfg["source"]
            self.tick()
        if cfg.get("zone") in ZONES or cfg.get("max_altitude") in MAX_ALTITUDES:
            self.zone = cfg.get("zone") if cfg.get("zone") in ZONES else self.zone
            if cfg.get("max_altitude") in MAX_ALTITUDES:
                self.max_altitude = cfg["max_altitude"]
            self.overhead = None
            self.live_flights = []
            if self.source == "live":
                self.tick()
        if "full_every" in cfg:
            self.full_every = max(1, int(cfg["full_every"]))
        if "tz_offset_minutes" in cfg:
            self.tz_offset = timedelta(minutes=int(cfg["tz_offset_minutes"]))
            self.last_checked = self.now()
        if cfg.get("force_full"):
            self.force_full = True

    # --- frames ---

    def update_frame(self):
        """Render the current screen; 'push' it if any pixels changed."""
        self._collect_live()
        now = self.now()
        flights = self.flights
        _, render.NUMBERS_FAMILY, render.NUMBERS_FEATURES = NUMBER_FONTS[self.number_font]
        birthdays = self.birthday_banner.names(
            now, idle=not flights, today=self.birthday_preview or None
        )
        frame = render.render(
            flights,
            now,
            self.sim.weather(now, self.units, DEFAULT_LOCATION_NAME),
            layout=self.layout,
            last_checked=self.last_checked,
            units=self.units,
            marks=self.marks,
            birthdays=birthdays,
        )
        mode = "flights" if flights else "idle"

        bbox = None
        if self.frame is not None:
            bbox = ImageChops.difference(
                self.frame.convert("L"), frame.convert("L")
            ).getbbox()
            if bbox is None and not self.force_full:
                return

        full = (
            self.frame is None
            or self.force_full
            or mode != self.mode
            or self.partials >= self.full_every
        )
        self.force_full = False

        if full:
            self.refresh = "full"
            self.partials = 0
            bbox = None
        else:
            self.refresh = "partial"
            self.partials += 1
        self.totals[self.refresh] += 1

        buf = io.BytesIO()
        frame.save(buf, format="PNG")
        self.png = buf.getvalue()
        self.frame = frame
        self.mode = mode
        self.bbox = bbox
        self.version += 1

    def state(self):
        self.update_frame()
        km_to = 0.621371 if self.units == "imperial" else 1
        unit = "mi" if self.units == "imperial" else "km"
        return {
            "version": self.version,
            "refresh": self.refresh,
            "bbox": self.bbox,
            "mode": self.mode,
            "layout": self.layout,
            "layouts": list(render.LAYOUTS),
            "units": self.units,
            "marks": self.marks,
            "birthday_preview": ", ".join(self.birthday_preview),
            "number_font": self.number_font,
            "number_fonts": {k: v[0] for k, v in NUMBER_FONTS.items()},
            "source": self.source,
            "zone": self.zone,
            "zones": {k: v["label"] for k, v in ZONES.items()},
            "max_altitude": self.max_altitude,
            "max_altitudes": MAX_ALTITUDES,
            "live_busy": bool(self.overhead and self.overhead.processing),
            "live_error": self.live_error,
            "live_fetches": self.live_fetches,
            "count": self.sim.target_count,
            "full_every": self.full_every,
            "partials_since_full": self.partials,
            "totals": self.totals,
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

    def do_GET(self):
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
    parser.add_argument("--host", default="::", help="'::' = all IPv4 + IPv6")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--home", default=",".join(map(str, DEFAULT_HOME)),
        help="LAT,LON used to sort flights by distance (never sent anywhere); "
        "defaults to LOCATION_HOME in config.py, else downtown Seattle",
    )
    args = parser.parse_args()

    global MOCKUP
    MOCKUP = Mockup(home=tuple(float(v) for v in args.home.split(",")))

    server_class = DualStackServer if ":" in args.host else ThreadingHTTPServer
    server = server_class((args.host, args.port), Handler)
    print(f"E-ink mockup on http://localhost:{args.port}  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
