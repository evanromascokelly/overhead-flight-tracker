"""Screensaver: aviation pictures on the idle screen (off by default).

With SCREENSAVER_ENABLED, the idle screen alternates between the usual
clock + weather screen and a full-screen picture:

    weather (SCREENSAVER_WEATHER_INTERVAL s) -> picture (SCREENSAVER_INTERVAL s)
    -> weather -> next picture -> ...

- Flights appearing interrupt at once (the flights screen as usual); going
  idle again starts with the weather screen, so a birthday banner shows
  first. While the banner is up there's no picture: the banner wins.
- Pictures are shown in a shuffled order without repeats until all have
  been shown, then reshuffled. Pictures added to the folder are picked up on
  the next reshuffle.
- SCREENSAVER_WEATHER_INTERVAL = 0 shows pictures back to back.

Pictures come from SCREENSAVER_DIR (assets/screensaver/ by default; see
the README there for public-domain sources). Each one is converted once and
cached as a 1-bit PNG in <dir>/.cache/, keyed by the file's name, mtime and
size and the processing settings: greyscale, resize to cover the picture
area (cropping the centre) or, with SCREENSAVER_FIT = "contain", to fit
inside it on white; autocontrast and a light sharpen; then Floyd-Steinberg
dithering to black and white. A sidecar <name>.txt next to an image holds
its caption (e.g. title and attribution); otherwise the file name, tidied
up, is the caption. Unreadable or oversized files are logged and skipped.

Only 1-bit dithering for now. The panel's 4-grey mode (init_4Gray /
display_4Gray, ~2 s) would suit photos better but needs a new refresh mode
in eink/refresh.py and eink/epaper.py; a possible later option.
"""

import hashlib
import logging
import os
import random
import re
import threading
import time
from dataclasses import dataclass

from PIL import Image, ImageFilter, ImageOps

logger = logging.getLogger("flight-tracker")

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff")
CACHE_DIR = ".cache"
MAX_PIXELS = 50_000_000  # larger images are skipped (memory on a Pi Zero 2 W)
PIPELINE = 1  # bump when prepare() changes, to redo cached pictures
FITS = ("cover", "contain")


def resolve_dir(path):
    """A relative SCREENSAVER_DIR is relative to the repo root."""
    return path if os.path.isabs(path) else os.path.join(REPO_ROOT, path)


# --- pictures -------------------------------------------------------------------


@dataclass(frozen=True)
class Picture:
    name: str  # file name in the folder
    image: Image.Image  # mode "1", the screensaver picture size
    caption: str


def prettify(stem):
    """'boeing_747-landing' -> 'Boeing 747 landing'; '747-400' stays."""
    text = stem.replace("_", " ")
    text = re.sub(r"(?<!\d)-|-(?!\d)", " ", text)
    text = " ".join(text.split())
    return text[:1].upper() + text[1:]


def caption_for(path):
    """The sidecar <name>.txt's non-empty lines joined with ' · ', else the
    prettified file name."""
    sidecar = os.path.splitext(path)[0] + ".txt"
    try:
        with open(sidecar, encoding="utf-8") as f:
            lines = [line.strip() for line in f if line.strip()]
        if lines:
            return "  ·  ".join(lines)
    except OSError:
        pass
    except UnicodeDecodeError:
        logger.warning("screensaver: %s is not UTF-8; using the file name",
                       os.path.basename(sidecar))
    return prettify(os.path.splitext(os.path.basename(path))[0])


def _flatten(image):
    """Greyscale, with any transparency on white."""
    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        image = Image.alpha_composite(white, rgba)
    return image.convert("L")


def prepare(image, size, fit="cover"):
    """Any PIL image -> a dithered 1-bit picture of exactly `size`.

    cover:   scale to fill `size`, cropping the overflow around the centre
    contain: scale to fit inside `size`, centred on white
    """
    gray = _flatten(ImageOps.exif_transpose(image))
    if fit == "contain":
        fitted = ImageOps.contain(gray, size, method=Image.Resampling.LANCZOS)
        gray = Image.new("L", size, 255)
        gray.paste(fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2))
    else:
        gray = ImageOps.fit(gray, size, method=Image.Resampling.LANCZOS)
    # Levels: stretch to full black..white (ignoring the extreme 1%), then a
    # light sharpen so edges survive the dithering.
    gray = ImageOps.autocontrast(gray, cutoff=1)
    gray = gray.filter(ImageFilter.UnsharpMask(radius=1.5, percent=60, threshold=2))
    return gray.convert("1")  # Floyd-Steinberg dithering by default


def _target_draft(image, size):
    """Smallest size a JPEG may be decoded at (draft mode decodes at 1/2, 1/4
    or 1/8 scale, much faster) while still covering `size` after rotation."""
    w, h = image.size
    if image.getexif().get(0x0112) in (5, 6, 7, 8):  # rotated 90 degrees
        w, h = h, w
    scale = max(size[0] / w, size[1] / h)
    draft = (int(w * scale) + 1, int(h * scale) + 1)
    if image.getexif().get(0x0112) in (5, 6, 7, 8):
        draft = draft[::-1]
    return draft


# --- the picture folder --------------------------------------------------------------


class Library:
    """The pictures in `directory`, processed on demand and cached.

    size: (width, height) of the picture area; fit: "cover" or "contain".
    Safe to use from two threads (the app warms the cache in the background).
    """

    def __init__(self, directory, size, fit="cover", cache_dir=None, max_pixels=MAX_PIXELS):
        self.directory = directory
        self.size = tuple(size)
        self.fit = fit if fit in FITS else "cover"
        if fit not in FITS:
            logger.warning("SCREENSAVER_FIT=%r is not one of %s; using 'cover'", fit, list(FITS))
        self.cache_dir = cache_dir or os.path.join(directory, CACHE_DIR)
        self.max_pixels = max_pixels
        self._lock = threading.Lock()
        self._bad = {}  # name -> (mtime_ns, size) of a file that failed

    def names(self):
        """Image file names in the folder, sorted ([] if it's missing)."""
        try:
            entries = os.listdir(self.directory)
        except OSError:
            return []
        return sorted(
            n for n in entries
            if not n.startswith(".") and n.lower().endswith(IMAGE_EXTENSIONS)
            and os.path.isfile(os.path.join(self.directory, n))
        )

    def _key(self, name, stat):
        raw = f"{name}|{stat.st_mtime_ns}|{stat.st_size}|{self.size}|{self.fit}|{PIPELINE}"
        return hashlib.sha1(raw.encode()).hexdigest()[:20]

    def cache_path(self, name):
        stat = os.stat(os.path.join(self.directory, name))
        return os.path.join(self.cache_dir, self._key(name, stat) + ".png")

    def load(self, name):
        """The Picture for `name`, or None if the file can't be used."""
        path = os.path.join(self.directory, name)
        try:
            stat = os.stat(path)
        except OSError:
            return None
        fingerprint = (stat.st_mtime_ns, stat.st_size)
        with self._lock:
            if self._bad.get(name) == fingerprint:
                return None
        cached = os.path.join(self.cache_dir, self._key(name, stat) + ".png")
        image = self._read_cache(cached)
        if image is None:
            try:
                image = self._process(path)
            except Exception as e:  # noqa: BLE001 - a bad file never stops the screensaver
                logger.warning("screensaver: skipping %s: %s: %s", name, type(e).__name__, e)
                with self._lock:
                    self._bad[name] = fingerprint
                return None
            self._write_cache(cached, image)
        return Picture(name, image, caption_for(path))

    def _read_cache(self, path):
        try:
            with Image.open(path) as im:
                im.load()
                if im.mode == "1" and im.size == self.size:
                    return im.copy()
        except (OSError, ValueError):
            pass
        return None

    def _write_cache(self, path, image):
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            image.save(tmp, format="PNG")
            os.replace(tmp, path)  # atomic: a reader never sees half a file
        except OSError as e:
            logger.warning("screensaver: could not cache %s: %s", os.path.basename(path), e)
            try:
                os.remove(tmp)
            except OSError:
                pass

    def _process(self, path):
        start = time.monotonic()
        with Image.open(path) as im:
            w, h = im.size
            if w * h > self.max_pixels:
                raise ValueError(f"{w}x{h} is over the {self.max_pixels:,}-pixel limit")
            im.draft("L", _target_draft(im, self.size))  # JPEG only; others ignore it
            picture = prepare(im, self.size, self.fit)
        logger.info("screensaver: prepared %s in %.1f s", os.path.basename(path),
                    time.monotonic() - start)
        return picture

    def warm(self):
        """Process every picture not yet cached, then drop stale cache files.
        Meant for a background thread at startup."""
        for name in self.names():
            self.load(name)
        self.prune()

    def prune(self):
        """Delete cached pictures that no longer match a file (or settings)."""
        keep = set()
        for name in self.names():
            try:
                keep.add(os.path.basename(self.cache_path(name)))
            except OSError:
                pass
        try:
            cached = os.listdir(self.cache_dir)
        except OSError:
            return
        for entry in cached:
            if entry.endswith(".png") and entry not in keep:
                try:
                    os.remove(os.path.join(self.cache_dir, entry))
                except OSError:
                    pass


# --- rotation -------------------------------------------------------------------


WEATHER, PICTURE = "weather", "picture"


class Screensaver:
    """Decides, every frame, whether the idle screen shows a picture.

    weather_interval: how long the weather screen shows between pictures
    interval:     how long each picture shows
    clock:        monotonic seconds (injectable for tests)
    """

    def __init__(self, library, weather_interval=300, interval=300, clock=time.monotonic, rng=None):
        self.library = library
        self.weather_interval = weather_interval
        self.interval = interval
        self.clock = clock
        self.rng = rng or random.Random()
        self.shown = 0  # pictures shown so far (for the stats)
        self._bag = []  # names still to show in this round
        self._last = None  # name of the last picture shown
        self.reset()

    def reset(self):
        """Back to the start: the next idle screen is the weather."""
        self.phase = None  # None (not idle), WEATHER or PICTURE
        self.started = None
        self.current = None

    def picture(self, idle, banner=False):
        """The Picture to show now, or None for the normal screen.
        idle: no flights on screen. banner: a birthday banner is up."""
        if not idle:
            self.reset()
            return None
        now = self.clock()
        if self.phase is None:
            self._enter(WEATHER, now)
        if banner:
            if self.phase == PICTURE:
                self._enter(WEATHER, now)
            return None
        if self.phase == WEATHER and now - self.started >= self.weather_interval:
            self._show_next(now)
        elif self.phase == PICTURE and now - self.started >= self.interval:
            if self.weather_interval <= 0:
                self._show_next(now)
            else:
                self._enter(WEATHER, now)
        return self.current if self.phase == PICTURE else None

    def skip(self):
        """Show the next picture now (the mockup's "Next picture" button)."""
        if self.phase is not None:
            self._show_next(self.clock())

    def _enter(self, phase, now):
        self.phase, self.started = phase, now
        if phase == WEATHER:
            self.current = None

    def _show_next(self, now):
        picture = self._next()
        if picture is None:
            self._enter(WEATHER, now)  # nothing usable: try again after weather_interval
            return
        self.current = picture
        self.shown += 1
        self._enter(PICTURE, now)
        logger.info("screensaver: showing %s", picture.name)

    def _next(self):
        names = self.library.names()
        if not names:
            return None
        present = set(names)
        self._bag = [n for n in self._bag if n in present]
        for _ in range(len(names) + 1):
            if not self._bag:
                self._bag = list(names)
                self.rng.shuffle(self._bag)
                if len(self._bag) > 1 and self._bag[0] == self._last:
                    self._bag.append(self._bag.pop(0))  # no repeat across rounds
            name = self._bag.pop(0)
            picture = self.library.load(name)
            if picture is not None:
                self._last = name
                return picture
        return None


def from_settings(settings, size, clock=time.monotonic):
    """A Screensaver built from eink.settings (or None when disabled)."""
    if not settings.SCREENSAVER_ENABLED:
        return None
    library = Library(resolve_dir(settings.SCREENSAVER_DIR), size, settings.SCREENSAVER_FIT)
    return Screensaver(library, weather_interval=settings.SCREENSAVER_WEATHER_INTERVAL,
                       interval=settings.SCREENSAVER_INTERVAL, clock=clock)
