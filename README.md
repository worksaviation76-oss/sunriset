# sunriset – sunrise & sunset from the Indian Astronomical Ephemeris

Computes sunrise/sunset (upper limb) for any place between 0° and 60° N by **interpolating the
IMD Indian Astronomical Ephemeris tables**, exactly as the ephemeris's own "Method of Calculation"
describes, and converts to the local standard time (default: **Nepal, UTC+05:45 = 86.25° E**).

## How it works

1. `scripts/extract_tables.py` reads Part III of the ephemeris PDF (pp. 280-287: LMT of sunrise and
   sunset on the Greenwich meridian, 13 latitudes 0-60° N, every 4 days) into a CSV.
2. For a place (φ, λ) and date, interpolate in **latitude** between the bracketing columns and in
   **date** between the bracketing 4-day rows:
   `t = t1 + (t2 − t1)·(φ − φ1)/(φ2 − φ1)` (your "1° = Δt/10 min" step).
3. Longitude correction to standard time: `ST = LMT + 4·(L_std − λ)` minutes
   (+ if west of the standard meridian, − if east).  Nepal `L_std = 86.25`, India `82.5`.

Worked check (your notes): φ = 27.42°, t₁ = 6h35, t₂ = 6h56 → 6h 50.582m LMT, + 4.12m → 6h 54.7m.

## Install & use

```bash
pip install -r requirements.txt          # only needed for the web app / tests
python -m sunriset --lat 27.7172 --lon 85.3240 --date 2026-03-15
python -m sunriset --lat "27°43'N" --lon "85°19'E" --year 2026 --out kathmandu_2026.csv
python -m sunriset --locations places_example.csv --start 2026-01-01 --end 2026-12-31 --out all.csv
python -m sunriset --lat 28.6 --lon 77.2 --std-meridian 82.5 --date 2026-06-21   # Delhi, IST
streamlit run app.py                     # web UI (single place, CSV batch, charts, downloads)
```

```python
from sunriset import sun_times
r = sun_times("2026-12-04", 27.7172, 85.3240)      # Nepal time by default
r.sunrise, r.sunset, r.day_length                   # '06:39:38', '17:08:09', '10:28:31'
```

Coordinates: decimal (`27.7172`) or DMS (`27°43'N`, `85 19 26 E`). A bare `27.4200` is **27.42°**,
not 27°42′ – write `27°42'` if you mean degrees-minutes.

## Accuracy (tested)

| Check | Result |
|---|---|
| vs. IMD's own station tables (Delhi, Mumbai, Kolkata, Chennai, Varanasi; 1,820 values, 0.1 min) | RMS 0.44 min, max 1.2 min (cubic: 0.38 / 1.1) |
| vs. NOAA/Meeus solar-position calculation, Kathmandu, whole year | mean 0.00, SD 0.29, max 0.71 min |

The ephemeris tables are rounded to whole minutes, so ≈ ±1 minute is the floor for this method.
`--method cubic` (4-point Lagrange) is marginally better; `linear` is the IMD-published method.

Run the tests: `IAE_PDF=IAE_2026.pdf python -m pytest tests`
(the station-table check is skipped if the PDF isn't available).

## Limits

* Latitude 0-60° N only (southern latitudes need the correction tables on pp. 290-291 – not implemented).
* Sea-level horizon; local terrain/altitude (e.g. Kathmandu valley hills) is not modelled.
* One table file per year: for 2027 run `extract_tables.py IAE_2027.pdf --year 2027 --out sunriset/data/sun_tables_2027.csv`.
* The ephemeris is published by IMD (Positional Astronomy Centre, Kolkata). Check their terms before
  redistributing the extracted table publicly; the extraction script lets users regenerate it from
  their own copy of the PDF.

## Deploy the web app

Push to GitHub → https://share.streamlit.io → "New app" → pick the repo, main file `app.py`.
