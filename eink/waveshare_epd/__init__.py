"""Waveshare's Python driver for the 7.5" e-Paper HAT (V2), vendored.

Source: https://github.com/waveshareteam/e-Paper,
RaspberryPi_JetsonNano/python/lib/waveshare_epd/ (master, December 2026).

- epd7in5_V2.py      panels sold from September 2023 on (unmodified)
- epd7in5_V2_old.py  panels sold before that (unmodified)
- epdconfig.py       trimmed to the Raspberry Pi implementation (see its header)

Licence: each file carries Waveshare's MIT-style permission notice (the
repository itself has no top-level LICENSE file). That notice is permissive
and compatible with this project's GPLv3; it must stay in the files.

Importing `epdconfig` (which both drivers do) claims the GPIO pins and needs
spidev and gpiozero, so nothing here is imported until the hardware backend
(eink.epaper.EPaper) is actually used.
"""
