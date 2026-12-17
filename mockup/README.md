# E-ink display mockup

A browser preview of the 800×480 black/white layouts for the Waveshare 7.5"
e-Paper HAT. Frames are rendered by the `eink` package (the same code that
will drive the real panel) from simulated flights, live FlightRadar24 data or
your own tar1090 receiver (fetched by `utilities/overhead_fr24.py` /
`overhead_tar1090.py`, the tracker's own data code).
Weather is simulated, or live from `utilities/weather.py`.

```
python3 -m venv venv
venv/bin/pip install -r requirements-dev.txt
venv/bin/python -m mockup.server      # from the repo root
```

Pillow alone is enough for simulated data and tar1090; "Live FR24" also
needs FlightRadarAPI, which `requirements-dev.txt` installs.

Open http://localhost:8080.

The mockup is a development tool with no login, so it is locked down:

- It listens on localhost only. Inside a container or VM whose port you
  publish to the host, pass `--host ::` (all interfaces). It then warns at
  startup.
- It only answers requests addressed to `localhost`, `127.0.0.1` or `[::1]`,
  which stops DNS-rebinding tricks. To open it from another computer, pass
  `--host ::` plus `--allow-host NAME` (repeatable) with the name or IP you
  type in that computer's browser.
- Settings can only be changed by its own page: POSTs must be JSON and come
  from an allowed origin.
- A tar1090 URL must be `http://` or `https://`.

It isn't installed or run on the Pi.

The live-data area, the home point (flights are sorted by distance from it)
and the weather location name come from `ZONE_HOME`, `LOCATION_HOME` and
`WEATHER_LOCATION` in your `config.py` when set, else generic Seattle
defaults; `--home LAT,LON` overrides the home point. FR24 only ever receives
the bounding box of the chosen area; live weather sends the home point
rounded to 2 decimal places (~1 km) to the weather provider.

- **Flight data**: Simulated, Live FR24, or Live tar1090 (your own ADS-B
  receiver; enter its URL, prefilled from `TAR1090_URL`), each live source
  with a choice of area and maximum altitude. A live FR24 fetch takes ~1 s
  per flight (details are rate-limited). A failed fetch shows its error in
  red.
- **Weather**: Simulated, or Live weather from `WEATHER_PROVIDER`
  (Open-Meteo by default) for the home point, in the units chosen under
  View. Fetched every 15 min, on Refresh and when the units change. A
  failed fetch shows its error in red and keeps the last good forecast;
  "Weather shown" under Status lists exactly what's drawn, to compare with
  the provider's own forecast.
- **Fetch now / every N s**: runs a data grab (simulated flights move,
  arrive and leave).
- **Simulated flights overhead**: pin the number of flights; 0 shows the
  idle screen.
- **Layout**: `list` (equal rows) or `hero` (nearest flight large).
- **Screensaver**: pictures on the idle screen (`eink/screensaver.py`, see
  `assets/screensaver/README.md`), off unless ticked (or
  `SCREENSAVER_ENABLED` is set). Short weather/picture times (seconds) make
  the cycle easy to watch; **Next picture** jumps ahead; Fill (crop) /
  Whole picture and the bar's position preview `SCREENSAVER_FIT` and
  `SCREENSAVER_BAR`. With no pictures in `SCREENSAVER_DIR`, three generated
  demo pictures (`mockup/demo_pictures.py`) are used. Set 0 flights to see
  the idle screen.
- **Refresh emulation**: the real panel's policy (`eink/refresh.py`). A frame
  is pushed only when pixels change. Startup, switching between flights,
  idle and screensaver, each new screensaver picture, every N partial
  refreshes and once an hour trigger a full refresh (flicker); otherwise
  it's a partial refresh of the changed box, snapped to 8 px columns and
  outlined in pink. "Fast refresh" uses the shorter flashing
  refresh instead of a full one when the flights screen appears and for the
  every-N refresh on it (startup and hourly stay full).

Airline marks (switch under "Flights layout"):

- **Square icons** (default): tail/symbol marks fetched once per airline by
  `utilities/airline_icons.py` into `assets/logos/icons/` — Kiwi.com's 128 px
  set if it has the airline, else Google Flights' 70 px set (the order can
  be changed per airline in `eink/icon_overrides.py`; a failed download is
  retried after `ICON_RETRY_HOURS`, default 6). No icon → a black tile with the airline
  code. Per-airline tweaks (threshold, outline, code tile) live in
  `eink/icon_overrides.py`; override any icon with
  `assets/logos/<ICAO>-icon.png`. Private helicopters (from the type code or
  model) get a helicopter instead of a plane. See `assets/logos/README.md`.
- **Wordmarks**: FR24's wide logos, cached in `assets/logos/fr24/`. Override
  with `assets/logos/<ICAO>.png`.

Both caches and your own overrides are git-ignored (trademarked artwork,
personal use). Logos are converted to pure black/white.
