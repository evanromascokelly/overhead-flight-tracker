# E-ink Overhead Flight Tracker

Shows the aircraft flying over your home on a 7.5" black-and-white e-paper
display, driven by a Raspberry Pi Zero 2 W: airline, flight number, route,
aircraft type, altitude and distance. With nothing overhead it shows the
time, date and weather (and, optionally, aviation pictures).

This is a fork of Colin Waddell's
[FlightTracker](https://github.com/ColinWaddell/FlightTracker), which drives a
64x32 RGB LED matrix. This fork replaces the LED matrix with an 800x480
e-paper panel; the flight-data code and the idea are his (see
[Credits and license](#credits-and-license)). For the LED-matrix version, use
the upstream project.

- 📖 [Colin's blog post about the original project](https://blog.colinwaddell.com/flight-tracker/)
- ☢️ [Why you should **avoid** buying the LED version pre-built from Flight Tracker LED](https://colinwaddell.com/articles/flight-tracker-led-ripoff-part-2-its-so-much-worse)
  - They are being sold with a hidden backdoor allowing remote access to your home network

Contents: [Hardware](#hardware) ·
[Install on the Pi](#install-on-the-pi) · [Configure](#configure) ·
[Run](#run) · [On a laptop](#on-a-laptop-mockup-and-dry-run) ·
[Flight data](#flight-data-flightradar24-or-tar1090) · [Weather](#weather) ·
[Screensaver](#screensaver) · [Birthdays](#birthdays) ·
[Airline logos](#airline-logos-and-icons) · [Tests](#tests) ·
[Performance](#performance) · [Troubleshooting](#troubleshooting) ·
[Credits and license](#credits-and-license)

## Hardware

- **Raspberry Pi Zero 2 W** (512 MB), with a 40-pin header (the "WH" has
  one soldered on). Any Pi with the 40-pin header and a 64-bit OS should
  work too.
- **Waveshare 7.5" e-Paper HAT (V2)**: 800x480, black/white. It plugs
  straight onto the header; on the driver board, leave *Interface Config*
  at 0 (4-wire SPI).
  - **V2 or V2_old:** Waveshare changed the panel in September 2023. Panels
    sold since then use the default `EPD_VERSION = "V2"`; for one bought
    before, set `EPD_VERSION = "V2_old"` in `config.py`. If the picture is
    garbled or a refresh never finishes, try the other one.
- A microSD card (8 GB or more) and a 5 V power supply.

The panel refreshes in about 4 s with a flash (full), 1.5 s (fast) or 0.4 s
without flashing (partial, used for the clock and small changes). It keeps
its picture with no power, so the Pi puts it to sleep between updates.

## Install on the Pi

### 1. The operating system

Flash **Raspberry Pi OS Lite (64-bit)**, based on Debian Trixie, with
[Raspberry Pi Imager](https://www.raspberrypi.com/software/). In the
Imager's settings set a user name and password, your Wi-Fi and enable SSH,
so the Pi is reachable headless. Use the 64-bit OS: every Python package
this needs has a ready-built wheel for it (see [Dependencies](#dependencies)).

Boot it, log in over SSH and update:

```
sudo apt update && sudo apt full-upgrade -y
```

### 2. Enable SPI

The panel is driven over SPI:

```
sudo raspi-config nonint do_spi 0
```

(`0` means enable; or use `sudo raspi-config` → Interface Options → SPI.)
Reboot afterwards. `ls /dev/spidev0.*` should then list the SPI devices.

### 3. Get the code and install

```
cd ~
git clone https://github.com/evanromascokelly/overhead-flight-tracker.git
cd overhead-flight-tracker
./deploy/install.sh
```

`deploy/install.sh` does the steps below; it can be run again safely (e.g.
after an update). To do them by hand instead:

```
# GPIO/SPI stack from apt (not pip), plus venv support and libraqm for
# Pillow's text layout
sudo apt install -y git python3-venv python3-pip \
    python3-spidev python3-gpiozero python3-lgpio libraqm0

# your user needs the spi and gpio groups (the default user has them)
sudo usermod -aG spi,gpio "$USER"

# a virtualenv that can see the apt GPIO packages
python3 -m venv --system-site-packages venv
venv/bin/pip install -r requirements.txt

cp config.example.py config.py

# the service (edit User= and the paths first if yours differ from
# user "pi" and /home/pi/overhead-flight-tracker)
sudo cp deploy/flight-tracker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable flight-tracker
```

### Dependencies

- `requirements.txt`: Pillow and FlightRadarAPI with its dependencies, all
  pinned. On 64-bit Raspberry Pi OS (aarch64, Python 3.13) every one of
  them, including FlightRadarAPI's `curl_cffi`, installs from a PyPI wheel:
  nothing is compiled on the Zero.
- The GPIO stack (`spidev`, `gpiozero`, `lgpio`) comes from apt, which is
  why the virtualenv uses `--system-site-packages`. Nothing runs as root.
- On the 32-bit OS PyPI has a `curl_cffi` wheel (armv7l) but none for
  Pillow, cffi or Brotli; pip then has to find them on piwheels or build
  them from source, which is slow (or fails) on a 512 MB Pi. Use 64-bit.

### 4. Harden (optional)

`deploy/harden.sh` locks the Pi down for life on someone's home network. The
tracker only makes outbound connections, so nothing needs to reach it from
the LAN. The script is separate from `install.sh`: run it before or after,
and again later: a second run changes nothing, and changed options take
effect (KEEP_BLUETOOTH and KEEP_AVAHI only switch things off, never back on).

**It blocks SSH from the LAN.** Afterwards the Pi only accepts connections
over [Tailscale](https://tailscale.com/), so set Tailscale up first and run
the script from a Tailscale session. It refuses to run otherwise. For a Pi
without Tailscale, add `ALLOW_LAN_SSH=1`. It also turns off password
logins, so it stops if your user has no SSH key, unless you're connected
with `tailscale ssh` (which needs no key).

```
tailscale ssh <user>@<pi>          # from your computer
cd ~/overhead-flight-tracker
sudo TARGET_USER="$USER" ./deploy/harden.sh
sudo reboot
```

What it changes (the header of the script has the details and options):

- **Firewall (ufw):** all inbound traffic dropped except Tailscale; outbound
  allowed. If ufw has any other rules, the script resets it, which also
  restores ufw's `before.rules` and `after.rules` to their defaults (dated
  copies are kept in `/etc/ufw`).
- **Automatic updates:** `unattended-upgrades` for Debian security updates,
  the Raspberry Pi archive (kernel and firmware) and Tailscale, rebooting
  at 04:00 when an update needs it (`REBOOT_TIME=HH:MM` to change). The
  tracker starts again at boot.
- **SSH (OpenSSH):** keys only, no root, only `TARGET_USER`, no forwarding.
  `tailscale ssh` doesn't use OpenSSH: its access follows your tailnet
  policy.
- **Kernel and network:** no IP forwarding, redirects or source routing;
  unused network protocols can't load; `/dev/shm` noexec. (USB storage
  is built into the Pi's kernel and can't be blocked this way; physical
  access is out of scope anyway, see below.)
- **Less running:** Bluetooth and avahi (mDNS, `<host>.local`) off
  (`KEEP_BLUETOOTH=1`, `KEEP_AVAHI=1` to keep them).
- **Smaller things:** `su` limited to the sudo group, persistent journal
  capped at 100 MB, legacy telnet/ftp clients removed, cron permissions,
  login banners.

Before changing an existing file it keeps a copy, `<file>.pre-harden`; new
settings go in drop-in files with `hardening` in the name. Nothing the
tracker uses is affected: SPI and GPIO are untouched, and the service needs
no inbound connections.

The script can't protect against someone with the SD card in hand: the
Wi-Fi password and everything else on it are readable. And if the
tracker's user has passwordless sudo (the Raspberry Pi OS default for the
first user), anything that compromised the tracker would be root; the
script warns about this at the end.

## Configure

All settings live in `config.py` in the repo root, which is **git-ignored**:
your home location, birthdays and API keys stay on the Pi and out of the
repo. `config.example.py` lists every setting with its default and an
explanation (using downtown Seattle as the example location); copy it and
edit it:

```
cp config.example.py config.py
nano config.py
```

A setting left out of `config.py` keeps its default (`eink/settings.py` has
the full list). The ones to change first:

| Setting | What |
| --- | --- |
| `ZONE_HOME` | the box flights are searched in: a size in miles around `LOCATION_HOME` (default 10 × 10), around another centre or from a top-left corner, or four corners in degrees; only this box is sent to FlightRadar24 |
| `LOCATION_HOME` | your home point: flights are sorted by distance from it, and the weather is for it |
| `MIN_ALTITUDE`, `MAX_ALTITUDE` | altitude band in feet (drop planes on the ground, or cruising far above) |
| `WEATHER_LOCATION` | the place name shown with the weather |
| `UNITS` | `"imperial"` (ft, mi, °F) or `"metric"` (ft, km, °C) |
| `CLOCK_24H`, `DATE_DAY_FIRST` | clock and date format |
| `LAYOUT` | flights screen: `"list"` (equal rows) or `"hero"` (nearest flight large) |
| `LOGO_STYLE` | `"icon"` (square tail icons) or `"wordmark"` (FR24's wide logos) |
| `EPD_VERSION` | `"V2"`, or `"V2_old"` for panels from before September 2023 |
| `FULL_REFRESH_EVERY`, `FULL_REFRESH_INTERVAL`, `FAST_REFRESH_FLIGHTS` | when the panel does a full (flashing) refresh to clear ghosting |
| `TAR1090_URL` | use your own ADS-B receiver instead of FlightRadar24 |
| `WEATHER_PROVIDER`, `OPENWEATHER_API_KEY` | weather source |
| `BIRTHDAYS` | names and dates for a birthday banner |
| `SCREENSAVER_*` | pictures on the idle screen |
| `ICON_OVERRIDES` | per-airline icon tweaks |

Restart the service after changing `config.py`:
`sudo systemctl restart flight-tracker`.

## Run

The service starts at boot, runs as your user (in the `spi` and `gpio`
groups) and logs to the journal. It restarts itself if it crashes.

```
sudo systemctl start flight-tracker     # or reboot
systemctl status flight-tracker         # running? memory use
journalctl -u flight-tracker -f         # follow the log
sudo systemctl stop flight-tracker
```

To run it by hand instead (stop the service first, only one program can
drive the panel):

```
venv/bin/python flight-tracker.py       # Ctrl-C to stop
venv/bin/python flight-tracker.py -v    # with debug logging
```

To update:

```
git pull
venv/bin/pip install -r requirements.txt
sudo systemctl restart flight-tracker
```

## On a laptop: mockup and dry run

Everything except the panel runs on a laptop (macOS, Linux, Windows) with
Python 3.11 or newer:

```
python3 -m venv venv
venv/bin/pip install -r requirements-dev.txt
```

- **Browser mockup**: `venv/bin/python -m mockup.server`, then open
  http://localhost:8080. It renders the real screens from simulated flights,
  live FlightRadar24 data or your tar1090 receiver, emulates the refresh
  policy and lets you try every layout and option. See
  [mockup/README.md](mockup/README.md).
- **Dry run**: the real app loop, writing each frame the panel would get to
  `./frames/` as PNGs instead (`--out DIR` to change it, `--latest-only` to
  keep just `latest.png`):

  ```
  venv/bin/python flight-tracker.py --dry-run             # live data
  venv/bin/python flight-tracker.py --dry-run --simulate  # simulated flights and weather
  ```

Both read your `config.py` if there is one, else the Seattle defaults.

## Flight data: FlightRadar24 or tar1090

### FlightRadar24 (default)

Flights come from FlightRadar24 through the unofficial
[FlightRadarAPI](https://github.com/JeanExtreme002/FlightRadarAPI) package:
every `FETCH_INTERVAL` (30) seconds, the flights inside `ZONE_HOME` between
`MIN_ALTITUDE` and `MAX_ALTITUDE`, then each one's details (airline, route,
aircraft). Only the `ZONE_HOME` box is sent, never `LOCATION_HOME`; a box
given in miles has its corners rounded outward to 2 decimal places (~1 km),
so one centred on `LOCATION_HOME` doesn't give it away exactly. No
account is needed. It's meant for personal use; mind FlightRadar24's terms.

If FlightRadar24 can't be reached for `STALE_AFTER` (300) seconds the
screen says "Flight data delayed" and falls back to the idle screen until
data comes back.

### Your own ADS-B receiver (tar1090)

If you run your own receiver with [tar1090](https://github.com/wiedehopf/tar1090)
(readsb, or a [PiAware](https://www.flightaware.com/adsb/piaware/) /
[dump1090-fa](https://github.com/flightaware/dump1090) setup), you can use it
instead of FlightRadar24. It needs to be reachable from the tracker, with
tar1090-db enrichment active (the default in most installations; it provides
the aircraft types).

Find its `aircraft.json` URL by trying these in a browser, with your
receiver's host name or IP, until one returns JSON with an `"aircraft"` list:

```
http://your-receiver/tar1090/data/aircraft.json
http://your-receiver:8080/data/aircraft.json
http://your-receiver/dump1090-fa/data/aircraft.json
http://your-receiver/skyaware/data/aircraft.json
```

Then set it in `config.py` (the tar1090 page's base URL, e.g.
`http://your-receiver/tar1090`, also works):

```python
TAR1090_URL = "http://your-receiver:8080/data/aircraft.json"
```

With `TAR1090_URL` set, FlightRadar24 isn't used at all. `ZONE_HOME`,
`LOCATION_HOME` and the altitude limits apply the same way. Differences:

- The aircraft type comes from the tar1090 database.
- Origin, destination and flight number are looked up from the
  [adsb.im](https://adsb.im) route API by callsign, in one request per
  fetch, with an 8-hour local cache. Only the callsigns and positions of the
  aircraft shown are sent, never your home location.
- Airline names and icons come from the callsign prefix (`eink/airlines.py`);
  callsigns without one (e.g. `N4821Q`) are shown as private flights.
- No rate limits; positions are your receiver's, in real time.
- Only square icons are downloaded. For `LOGO_STYLE = "wordmark"`, provide
  your own `assets/logos/<ICAO>.png`, or the airline name is shown.

## Weather

The idle screen shows the current conditions, today's high and low and the
next few hours, fetched every `WEATHER_INTERVAL` (900) seconds.

- `WEATHER_PROVIDER = "open-meteo"` (default): [Open-Meteo](https://open-meteo.com),
  free, no API key.
- `WEATHER_PROVIDER = "openweather"`: OpenWeather's One Call API 3.0 with
  `OPENWEATHER_API_KEY`. It needs the "One Call by Call" subscription (free
  up to 1,000 calls a day); a plain free key isn't enough.

The weather is for `LOCATION_HOME`, **rounded to 2 decimal places (~1 km)**
before it's sent to the provider. `WEATHER_LOCATION` is only the name shown
on screen. If a fetch fails the last forecast stays up (for up to 3 hours).

## Screensaver

Optional (`SCREENSAVER_ENABLED = True`): while nothing is overhead, the
clock-and-weather screen alternates with full-screen pictures of your
choosing from `assets/screensaver/`, dithered to black and white, with a
slim clock bar. `SCREENSAVER_WEATHER_INTERVAL` and `SCREENSAVER_INTERVAL`
(seconds) set how long each shows. Pictures aren't committed to the repo;
see [assets/screensaver/README.md](assets/screensaver/README.md) for
settings and public-domain sources.

## Birthdays

`BIRTHDAYS` in `config.py` puts a banner on the idle screen on those days,
for `BIRTHDAY_BANNER_SECONDS` each time the idle screen appears:

```python
BIRTHDAYS = {"Alex": "March 14", "Sam": "12-16"}
```

Dates like `"March 14"`, `"Mar 14"`, `"14 March"`, `"03-14"` or `"3/14"`, no
year. Keep them in `config.py` (git-ignored), not in the code.

## Airline logos and icons

Airline marks are trademarks, so no artwork is committed. The tracker
downloads them the first time it sees an airline and caches them in
`assets/logos/` (git-ignored): the square icon, and with FlightRadar24 data
also FR24's wordmark. Without one it shows a black tile with the airline
code (`LOGO_STYLE = "icon"`) or the airline's name in bold (`"wordmark"`). You can tweak or replace individual icons; see
[assets/logos/README.md](assets/logos/README.md).

## Tests

```
venv/bin/pip install -r requirements-dev.txt
venv/bin/python -m pytest
```

The tests need no network and no hardware. `tests/test_config_example.py`
checks that `config.example.py` lists exactly the settings in
`eink/settings.py`.

## Performance

Things to check on a Zero 2 W (512 MB); numbers to be filled in from a real
device:

| What | How |
| --- | --- |
| Render time per frame | the log's `push ...: render X s, push Y s` lines, and the hourly `stats:` line (average render time, pushes per refresh type) |
| Flight fetch time | the `fetched N flights in X s` lines (runs in a background thread; FR24 details take ~1 s per flight) |
| Memory | `systemctl status flight-tracker` (Memory:), or `ps -o rss,vsz,pcpu,cmd -C python` |
| CPU, idle and while fetching | `systemd-cgtop` (the `flight-tracker.service` row), or `top -p $(pgrep -f flight-tracker.py)` |

The panel is asleep between updates; a full refresh blocks the loop for
about 4 s, a partial one for under a second.

## Troubleshooting

- **Look at the log first:** `journalctl -u flight-tracker -b` (this boot),
  `-f` to follow it. `systemctl status flight-tracker` shows whether it is
  running and how often it restarted.
- **Test the panel on its own:** stop the service, then
  `venv/bin/python -m eink.hwtest` cycles full, fast and partial refreshes
  and logs how long each step takes (`--version V2_old` for older panels,
  `--partials N`, `--no-fast`).
- **Nothing happens / the refresh never finishes:** check SPI is on
  (`ls /dev/spidev0.*`), the HAT is seated on all 40 pins, and try the other
  `EPD_VERSION`.
- **Permission denied on `/dev/spidev0.0` or GPIO:** your user needs the
  `spi` and `gpio` groups (`groups` to check; `sudo usermod -aG spi,gpio
  $USER`, then log in again or reboot).
- **`No module named 'spidev'` or `'gpiozero'`:** install the apt packages
  and make sure the venv was created with `--system-site-packages`
  (`grep system-site venv/pyvenv.cfg` should say `true`; otherwise delete
  `venv/` and create it again).
- **"Flight data delayed":** FlightRadar24 (or your tar1090) isn't
  answering; the log says why. Check the Pi's network and the time
  (`timedatectl`).
- **No weather:** look for `weather fetch failed` in the log.
- **Ghosting:** lower `FULL_REFRESH_EVERY` or `FULL_REFRESH_INTERVAL`.

## Credits and license

The original FlightTracker was created by
[Colin Waddell](https://github.com/ColinWaddell): see the
[upstream repository](https://github.com/ColinWaddell/FlightTracker) and his
[blog post](https://blog.colinwaddell.com/flight-tracker/). This fork keeps
his license and copyright notice.

The Waveshare e-Paper driver in `eink/waveshare_epd/` is Waveshare's (MIT
license, see the file headers); the Inter typeface in `fonts/inter/` is
under the SIL Open Font License (`fonts/inter/LICENSE-Inter.txt`).

### License Update

As of April 2025, Flight Tracker is released under the GNU General Public License v3.0

You’re welcome to use, modify, and share the code—just keep it under the same license and include
proper attribution (retain my copyright and license notice). See LICENSE for details.

[I had to add this license as folks have started selling these online as their own with zero attribution](https://colinwaddell.com/articles/flight-radar-ripoff). Open-source projects like this are our CVs: they show peers and potential employers what we can do. Passing off someone else’s work as your own robs us of our chance to promote ourselves.
