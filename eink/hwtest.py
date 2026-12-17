"""Exercise the real e-paper panel and log how long each step takes.

Run on the Pi from the repo root:

    python -m eink.hwtest [--version V2|V2_old] [--partials 5] [--no-fast]

Cycles: full refresh (with the startup clear), fast refresh, a series of
partial refreshes of a ticking clock box, a full refresh, then clears the
panel. The panel sleeps after every step. Watch for flicker on the partials
and ghosting after the final full refresh; the timings are logged per step
(init / clear / refresh / sleep / total).
"""

import argparse
import logging
import time

from PIL import Image, ImageDraw

from eink import HEIGHT, WIDTH, fonts
from eink.epaper import EPD_VERSION, VERSIONS, EPaper
from eink.refresh import FAST, FULL, PARTIAL, changed_bbox, snap_bbox

log = logging.getLogger("hwtest")


def test_card(label, counter=0):
    """A frame with a big label, a border, a checkerboard strip (ghosting
    shows up well on it) and a counter box that the partials change."""
    image = Image.new("1", (WIDTH, HEIGHT), 1)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, WIDTH - 1, HEIGHT - 1), outline=0, width=4)
    for i in range(0, WIDTH, 40):
        for j in range(0, 80, 40):
            if (i // 40 + j // 40) % 2:
                draw.rectangle((i, 380 + j, i + 39, 419 + j), fill=0)
    draw.text((40, 40), label, fill=0, font=fonts.font(64, "bold"))
    draw.text((40, 140), time.strftime("%H:%M:%S"), fill=0, font=fonts.font(40))
    # Deliberately not 8-px aligned, to exercise the snapping.
    draw.rectangle((501, 201, 763, 330), outline=0, width=3)
    draw.text((525, 215), f"{counter:03d}", fill=0, font=fonts.font(90, "bold"))
    return image


def run(panel, partials, fast=True):
    def show(image, refresh, bbox=None):
        log.info("%-7s %s", refresh, f"bbox {bbox}" if bbox else "")
        panel.show(image, refresh, bbox)
        log.info("        %s", "  ".join(f"{k} {v:.2f}s" for k, v in panel.timings.items()))

    frame = test_card("Full refresh")
    show(frame, FULL)
    if fast:
        frame = test_card("Fast refresh")
        show(frame, FAST)
    for n in range(1, partials + 1):
        new = test_card("Fast refresh" if fast else "Full refresh", n)
        show(new, PARTIAL, snap_bbox(changed_bbox(frame, new)))
        frame = new
    show(test_card("Full again: ghosting?"), FULL)
    log.info("clear")
    t = time.monotonic()
    panel.clear()
    log.info("        total %.2fs", time.monotonic() - t)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", choices=VERSIONS, default=EPD_VERSION,
                        help=f"panel driver (default from config.py: {EPD_VERSION})")
    parser.add_argument("--partials", type=int, default=5, help="partial refreshes to run")
    parser.add_argument("--no-fast", action="store_true", help="skip the fast refresh")
    parser.add_argument("--no-rewrite-old", action="store_true",
                        help="partials: don't resend the window's old contents")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    panel = EPaper(version=args.version, rewrite_old=not args.no_rewrite_old)
    try:
        run(panel, args.partials, fast=not args.no_fast)
    finally:
        panel.close()


if __name__ == "__main__":
    main()
