"""The real panel: a thin wrapper around Waveshare's 7.5" V2 driver.

`EPaper.show(image, refresh, bbox)` wakes the panel, sends the frame with a
"full", "fast" or "partial" refresh, and puts it back into deep sleep, so the
panel is only powered while it updates.

The driver (eink/waveshare_epd) is imported on first use only: it needs
spidev and gpiozero and claims GPIO pins on import, so everything else in the
package, including this module, imports fine on a laptop.

Partial refreshes don't use the driver's display_Partial(): it has an
operator-precedence bug in its x-alignment check, and it always sends a whole
screen's worth of bytes (48000) whatever the window size. Instead the same
command sequence is sent here with a buffer of exactly the window's size, and
the controller's "old" image for the window is rewritten from the frame we
know is on the panel, so the partial waveform is right even if deep sleep
lost the controller's RAM.
"""

import importlib
import logging
import time

from PIL import Image

from eink import HEIGHT, WIDTH
from eink.refresh import FAST, FULL, PARTIAL, changed_bbox, snap_bbox

logger = logging.getLogger(__name__)

VERSIONS = ("V2", "V2_old")  # V2_old: panels sold before September 2023
try:
    from config import EPD_VERSION
except (ModuleNotFoundError, NameError, ImportError):
    EPD_VERSION = "V2"

_INVERT = bytes(255 - i for i in range(256))


def to_1bit(image):
    """The image as an 800x480 mode-"1" image (thresholded, not dithered)."""
    if image.size != (WIDTH, HEIGHT):
        raise ValueError(f"image must be {WIDTH}x{HEIGHT}, got {image.size[0]}x{image.size[1]}")
    if image.mode != "1":
        image = image.convert("L").point(lambda v: 255 if v >= 128 else 0).convert("1")
    return image


def full_buffer(image):
    """Whole-screen buffer for the driver's display(): rows of 100 bytes,
    most significant bit = leftmost pixel, 1 = black (as its getbuffer())."""
    return to_1bit(image).tobytes("raw").translate(_INVERT)


def pack_region(image, bbox):
    """Buffer for a partial-refresh window: the pixels inside `bbox` (x0 and
    x1 multiples of 8, exclusive x1/y1), rows of (x1 - x0) / 8 bytes, most
    significant bit = leftmost pixel. Polarity is PIL's, 1 = white: in
    partial mode the driver inverts its data polarity (VCOM/data interval
    0xA9), and its own display_Partial() sends ~getbuffer(), i.e. this."""
    x0, y0, x1, y1 = bbox
    if x0 % 8 or x1 % 8 or not (0 <= x0 < x1 <= WIDTH and 0 <= y0 < y1 <= HEIGHT):
        raise ValueError(f"bad partial window {bbox}")
    return to_1bit(image).crop(bbox).tobytes("raw")


def load_driver(version=EPD_VERSION):
    """Waveshare's EPD object for this panel version ("V2" or "V2_old")."""
    if version not in VERSIONS:
        raise ValueError(f"EPD_VERSION must be one of {VERSIONS}, not {version!r}")
    module = importlib.import_module(f"eink.waveshare_epd.epd7in5_{version}")
    return module.EPD()


class EPaper:
    """Hardware backend. Same interface as the dev backends in eink.display:
    show(image, refresh, bbox=None) and close().

    driver:          a Waveshare EPD object (default: loaded on first use for
                     `version`); tests pass a fake.
    clear_on_start:  clear the panel before the first full refresh, as
                     Waveshare advise after waking from deep sleep.
    rewrite_old:     on partial refreshes, also send the window's previous
                     contents as the controller's "old" image (see module doc).
    """

    width = WIDTH
    height = HEIGHT

    def __init__(self, version=EPD_VERSION, driver=None, clear_on_start=True,
                 rewrite_old=True, sleep=time.sleep):
        if version not in VERSIONS:
            raise ValueError(f"EPD_VERSION must be one of {VERSIONS}, not {version!r}")
        self.version = version
        self._epd = driver
        self.clear_on_start = clear_on_start
        self.rewrite_old = rewrite_old
        self._sleep = sleep
        self.current = None  # the frame on the panel, if known
        self.timings = {}  # seconds taken by each step of the last update

    @property
    def epd(self):
        if self._epd is None:
            self._epd = load_driver(self.version)
        return self._epd

    def show(self, image, refresh, bbox=None):
        """Put `image` (800x480) on the panel, then sleep it.

        refresh: "full", "fast" or "partial". For "partial", `bbox` is the
        region to redraw (snapped outwards to multiples of 8 px here; default:
        whatever changed since the last frame). A partial with nothing known
        on the panel becomes a full refresh.
        """
        if refresh not in (FULL, FAST, PARTIAL):
            raise ValueError(f"unknown refresh {refresh!r}")
        image = to_1bit(image)
        if refresh == PARTIAL:
            if self.current is None:
                refresh = FULL
            else:
                bbox = bbox or changed_bbox(self.current, image)
                if bbox is None:
                    return  # nothing to redraw
                bbox = snap_bbox(bbox, self.width, self.height)

        epd = self.epd
        timings = {}
        start = t = time.monotonic()

        def step(name):
            nonlocal t
            now = time.monotonic()
            timings[name] = now - t
            t = now

        try:
            if refresh == PARTIAL:
                self._check(epd.init_part(), "init_part")
                step("init")
                self._display_partial(image, bbox)
                step("refresh")
            else:
                self._check(epd.init() if refresh == FULL else epd.init_fast(), "init")
                step("init")
                if refresh == FULL and self.current is None and self.clear_on_start:
                    epd.Clear()
                    step("clear")
                epd.display(full_buffer(image))
                step("refresh")
            epd.sleep()
            step("sleep")
        except BaseException:
            self.current = None  # unknown state: next update is a full refresh
            try:
                epd.sleep()
            except Exception:  # noqa: BLE001 - already failing; report the original
                logger.exception("could not put the panel to sleep")
            raise
        timings["total"] = time.monotonic() - start
        self.timings = timings
        self.current = image.copy()
        logger.debug("%s refresh%s: %s", refresh, f" {bbox}" if bbox else "",
                     ", ".join(f"{k} {v:.2f}s" for k, v in timings.items()))

    def _display_partial(self, image, bbox):
        """The driver's display_Partial() sequence with an exact-size window
        buffer (and the window's old contents)."""
        epd = self.epd
        x0, y0, x1, y1 = bbox
        new = pack_region(image, bbox)
        old = pack_region(self.current, bbox) if self.rewrite_old else None

        epd.send_command(0x50)  # VCOM and data interval: partial-mode polarity
        epd.send_data(0xA9)
        epd.send_data(0x07)
        epd.send_command(0x91)  # enter partial mode
        epd.send_command(0x90)  # partial window (inclusive ends)
        for value in (x0, x1 - 1, y0, y1 - 1):
            epd.send_data(value >> 8)
            epd.send_data(value & 0xFF)
        epd.send_data(0x01)  # gates scan inside and outside the window
        if old is not None:
            epd.send_command(0x10)  # old image
            epd.send_data2(old)
        epd.send_command(0x13)  # new image
        epd.send_data2(new)
        epd.send_command(0x12)  # refresh
        self._sleep(0.1)
        epd.ReadBusy()

    def clear(self):
        """Blank the panel to white (full refresh), then sleep it."""
        epd = self.epd
        self._check(epd.init(), "init")
        epd.Clear()
        epd.sleep()
        self.current = Image.new("1", (self.width, self.height), 1)

    def close(self):
        """Release SPI and the GPIO pins. The panel is already asleep."""
        if self._epd is None:
            return
        config = getattr(importlib.import_module(type(self._epd).__module__), "epdconfig", None)
        if config is not None:
            try:
                config.module_exit(cleanup=True)
            except Exception:  # noqa: BLE001 - best effort on shutdown
                logger.exception("could not release SPI/GPIO")
        self._epd = None
        self.current = None

    @staticmethod
    def _check(result, name):
        if result not in (None, 0):
            raise RuntimeError(f"e-paper {name}() failed ({result})")
