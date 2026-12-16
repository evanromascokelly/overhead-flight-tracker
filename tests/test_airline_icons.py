"""Airline icon cache (downloads stubbed, clock injected), per-airline
overrides, the code-tile fallback and helicopter detection."""

import io
import json
import os

import pytest
from PIL import Image, ImageDraw

from eink import aircraft, icon_overrides, icons, logos, settings
from utilities import airline_icons
from utilities.airline_icons import IconCache

HOUR = 3600
KIWI = "https://images.kiwi.com/airlines/128x128/{}.png"
GOOGLE = "https://www.gstatic.com/flights/airline_logos/70px/{}.png"


def png(size=64, colour=(200, 20, 40), box=None):
    """A PNG: white square with a coloured box (default: the middle half)."""
    image = Image.new("RGB", (size, size), "white")
    box = box or (size // 4, size // 4, size * 3 // 4, size * 3 // 4)
    ImageDraw.Draw(image).rectangle(box, fill=colour)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


class Net:
    """Stub network: url -> bytes (missing -> None). Records every request."""

    def __init__(self, responses=None):
        self.responses = dict(responses or {})
        self.requests = []

    def __call__(self, url):
        self.requests.append(url)
        return self.responses.get(url)


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def no_overrides(monkeypatch):
    monkeypatch.setattr(icon_overrides, "ICON_OVERRIDES", {})
    monkeypatch.setattr(settings, "ICON_OVERRIDES", {})


def cache(tmp_path, net, clock, **kw):
    return IconCache(str(tmp_path / "icons"), download=net, clock=clock,
                     retry_after=6 * HOUR, upgrade_after=24 * HOUR, **kw)


def source(tmp_path, icao):
    return airline_icons.cached_source(icao, str(tmp_path / "icons"))


# --- download, retry and upgrade ---------------------------------------------


def test_kiwi_first_and_no_network_once_cached(tmp_path, no_overrides):
    net, clock = Net({KIWI.format("AS"): png(128), GOOGLE.format("AS"): png(70)}), Clock()
    c = cache(tmp_path, net, clock)
    path = c.ensure("AS", "ASA")
    assert path and os.path.exists(path)
    assert source(tmp_path, "ASA") == "kiwi"
    assert net.requests == [KIWI.format("AS")]

    clock.now += 1000 * HOUR
    assert c.ensure("AS", "ASA") == path
    assert len(net.requests) == 1  # best source cached: never asks again


def test_failed_download_backs_off_then_retries(tmp_path, no_overrides):
    net, clock = Net(), Clock()
    c = cache(tmp_path, net, clock)
    assert c.ensure("ZZ", "ZZZ") is None
    assert len(net.requests) == 2  # both sources tried once

    for _ in range(10):  # every fetch within the back-off: no requests
        clock.now += 0.5 * HOUR
        assert c.ensure("ZZ", "ZZZ") is None
    assert len(net.requests) == 2

    clock.now += 1.1 * HOUR  # 6.1 h after the failure
    net.responses[GOOGLE.format("ZZ")] = png(70)
    assert c.ensure("ZZ", "ZZZ")
    assert len(net.requests) == 4
    assert source(tmp_path, "ZZZ") == "google"


def test_back_off_survives_a_restart(tmp_path, no_overrides):
    net, clock = Net(), Clock()
    cache(tmp_path, net, clock).ensure("ZZ", "ZZZ")
    clock.now += HOUR
    cache(tmp_path, net, clock).ensure("ZZ", "ZZZ")  # a new process, same disk
    assert len(net.requests) == 2


def test_lower_source_is_upgraded_when_the_better_one_appears(tmp_path, no_overrides):
    net, clock = Net({GOOGLE.format("KN"): png(70)}), Clock()
    c = cache(tmp_path, net, clock)
    path = c.ensure("KN", "KNX")
    assert source(tmp_path, "KNX") == "google"

    clock.now += 2 * HOUR  # not due yet
    c.ensure("KN", "KNX")
    assert len(net.requests) == 2

    clock.now += 23 * HOUR  # due: only the better source is asked
    c.ensure("KN", "KNX")
    assert net.requests[2:] == [KIWI.format("KN")]
    assert source(tmp_path, "KNX") == "google"

    clock.now += 25 * HOUR
    net.responses[KIWI.format("KN")] = png(128)
    assert c.ensure("KN", "KNX") == path
    assert source(tmp_path, "KNX") == "kiwi"
    assert Image.open(path).size == (128, 128)


def test_legacy_icon_without_a_recorded_source_is_upgraded(tmp_path, no_overrides):
    icon_dir = tmp_path / "icons"
    icon_dir.mkdir()
    (icon_dir / "ASA.png").write_bytes(png(70))  # cached before sources.json existed
    net, clock = Net({KIWI.format("AS"): png(128)}), Clock()
    c = cache(tmp_path, net, clock)
    c.ensure("AS", "ASA")
    assert source(tmp_path, "ASA") == "kiwi"
    assert Image.open(icon_dir / "ASA.png").size == (128, 128)


def test_failed_upgrade_keeps_the_cached_icon(tmp_path, no_overrides):
    icon_dir = tmp_path / "icons"
    icon_dir.mkdir()
    (icon_dir / "ASA.png").write_bytes(png(70))
    c = cache(tmp_path, Net(), Clock())
    assert c.ensure("AS", "ASA") == str(icon_dir / "ASA.png")
    assert Image.open(icon_dir / "ASA.png").size == (70, 70)


def test_placeholders_and_tiny_images_are_rejected(tmp_path, no_overrides, monkeypatch):
    placeholder = png(128, colour=(0, 170, 140))
    monkeypatch.setattr(airline_icons, "PLACEHOLDERS",
                        {__import__("hashlib").sha256(placeholder).hexdigest()})
    net = Net({KIWI.format("WN"): placeholder, GOOGLE.format("WN"): png(70)})
    cache(tmp_path, net, Clock()).ensure("WN", "SWA")
    assert source(tmp_path, "SWA") == "google"

    net = Net({KIWI.format("XX"): png(16), GOOGLE.format("XX"): b"\x89PNG not really"})
    assert cache(tmp_path, net, Clock()).ensure("XX", "XXX") is None


def test_preferred_source_is_tried_first(tmp_path):
    overrides = {"DAL": {"source": "google"}}
    net = Net({KIWI.format("DL"): png(128), GOOGLE.format("DL"): png(70)})
    cache(tmp_path, net, Clock(), overrides=overrides).ensure("DL", "DAL")
    assert net.requests == [GOOGLE.format("DL")]
    assert source(tmp_path, "DAL") == "google"


def test_tile_airlines_are_not_downloaded(tmp_path):
    net = Net({KIWI.format("AA"): png(128)})
    c = cache(tmp_path, net, Clock(), overrides={"AAL": {"tile": True}})
    assert c.ensure("AA", "AAL") is None
    assert net.requests == []


def test_force_refresh_ignores_back_off(tmp_path, no_overrides):
    net, clock = Net(), Clock()
    c = cache(tmp_path, net, clock)
    c.ensure("AS", "ASA")
    net.responses[KIWI.format("AS")] = png(128)
    assert c.ensure("AS", "ASA") is None  # backing off
    assert c.ensure("AS", "ASA", force=True)
    assert source(tmp_path, "ASA") == "kiwi"


def test_cli_status_and_refresh(tmp_path, no_overrides, monkeypatch, capsys):
    monkeypatch.setattr(airline_icons, "ICON_DIR", str(tmp_path / "icons"))
    monkeypatch.setattr(airline_icons, "_download",
                        Net({KIWI.format("AS"): png(128)}))
    airline_icons.main(["--refresh", "ASA", "XYZ", "QQQ=QQ"])
    out = capsys.readouterr().out
    assert "ASA: kiwi" in out
    assert "XYZ: unknown IATA code" in out
    assert "QQQ: no icon found" in out
    airline_icons.main([])
    assert "ASA  kiwi" in capsys.readouterr().out


def test_no_icon_without_codes(tmp_path):
    net = Net()
    assert cache(tmp_path, net, Clock()).ensure("", "ASA") is None
    assert cache(tmp_path, net, Clock()).ensure("AS", "") is None
    assert net.requests == []


# --- rendering: overrides and fallbacks --------------------------------------


def write_icon(tmp_path, icao, data, src=None):
    """Put an icon in the (test) download cache, recording its source."""
    icon_dir = tmp_path / "icons"
    icon_dir.mkdir(exist_ok=True)
    (icon_dir / f"{icao}.png").write_bytes(data)
    state_path = icon_dir / airline_icons.STATE_FILE
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    state[icao] = {"source": src, "checked": 0}
    state_path.write_text(json.dumps(state))


def black_pixels(image):
    return image.tobytes().count(0)


PINK = (230, 120, 120)  # luminance ~153


def test_threshold_override(tmp_path, monkeypatch):
    write_icon(tmp_path, "XAA", png(128, PINK))
    monkeypatch.setattr(icon_overrides, "ICON_OVERRIDES", {})
    monkeypatch.setattr(settings, "ICON_OVERRIDES", {})
    assert black_pixels(logos.load_icon("XAA", 54)) > 0  # pink -> black at 200

    monkeypatch.setattr(settings, "ICON_OVERRIDES", {"XAA": {"threshold": 100}})
    icon = logos.load_icon("XAA", 54)
    assert icon is not None and black_pixels(icon) == 0  # pink is lighter than 100


def test_source_scoped_override_only_applies_to_that_source(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ICON_OVERRIDES", {})
    monkeypatch.setattr(icon_overrides, "ICON_OVERRIDES",
                        {"XAA": {"source": "kiwi", "threshold": 100}})
    write_icon(tmp_path, "XAA", png(70, PINK), src="google")
    assert black_pixels(logos.load_icon("XAA", 54)) > 0  # default threshold
    write_icon(tmp_path, "XAA", png(128, PINK, box=(10, 10, 100, 100)), src="kiwi")
    os.utime(tmp_path / "icons" / "XAA.png", (2e9, 2e9))  # newer file -> reloaded
    assert black_pixels(logos.load_icon("XAA", 54)) == 0


def test_outline_mode_hollows_out_shapes(tmp_path, monkeypatch):
    write_icon(tmp_path, "XAA", png(128, (0, 0, 0)))
    monkeypatch.setattr(icon_overrides, "ICON_OVERRIDES", {})
    monkeypatch.setattr(settings, "ICON_OVERRIDES", {})
    filled = logos.load_icon("XAA", 54)
    monkeypatch.setattr(settings, "ICON_OVERRIDES", {"XAA": {"mode": "outline"}})
    outline = logos.load_icon("XAA", 54)
    assert 0 < black_pixels(outline) < black_pixels(filled) / 3
    assert outline.getpixel((27, 27)) == 255  # middle is white


def render_icon(flight, size=54):
    image = Image.new("L", (size, size), 255)
    logos.draw_airline_icon(image, ImageDraw.Draw(image), (0, 0, size, size), flight)
    return image


def test_tile_override_draws_the_code_tile(tmp_path, monkeypatch, drawn):
    write_icon(tmp_path, "AAL", png(128))
    monkeypatch.setattr(settings, "ICON_OVERRIDES", {})
    assert logos.load_icon("AAL", 54) is None  # the default table says tile
    render_icon({"airline_icao": "AAL", "airline_iata": "AA"})
    assert [t["text"] for t in drawn.texts] == ["AA"]


def test_missing_icon_falls_back_to_the_code_tile(drawn):
    image = render_icon({"airline_icao": "ZZZ", "airline_iata": "ZZ"})
    assert [t["text"] for t in drawn.texts] == ["ZZ"]
    assert image.getpixel((27, 4)) == 0  # black tile


def test_your_own_icon_wins_even_over_a_tile_override(tmp_path, monkeypatch):
    (tmp_path / "logos").mkdir()
    (tmp_path / "logos" / "AAL-icon.png").write_bytes(png(128, (0, 0, 0)))
    monkeypatch.setattr(settings, "ICON_OVERRIDES", {})
    assert logos.load_icon("AAL", 54) is not None


def test_alias_uses_the_other_airlines_icon_when_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ICON_OVERRIDES", {})
    write_icon(tmp_path, "QXE", png(128, (0, 0, 0), box=(0, 0, 20, 127)))
    own = logos.load_icon("QXE", 54)
    write_icon(tmp_path, "ASA", png(128, (0, 0, 0)), src="kiwi")
    aliased = logos.load_icon("QXE", 54)
    assert aliased.tobytes() == logos.load_icon("ASA", 54).tobytes()
    assert aliased.tobytes() != own.tobytes()


def test_config_overrides_merge_over_the_defaults(monkeypatch):
    monkeypatch.setattr(settings, "ICON_OVERRIDES", {"CAL": {"threshold": 140}})
    assert icon_overrides.icon_override("CAL") == {"threshold": 140}
    assert icon_overrides.icon_override("AAL") == {"tile": True}
    assert icon_overrides.icon_override("XYZ") == {}


# --- helicopters ---------------------------------------------------------------


@pytest.mark.parametrize("flight, rotorcraft", [
    ({"aircraft_code": "R44"}, True),
    ({"aircraft_code": "ec35"}, True),
    ({"aircraft_code": "B429"}, True),
    ({"aircraft_code": "A139"}, True),
    ({"aircraft_code": "S76"}, True),
    ({"category": "A7"}, True),
    ({"plane": "Robinson R44 Raven II"}, True),
    ({"plane": "Airbus Helicopters H135"}, True),
    ({"plane": "Eurocopter EC130 B4"}, True),
    ({"plane": "Bell 407GXi"}, True),
    ({"plane": "Bell 206B JetRanger III"}, True),
    ({"plane": "Sikorsky S-92"}, True),
    ({"plane": "AgustaWestland AW139"}, True),
    ({"plane": "ROBINSON R-44"}, True),  # tar1090's desc
    ({"plane": "MD Helicopters MD 500E"}, True),
    ({"aircraft_code": "C172", "plane": "Cessna 172S Skyhawk SP"}, False),
    ({"aircraft_code": "B738", "plane": "Boeing 737-890"}, False),
    ({"aircraft_code": "BL8", "plane": "Bellanca 8KCAB Decathlon"}, False),
    ({"aircraft_code": "DHC3", "plane": "DHC-3T Otter", "category": "A1"}, False),
    ({"aircraft_code": "H25B", "plane": "Hawker 800XP"}, False),
    ({"aircraft_code": "AT76", "plane": "ATR 72-600"}, False),
    ({"plane": "Schweizer SGS 2-33A"}, False),  # a glider
    ({}, False),
])
def test_rotorcraft_detection(flight, rotorcraft):
    assert aircraft.is_rotorcraft(flight) is rotorcraft


@pytest.mark.parametrize("draw_mark", ["icon", "wordmark"])
@pytest.mark.parametrize("flight, glyph", [
    ({"private": True, "aircraft_code": "R44", "plane": "Robinson R44"}, "helicopter"),
    ({"private": True, "aircraft_code": "C172", "plane": "Cessna 172"}, "plane"),
])
def test_private_flights_get_the_right_glyph(monkeypatch, draw_mark, flight, glyph):
    calls = []
    for kind in ("plane", "helicopter"):
        monkeypatch.setattr(icons, kind, lambda *a, kind=kind, **k: calls.append(kind))
    image = Image.new("L", (200, 60), 255)
    draw = ImageDraw.Draw(image)
    if draw_mark == "icon":
        logos.draw_airline_icon(image, draw, (0, 0, 54, 54), flight)
    else:
        logos.draw_airline_mark(image, draw, (0, 0, 150, 38), flight)
    assert calls == [glyph]


def test_helicopter_glyph_draws_inside_its_box():
    image = Image.new("L", (100, 100), 255)
    icons.helicopter(ImageDraw.Draw(image), (20, 20, 80, 80), heading=37)
    box = Image.eval(image, lambda p: 255 - p).getbbox()
    assert box and 18 <= box[0] and 18 <= box[1] and box[2] <= 82 and box[3] <= 82


def test_download_survives_truncated_response(monkeypatch):
    """IncompleteRead and friends are HTTPExceptions, not OSErrors."""
    import http.client

    class Truncated:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            raise http.client.IncompleteRead(b"\x89PNG", 1000)

    monkeypatch.setattr(airline_icons._opener, "open", lambda *a, **k: Truncated())
    assert airline_icons._download("https://example.invalid/AS.png") is None
