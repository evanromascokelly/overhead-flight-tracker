# Airline artwork

Nothing in this folder except this README is committed: airline logos are
trademarks, so downloads and hand-made copies stay on your machine
(`.gitignore` covers `assets/logos/*.png`, `fr24/` and `icons/`).

| Path | What | Made by |
| --- | --- | --- |
| `icons/<ICAO>.png` | square icons for the default "icon" style | `utilities/airline_icons.py` (Kiwi.com 128 px, else Google Flights 70 px) |
| `icons/sources.json` | which source each icon came from, and when it was last tried | the same |
| `fr24/<ICAO>.png` | wide wordmarks for the "wordmark" style | `utilities/overhead_fr24.py` |
| `<ICAO>-icon.png` | your own square icon; wins over `icons/` | you |
| `<ICAO>.png` | your own wordmark; wins over `fr24/` | you |

## The icon cache

Icons download in the flight-fetch thread the first time an airline is seen;
after that no network is needed. A failed download shows the black code tile
(e.g. `AS`) and is retried after `ICON_RETRY_HOURS` (6). An icon that came
from a lower-priority source is re-checked once a day in case the better
source has it now. To see or redo the cache:

```
python -m utilities.airline_icons                    # what's cached, from where
python -m utilities.airline_icons --refresh ASA KEN  # re-download now
python -m utilities.airline_icons --refresh XYZ=XY   # ICAO=IATA, for airlines not in eink/airlines.py
```

## Per-airline tweaks

`eink/icon_overrides.py` picks the source, black/white threshold, an
"outline" mode, an alias (Horizon uses Alaska's icon) or the plain code tile
for icons that don't survive 1-bit. Override or add entries from `config.py`:

```python
ICON_OVERRIDES = {
    "CAL": {"threshold": 140},  # lower = only the darkest parts stay black
    "AAL": {"tile": True},      # always the code tile
}
```

## Making your own icon

1. Start from a square image of the mark, at least 128 x 128 px (PNG,
   transparency is fine; it's put on white).
2. Make it black on white yourself if you can: the display has no grey, and
   the converter turns every pixel at 200/255 or lighter white and the rest
   black. Bold shapes that fill most of the square read best; detail below
   ~3 px at 54 px (the list rows) disappears.
3. Save it as `assets/logos/<ICAO>-icon.png`, e.g. `assets/logos/ASA-icon.png`
   (the airline's three-letter ICAO code, as in its callsigns).
4. Check it at list and hero sizes in the mockup (`python -m mockup.server`,
   "Square icons"); the renderer picks up the new file without a restart.
