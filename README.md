# Sunrise & Sunset calculator (IMD Ephemeris, Nepal time)

Type places (name, latitude, longitude) -> get sunrise/sunset for any date and download the
**whole year as an Excel file**. For a new year (e.g. 2027) upload that year's
*Indian Astronomical Ephemeris* PDF inside the app.

## Files (keep them ALL in the same folder - no sub-folders)
| File | What it is |
|---|---|
| `app.py` | the whole program (commented, readable) |
| `requirements.txt` | libraries Streamlit must install |
| `sun_tables_2026.csv` | the 2026 table, already extracted from the PDF |

## Run on your own computer
    pip install -r requirements.txt
    streamlit run app.py

## Put online free (Streamlit Community Cloud)
1. Upload the 3 files (+ this README) to a GitHub repository (Add file -> Upload files).
2. https://share.streamlit.io -> Create app -> choose the repo, branch `main`, main file `app.py` -> Deploy.

## Using it
* Places box, one per line: `Kathmandu, 27.7172, 85.3240`  (decimal, or `27°43'N`).
  A plain `27.42` means 27.42 degrees, NOT 27 deg 42 min.
* Time zone: Nepal (86.25 E) by default; India or any other meridian selectable.
* New year: upload `IAE_2027.pdf` in step 1. The app reads the tables itself.
  To skip uploading every time, download the CSV it offers, name it `sun_tables_2027.csv`
  and add it next to `app.py` in GitHub.

## Method and accuracy
LMT of sunrise/sunset from the ephemeris (Greenwich meridian, 0-60 N, 4-day rows) is interpolated
in latitude and date; standard time = LMT + 4 x (86.25 - longitude) minutes.
Tested against IMD's own station tables (RMS 0.44 min) and a NOAA solar-position calculation
(Kathmandu, max 0.7 min). Tables are rounded to whole minutes, so expect about +-1 minute.
Limits: latitude 0-60 N only; no terrain/altitude correction.
