# Screensaver pictures

Put aviation pictures here to show them on the idle screen. Nothing in this
folder except this README is committed (`.gitignore` covers the rest): the
pictures are yours to choose, and third-party images stay out of the repo.

Turn it on in `config.py`:

```python
SCREENSAVER_ENABLED = True
SCREENSAVER_WEATHER_INTERVAL = 300  # seconds of clock + weather between pictures (0 = pictures only)
SCREENSAVER_INTERVAL = 300     # seconds each picture shows
SCREENSAVER_FIT = "cover"      # "cover" fills the screen (crops the centre); "contain" shows it all
SCREENSAVER_BAR = "bottom"     # the clock bar: "bottom" or "top"
SCREENSAVER_DIR = "assets/screensaver"  # this folder; relative to the repo root
```

While no flights are overhead, the screen alternates: the usual clock and
weather for `SCREENSAVER_WEATHER_INTERVAL` seconds, then a picture for
`SCREENSAVER_INTERVAL` seconds, then the weather again, then the next
picture. Pictures come in a shuffled order without repeats until all have
been shown. A flight appearing switches to the flights screen at once;
afterwards the weather screen comes first again (with a birthday banner, if
it's someone's birthday: no picture shows while the banner is up).

Each picture fills the screen above a slim black bar with its caption, the
temperature and the clock. A new picture is a full refresh; the clock
ticking over is a partial refresh of just the bar.

## Files

| Path | What |
| --- | --- |
| `<name>.jpg`, `.png`, `.gif`, `.webp`, `.bmp`, `.tif` | a picture, any size up to 50 megapixels |
| `<name>.txt` | optional caption for `<name>.*`, e.g. title and credit; lines are joined with ` · ` |
| `.cache/` | the converted 1-bit pictures (made automatically; safe to delete) |

Without a `.txt`, the caption is the file name tidied up:
`boeing_747-400_on_final.jpg` shows as "Boeing 747-400 on final".

Pictures are converted once (in the background at startup, or when first
shown) to greyscale, scaled to 800×428 (cropped for `cover`, letterboxed on
white for `contain`), contrast-stretched, lightly sharpened and dithered to
black and white (Floyd–Steinberg). A file
that can't be read, or is over 50 megapixels, is skipped with a warning in
the log. Dithering suits line art, silhouettes and high-contrast photos best;
busy, low-contrast photos turn to mush. Try them in the mockup first (Fill /
Whole picture, Next picture).

## Where to find pictures

Prefer public-domain or openly licensed images, and put the credit in the
`.txt` file:

- **NASA** (images.nasa.gov): most NASA imagery is not copyrighted; don't
  use the NASA logo, and check the credit for images from partners.
- **Library of Congress** (loc.gov/pictures), e.g. the Wright brothers
  negatives and early aviation collections; many items are marked "No known
  restrictions on publication".
- **Wikimedia Commons**: filter for public domain or CC0. CC BY / BY-SA
  images need the author and licence in the caption.
- **San Diego Air & Space Museum archive** (Flickr Commons): "no known
  copyright restrictions".
- Your own photos.

## Later options

The panel's 4-grey mode (`init_4Gray` / `display_4Gray`, ~2 s) would show
photos much better than 1-bit dithering, but it needs its own refresh mode in
`eink/refresh.py` and `eink/epaper.py`; not done yet.
