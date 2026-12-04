# Sunrise & Sunset calculator (IMD Ephemeris)

**Visitors:** type Latitude + Longitude -> click *Show sunrise and sunset data* -> see the sunrise
and sunset tables for the year (days x months) -> download Excel / PDF / CSV.

**Admin (login):** choose the ephemeris year, upload a new year's PDF, set the time zone as a UTC offset.

## Files (all in ONE folder, no sub-folders)
| File | Purpose |
|---|---|
| `app.py` | the program (commented) |
| `requirements.txt` | libraries Streamlit installs |
| `sun_tables_2026.csv` | 2026 table extracted from the PDF |
| `settings.json` | default admin settings (year, UTC offset) |

## Put online (Streamlit Community Cloud)
1. GitHub repo -> Add file -> Upload files -> add the 4 files (same names replace the old ones) -> Commit.
2. share.streamlit.io -> Create app -> repo, branch `main`, main file `app.py` -> Deploy.
3. **Set the admin password** (never put it in GitHub): your app -> bottom-right *Manage app* ->
   ⋮ -> **Settings -> Secrets**, paste, then Save:

       ADMIN_USERNAME = "admin"
       ADMIN_PASSWORD = "choose-a-strong-password"

4. Open the app -> **Admin** tab -> log in.

## Run on your computer
    pip install -r requirements.txt
    streamlit run app.py
For the admin login locally create a file `.streamlit/secrets.toml` containing the two lines above
(do NOT upload that file to GitHub).

## New year (e.g. 2027)
Admin tab -> *Add a new year* -> upload `IAE_2027.pdf` -> *Save 2027 and make it the active year*.
Streamlit Cloud can reset server files when the app restarts, so also click *Keep a copy*, and upload the
downloaded `sun_tables_2027.csv` to GitHub next to `app.py`, and set `"year": 2027` in `settings.json`.

## Method
LMT from the ephemeris (Greenwich meridian, 0-60 N, 4-day rows) interpolated in latitude and date;
standard time = LMT + 4 x (15 x UTC offset - longitude) minutes. Times shown to the nearest minute;
accuracy about +-1 minute (tables are rounded to whole minutes). Latitude 0-60 N only.
