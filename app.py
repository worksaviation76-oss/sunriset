"""
SUNRISE & SUNSET CALCULATOR  (Nepal Standard Time by default)
=============================================================
Uses the Indian Astronomical Ephemeris (IMD, Positional Astronomy Centre, Kolkata).

HOW IT WORKS
  1. The ephemeris gives the Local Mean Time (LMT) of sunrise and sunset on the Greenwich
     meridian for latitudes 0,10,20,30,35,40,45,50,52,54,56,58,60 N, every 4 days.
  2. For your latitude we interpolate between the two nearest latitude columns
         t = t1 + (t2 - t1) * (lat - lat1) / (lat2 - lat1)
     and between the two nearest dates (4-day rows).
  3. Convert LMT to standard time:   Standard time = LMT + 4 * (86.25 - longitude)  minutes
     (86.25 E is the Nepal standard meridian, UTC+05:45).

FILE LAYOUT OF THIS PROJECT (all files in ONE folder, no sub-folders)
  app.py               <- this file
  requirements.txt     <- list of Python libraries
  sun_tables_2026.csv  <- the 2026 table already extracted from the PDF

Run on your computer:   pip install -r requirements.txt   then   streamlit run app.py
"""

import csv
import io
import re
from datetime import date, time, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

# ======================================================================================
# SECTION 1 - CONSTANTS
# ======================================================================================
LAT_COLUMNS = [0, 10, 20, 30, 35, 40, 45, 50, 52, 54, 56, 58, 60]   # table columns (deg N)
NEPAL_MERIDIAN = 86.25
INDIA_MERIDIAN = 82.5
HERE = Path(__file__).parent


# ======================================================================================
# SECTION 2 - READING COORDINATES (decimal or degrees-minutes-seconds)
# ======================================================================================
_DMS = re.compile(
    r"""^\s*(?P<sign>[+-])?\s*(?P<d>\d+(?:\.\d+)?)\s*(?:[°d:\s]\s*)?
        (?:(?P<m>\d+(?:\.\d+)?)\s*['′m:\s]\s*)?
        (?:(?P<s>\d+(?:\.\d+)?)\s*(?:"|″|''|s)?\s*)?(?P<hem>[NSEWnsew])?\s*$""", re.X)


def parse_coord(text):
    """'27.7172' -> 27.7172 ;  "27°43'N" -> 27.7167 ;  '85 19 26 E' -> 85.3239 ;  '33.9S' -> -33.9
    NOTE: a plain 27.42 means 27.42 degrees (NOT 27 deg 42 min).  For deg-min write 27°42'."""
    s = str(text).strip()
    try:
        return float(s)
    except ValueError:
        pass
    m = _DMS.match(s)
    if not m:
        raise ValueError(f"Cannot read coordinate: {text!r}")
    value = float(m["d"]) + float(m["m"] or 0) / 60 + float(m["s"] or 0) / 3600
    if m["sign"] == "-" or (m["hem"] or "").upper() in ("S", "W"):
        value = -value
    return value


# ======================================================================================
# SECTION 3 - GETTING THE TABLES (from the bundled CSV, or from an uploaded PDF)
# ======================================================================================
# A "tables" object is a dict:
#   {"year": 2026, "sunrise": [(day_number, [13 values in minutes]), ...], "sunset": [...]}
# day_number counts from "Jan 0" = 0 (31 Dec of the previous year), Jan 1 = 1, ...

_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
           "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_ROW = re.compile(r"^\s*(?:([A-Za-z]{3,5})\.?\s*)?(\d{1,2})\s+((?:\d{1,2}\s+\d{2}\s*){13})\s*$")


def tables_from_csv(text, year):
    tables = {"year": year, "sunrise": [], "sunset": []}
    for r in csv.DictReader(io.StringIO(text)):
        tables[r["kind"]].append((int(r["doy"]), [float(r[f"lat{l}"]) for l in LAT_COLUMNS]))
    for k in ("sunrise", "sunset"):
        tables[k].sort()
    return tables


def tables_to_csv(tables):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["kind", "doy"] + [f"lat{l}" for l in LAT_COLUMNS])
    for kind in ("sunrise", "sunset"):
        for doy, vals in tables[kind]:
            w.writerow([kind, doy] + [int(v) for v in vals])
    return out.getvalue()


def tables_from_pdf(pdf_bytes):
    """Read the sunrise/sunset tables out of an Indian Astronomical Ephemeris PDF (any year)."""
    import pymupdf  # imported here so the app still starts if the library is missing

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    year = None
    found = {"sunrise": {}, "sunset": {}}
    for page in doc:
        raw = page.get_text()
        up = re.sub(r"\s+", " ", raw.upper())
        if "LOCAL MEAN TIME OF SUNRISE" in up:
            kind = "sunrise"
        elif "LOCAL MEAN TIME OF SUNSET" in up:
            kind = "sunset"
        else:
            continue
        y = re.search(r"SUN(?:RISE|SET), (20\d\d)", up)
        if y:
            year = year or int(y.group(1))
        month = None
        for line in page.get_text(sort=True).splitlines():
            u = line.upper()
            if "BEGINNING OF MORNING TWILIGHT" in u or "END OF EVENING TWILIGHT" in u:
                break                                     # second block on page = twilight
            m = _ROW.match(line)
            if not m:
                continue
            if m.group(1):
                month = _MONTHS.get(m.group(1).lower()[:3], month)
            if month is None or year is None:
                continue
            day = int(m.group(2))
            n = list(map(int, m.group(3).split()))
            vals = [n[i] * 60 + n[i + 1] for i in range(0, 26, 2)]
            doy = (date(year, month, 1) - date(year, 1, 1)).days + day   # Dec 34 = 3 Jan next year
            if doy in found[kind] and found[kind][doy] != vals:
                raise ValueError(f"Table rows disagree for day {doy} - PDF layout not recognised")
            found[kind][doy] = vals

    if year is None or not found["sunrise"] or not found["sunset"]:
        raise ValueError("Could not find the sunrise/sunset tables in this PDF. "
                         "Is it the 'Indian Astronomical Ephemeris'?")
    tables = {"year": year}
    for kind in ("sunrise", "sunset"):
        tables[kind] = sorted(found[kind].items())
        days = [d for d, _ in tables[kind]]
        if len(days) < 90 or any(b - a != 4 for a, b in zip(days, days[1:])):
            raise ValueError(f"Unexpected {kind} table shape ({len(days)} rows) - PDF layout not recognised")
    return tables


@st.cache_data(show_spinner="Reading the ephemeris PDF ...")
def cached_tables_from_pdf(pdf_bytes):
    return tables_from_pdf(pdf_bytes)


def bundled_tables():
    """Load sun_tables_YYYY.csv files that sit next to app.py."""
    found = {}
    for f in sorted(HERE.glob("sun_tables_*.csv")):
        year = int(re.search(r"(\d{4})", f.name).group(1))
        found[year] = tables_from_csv(f.read_text(), year)
    return found


# ======================================================================================
# SECTION 4 - THE CALCULATION
# ======================================================================================
def _interpolate(xs, ys, x):
    """Straight-line interpolation of y at x between the two neighbouring points of xs."""
    if not xs[0] <= x <= xs[-1]:
        raise ValueError("value outside table range")
    i = max(k for k in range(len(xs) - 1) if xs[k] <= x)
    return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / (xs[i + 1] - xs[i])


def lmt_minutes(tables, kind, day_number, lat):
    """Local mean time (minutes after midnight) of sunrise/sunset at latitude `lat`."""
    if not 0 <= lat <= 60:
        raise ValueError("Latitude must be between 0 and 60 degrees North (range of the tables).")
    days = [d for d, _ in tables[kind]]
    at_lat = [_interpolate(LAT_COLUMNS, vals, lat) for _, vals in tables[kind]]   # step 1: latitude
    return _interpolate(days, at_lat, day_number)                                  # step 2: date


def sun_times(tables, day, lat, lon, std_meridian):
    """Return dict with sunrise, sunset, day length in standard time (minutes after midnight)."""
    day_number = (day - date(tables["year"], 1, 1)).days + 1
    rise = lmt_minutes(tables, "sunrise", day_number, lat)
    sett = lmt_minutes(tables, "sunset", day_number, lat)
    correction = 4.0 * (std_meridian - lon)           # minutes; + if west of the meridian
    return {"rise_lmt": rise, "set_lmt": sett, "correction": correction,
            "rise": rise + correction, "set": sett + correction, "length": sett - rise}


def to_time(minutes):
    """minutes after midnight -> datetime.time (rounded to the nearest second)."""
    total = int(round(minutes * 60)) % 86400
    return time(total // 3600, (total % 3600) // 60, total % 60)


def year_table(tables, lat, lon, std_meridian):
    """One row per day of the year for one place."""
    year = tables["year"]
    rows, d = [], date(year, 1, 1)
    while d.year == year:
        r = sun_times(tables, d, lat, lon, std_meridian)
        rows.append({"Date": d, "Day": d.strftime("%a"), "Sunrise": to_time(r["rise"]),
                     "Sunset": to_time(r["set"]), "Day length": to_time(r["length"])})
        d += timedelta(days=1)
    return pd.DataFrame(rows)


# ======================================================================================
# SECTION 5 - EXCEL FILE
# ======================================================================================
def make_excel(places, tables, std_meridian):
    """places = [(name, lat, lon), ...] -> bytes of an .xlsx file (one sheet per place)."""
    buf = io.BytesIO()
    used = set()
    with pd.ExcelWriter(buf, engine="openpyxl", datetime_format="yyyy-mm-dd",
                        date_format="yyyy-mm-dd") as xl:
        info = pd.DataFrame(
            [{"Place": n, "Latitude": la, "Longitude": lo} for n, la, lo in places])
        info.to_excel(xl, sheet_name="Places", index=False)
        for name, lat, lon in places:
            sheet = re.sub(r"[\[\]:*?/\\]", "", name)[:28] or "Place"
            base, k = sheet, 2
            while sheet.lower() in used or sheet == "Places":
                sheet = f"{base[:25]}_{k}"; k += 1
            used.add(sheet.lower())
            df = year_table(tables, lat, lon, std_meridian)
            for col in ("Sunrise", "Sunset", "Day length"):      # real Excel times (fraction of a day)
                df[col] = [(t.hour * 3600 + t.minute * 60 + t.second) / 86400 for t in df[col]]
            df.to_excel(xl, sheet_name=sheet, index=False, startrow=3)
            ws = xl.sheets[sheet]
            ws["A1"] = f"{name}  -  Latitude {lat:.4f}, Longitude {lon:.4f}  -  year {tables['year']}"
            ws["A2"] = f"Standard meridian {std_meridian} E (times are local standard time). Accuracy about +-1 minute."
            for col, width in zip("ABCDE", (13, 7, 11, 11, 12)):
                ws.column_dimensions[col].width = width
            for row in ws.iter_rows(min_row=5, min_col=3, max_col=5):
                for c in row:
                    c.number_format = "hh:mm:ss"
            ws.freeze_panes = "A5"
    return buf.getvalue()


# ======================================================================================
# SECTION 6 - THE WEB PAGE
# ======================================================================================
DEFAULT_PLACES = """Kathmandu, 27.7172, 85.3240
Pokhara, 28.2096, 83.9856
Biratnagar, 26.4525, 87.2718"""


def read_places(text):
    """Lines like  'Kathmandu, 27.7172, 85.3240'  ->  [(name, lat, lon), ...]"""
    places = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 3:
            raise ValueError(f"Line {n}: write  name, latitude, longitude")
        places.append((parts[0], parse_coord(parts[1]), parse_coord(parts[2])))
    if not places:
        raise ValueError("Please enter at least one place.")
    return places


def main():
    st.set_page_config(page_title="Sunrise & Sunset - IMD Ephemeris", page_icon="🌅", layout="wide")
    st.title("🌅 Sunrise & Sunset calculator")
    st.caption("Interpolated from the Indian Astronomical Ephemeris (IMD). Accuracy about ±1 minute.")

    # ---- Step 1: which year's ephemeris? ------------------------------------------------
    st.subheader("1. Ephemeris year")
    available = bundled_tables()
    pdf = st.file_uploader("For another year (e.g. 2027) upload that year's Indian Astronomical "
                           "Ephemeris PDF here. Leave empty to use the built-in 2026 table.", type="pdf")
    tables = None
    if pdf is not None:
        try:
            tables = cached_tables_from_pdf(pdf.getvalue())
            st.success(f"Read the {tables['year']} tables from the PDF "
                       f"({len(tables['sunrise'])} dates).")
            st.download_button(f"Save the extracted {tables['year']} table (CSV)",
                               tables_to_csv(tables),
                               f"sun_tables_{tables['year']}.csv", "text/csv",
                               help="Optional - only for your records.")
        except Exception as e:
            st.error(f"{e}")
    elif available:
        year = st.selectbox("Year", sorted(available), index=len(available) - 1)
        tables = available[year]
    else:
        st.warning("The file sun_tables_2026.csv is missing next to app.py. "
                   "Upload the ephemeris PDF above instead.")
    if tables is None:
        st.stop()

    # ---- Step 2: time zone ----------------------------------------------------------------
    st.subheader("2. Time zone")
    zone = st.radio("Standard time", ["Nepal (UTC+05:45, 86.25°E)", "India (UTC+05:30, 82.5°E)", "Other"],
                    horizontal=True)
    std = {"Nepal": NEPAL_MERIDIAN, "India": INDIA_MERIDIAN}.get(zone.split()[0])
    if std is None:
        std = st.number_input("Standard meridian in degrees East (UTC offset in hours × 15)",
                              value=86.25, step=0.25)

    # ---- Step 3: places ---------------------------------------------------------------------
    st.subheader("3. Places")
    st.write("One place per line:  **name, latitude, longitude**  (decimal like `27.7172` or "
             "degrees-minutes like `27°43'N`).  ⚠ `27.42` means 27.42°, not 27°42′.")
    text = st.text_area("Places", DEFAULT_PLACES, height=150, label_visibility="collapsed")
    csv_up = st.file_uploader("...or upload a CSV file with columns name, lat, lon", type="csv")
    try:
        if csv_up is not None:
            df_in = pd.read_csv(csv_up, dtype=str)
            df_in.columns = [c.strip().lower() for c in df_in.columns]
            text = "\n".join(f"{r['name']}, {r['lat']}, {r['lon']}" for _, r in df_in.iterrows())
        places = read_places(text)
    except Exception as e:
        st.error(str(e))
        st.stop()

    # ---- Results ----------------------------------------------------------------------------
    st.subheader("4. Results")
    year = tables["year"]
    day = st.date_input("Show a single date", date(year, 6, 21) if date.today().year != year else date.today(),
                        min_value=date(year, 1, 1), max_value=date(year, 12, 31))
    try:
        rows = []
        for name, lat, lon in places:
            r = sun_times(tables, day, lat, lon, std)
            rows.append({"Place": name, "Latitude": round(lat, 4), "Longitude": round(lon, 4),
                         "Sunrise": to_time(r["rise"]).strftime("%H:%M:%S"),
                         "Sunset": to_time(r["set"]).strftime("%H:%M:%S"),
                         "Day length": to_time(r["length"]).strftime("%H:%M:%S")})
        st.dataframe(pd.DataFrame(rows), hide_index=True)

        if len(places) == 1:
            name, lat, lon = places[0]
            r = sun_times(tables, day, lat, lon, std)
            with st.expander("Show the working (same steps as the manual method)"):
                st.write(f"LMT sunrise = {int(r['rise_lmt'] // 60)} h {r['rise_lmt'] % 60:.2f} min; "
                         f"LMT sunset = {int(r['set_lmt'] // 60)} h {r['set_lmt'] % 60:.2f} min")
                st.write(f"Longitude correction = 4 × ({std} − {lon:.4f}) = {r['correction']:+.2f} min")

        excel = make_excel(places, tables, std)
        st.download_button(f"⬇ Download the WHOLE YEAR {year} as Excel (.xlsx)", excel,
                           f"sunrise_sunset_{year}.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           type="primary")
        st.caption("The Excel file has one sheet per place with every day of the year.")
        name, lat, lon = places[0]
        chart = year_table(tables, lat, lon, std)
        chart["Sunrise (hours)"] = [t.hour + t.minute / 60 for t in chart["Sunrise"]]
        chart["Sunset (hours)"] = [t.hour + t.minute / 60 for t in chart["Sunset"]]
        st.write(f"Sunrise and sunset through {year} - {name}")
        st.line_chart(chart.set_index("Date")[["Sunrise (hours)", "Sunset (hours)"]])
    except ValueError as e:
        st.error(str(e))


if __name__ == "__main__":
    main()
