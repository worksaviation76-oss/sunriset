"""
SUNRISE & SUNSET CALCULATOR  -  from the Indian Astronomical Ephemeris (IMD)
============================================================================
PUBLIC PAGE : visitors type Latitude + Longitude, click a button, and see the sunrise and
              sunset tables for the whole year (days down, months across). They can download
              the tables as Excel, PDF or CSV.
ADMIN TAB   : after logging in (username + password) the admin chooses
                * which year's ephemeris is used (or uploads a new year's PDF), and
                * the time zone as a UTC offset (e.g. +05:45 for Nepal).

HOW THE CALCULATION WORKS
  1. The ephemeris lists the Local Mean Time (LMT) of sunrise/sunset on the Greenwich meridian
     for latitudes 0,10,20,30,35,40,45,50,52,54,56,58,60 N, every 4 days.
  2. We interpolate between the two nearest latitude columns and the two nearest dates:
         t = t1 + (t2 - t1) * (lat - lat1) / (lat2 - lat1)
  3. LMT -> standard time:   standard time = LMT + 4 * (standard_meridian - longitude)  minutes
     where standard_meridian = 15 x UTC offset in hours   (Nepal +5:45 -> 86.25 E).

FILES (keep ALL in one folder - no sub-folders)
  app.py, requirements.txt, sun_tables_2026.csv, settings.json

ADMIN PASSWORD: never write it in this file.  Put it in Streamlit "Secrets" (see README.md).
"""

import csv
import hmac
import io
import json
import math
import os
import re
import time as time_module
from datetime import date, timedelta
from pathlib import Path

import streamlit as st

# ======================================================================================
# SECTION 1 - CONSTANTS
# ======================================================================================
LAT_COLUMNS = [0, 10, 20, 30, 35, 40, 45, 50, 52, 54, 56, 58, 60]   # table columns (deg N)
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
HERE = Path(__file__).parent
SETTINGS_FILE = HERE / "settings.json"
DEFAULT_SETTINGS = {"year": None, "utc_offset": "+05:45"}


# ======================================================================================
# SECTION 2 - READING INPUT: coordinates and UTC offset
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
        raise ValueError(f"Cannot read the number {text!r}. Use e.g. 27.7172 or 27°43'N")
    value = float(m["d"]) + float(m["m"] or 0) / 60 + float(m["s"] or 0) / 3600
    if m["sign"] == "-" or (m["hem"] or "").upper() in ("S", "W"):
        value = -value
    return value


def parse_utc_offset(text):
    """'+05:45' -> 5.75 ;  'UTC+5:30' -> 5.5 ;  '-03:30' -> -3.5 ;  '5.75' -> 5.75"""
    s = str(text).upper().replace("UTC", "").replace("GMT", "").strip()
    m = re.fullmatch(r"([+-])?(\d{1,2}):(\d{2})", s)
    try:
        if m:
            if int(m[3]) >= 60:
                raise ValueError
            hours = int(m[2]) + int(m[3]) / 60
            hours = -hours if m[1] == "-" else hours
        else:
            hours = float(s)
    except ValueError:
        raise ValueError(f"Cannot read the UTC offset {text!r}. Write it like +05:45 or -03:30") from None
    if not -12 <= hours <= 14:
        raise ValueError("UTC offset must be between -12:00 and +14:00")
    return hours


def format_utc_offset(hours):
    total = int(round(abs(hours) * 60))
    return f"UTC{'-' if hours < 0 else '+'}{total // 60:02d}:{total % 60:02d}"


# ======================================================================================
# SECTION 3 - THE EPHEMERIS TABLES (from CSV files, or extracted from an uploaded PDF)
# ======================================================================================
# A "tables" object is a dict:
#   {"year": 2026, "sunrise": [(day_number, [13 values in minutes]), ...], "sunset": [...]}
# day_number counts from "Jan 0" = 0 (31 Dec of the previous year), Jan 1 = 1, ...

_MONTHS = {m.lower(): i + 1 for i, m in enumerate(MONTH_NAMES)}
# one table row:  [month]  day  then exactly 26 numbers (13 x hour, minute)  [stray symbol]
_ROW = re.compile(r"^\s*(?:([A-Za-z]{3,5})\.?\s*)?(\d{1,2})((?:\s+\d{1,2}){26})(?:\s+\D.*)?\s*$")
_LOOSE_ROW = re.compile(r"^\s*(?:[A-Za-z]{3,5}\.?\s*)?\d{1,2}(?:\s+\d{1,2}){15,}")   # looks like a row


class PdfParseError(ValueError):
    """Raised when the PDF tables cannot be read; `details` holds text for troubleshooting."""
    def __init__(self, message, details=""):
        super().__init__(message)
        self.details = details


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


def page_lines(page, tolerance=4.0):
    """Rebuild the text lines of a PDF page from the position of every word.
    Words whose vertical centres are within `tolerance` points belong to the same row
    (table rows are ~9.7 points apart).  This copes with rows that are slightly misaligned
    or that the PDF stores in a different order."""
    words = sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    rows, current = [], []
    for w in words:
        y = (w[1] + w[3]) / 2
        if current and abs(y - sum((c[1] + c[3]) / 2 for c in current) / len(current)) > tolerance:
            rows.append(current)
            current = []
        current.append(w)
    if current:
        rows.append(current)
    return [" ".join(w[4] for w in sorted(r, key=lambda w: w[0])) for r in rows]


def _table_kind(page_text):
    """'sunrise' or 'sunset' - whichever heading appears first on the page (else None)."""
    up = re.sub(r"\s+", " ", page_text.upper())
    hits = [(up.find(t), k) for t, k in (("LOCAL MEAN TIME OF SUNRISE", "sunrise"),
                                         ("LOCAL MEAN TIME OF SUNSET", "sunset")) if t in up]
    return min(hits)[1] if hits else None


def tables_from_pages(pages):
    """Read the sunrise/sunset tables from page objects of an Indian Astronomical Ephemeris."""
    year = None
    found = {"sunrise": {}, "sunset": {}}
    unparsed = []                                     # lines that looked like rows but were rejected
    for page_no, page in enumerate(pages, 1):
        kind = _table_kind(page.get_text())
        if kind is None:
            continue
        y = re.search(r"SUN(?:RISE|SET), (20\d\d)", re.sub(r"\s+", " ", page.get_text().upper()))
        if y:
            year = year or int(y.group(1))
        month, last_doy = None, None
        for line in page_lines(page):
            u = line.upper()
            if "BEGINNING OF MORNING TWILIGHT" in u or "END OF EVENING TWILIGHT" in u:
                break                                 # second block on the page = twilight
            alone = line.strip().rstrip(".").lower()[:3]
            if re.fullmatch(r"[A-Za-z]{3,5}\.?", line.strip()) and alone in _MONTHS:
                month = _MONTHS[alone]                # month name on a line of its own
                continue
            m = _ROW.match(line)
            if not m:
                if _LOOSE_ROW.match(line):
                    unparsed.append(f"page {page_no} ({kind}): {line}")
                continue
            if m.group(1):
                month = _MONTHS.get(m.group(1).lower()[:3], month)
            if month is None or year is None:
                continue
            day = int(m.group(2))
            n = list(map(int, m.group(3).split()))
            vals = [n[i] * 60 + n[i + 1] for i in range(0, 26, 2)]
            doy = (date(year, month, 1) - date(year, 1, 1)).days + day   # Dec 34 = 3 Jan next year
            if last_doy is not None and doy <= last_doy:
                break                                 # dates went backwards: a new block started
            last_doy = doy
            if doy in found[kind] and found[kind][doy] != vals:
                raise PdfParseError(f"Two printed copies of the {kind} row for day {doy} disagree.",
                                    f"page {page_no}: {line}")
            found[kind][doy] = vals

    if year is None or not found["sunrise"] or not found["sunset"]:
        raise PdfParseError("Could not find the sunrise/sunset tables in this PDF. "
                            "Is it the 'Indian Astronomical Ephemeris'?")
    tables = {"year": year}
    for kind in ("sunrise", "sunset"):
        tables[kind] = sorted(found[kind].items())
        days = [d for d, _ in tables[kind]]
        expected = list(range(days[0], days[-1] + 1, 4))
        missing = [d for d in expected if d not in found[kind]]
        if days[0] != 0 or days[-1] < 365 or missing:
            def label(d):
                return (date(year, 1, 1) + timedelta(days=d - 1)).strftime("%d %b %Y")
            parts = []
            if missing:
                parts.append("missing dates: " + ", ".join(label(d) for d in missing))
            if days[0] != 0:
                parts.append("table does not start at 'Jan 0'")
            if days[-1] < 365:
                parts.append("table does not reach the end of the year")
            raise PdfParseError(
                f"The {kind} table was read incompletely ({len(days)} rows; " + "; ".join(parts) + ").",
                "Rows that looked like table rows but could not be read:\n"
                + ("\n".join(unparsed[:40]) or "(none - the rows were not found in the PDF text at all)"))
    return tables


def tables_from_pdf(pdf_bytes):
    """Read the sunrise/sunset tables out of an Indian Astronomical Ephemeris PDF (any year)."""
    import pymupdf  # imported here so the app still starts if the library is missing

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    return tables_from_pages(doc)


@st.cache_data(show_spinner="Reading the ephemeris PDF ...")
def cached_tables_from_pdf(pdf_bytes):
    return tables_from_pdf(pdf_bytes)


def load_all_tables():
    """Every sun_tables_YYYY.csv next to app.py  ->  {year: tables}"""
    found = {}
    for f in sorted(HERE.glob("sun_tables_*.csv")):
        year = int(re.search(r"(\d{4})", f.name).group(1))
        found[year] = tables_from_csv(f.read_text(), year)
    return found


def save_tables(tables):
    (HERE / f"sun_tables_{tables['year']}.csv").write_text(tables_to_csv(tables))


# ======================================================================================
# SECTION 4 - ADMIN SETTINGS (settings.json)
# ======================================================================================
def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        settings.update(json.loads(SETTINGS_FILE.read_text()))
    except (OSError, ValueError):
        pass
    return settings


def save_settings(settings):
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2) + "\n")


def active_tables(all_tables, settings):
    """The table the public page uses: the admin's chosen year, else the newest one."""
    if not all_tables:
        return None
    year = settings.get("year")
    return all_tables.get(year) or all_tables[max(all_tables)]


# ======================================================================================
# SECTION 5 - THE CALCULATION
# ======================================================================================
def _interpolate(xs, ys, x):
    """Straight-line interpolation of y at x between the two neighbouring points of xs."""
    if not xs[0] <= x <= xs[-1]:
        raise ValueError("value outside table range")
    i = max(k for k in range(len(xs) - 1) if xs[k] <= x)
    return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / (xs[i + 1] - xs[i])


def latitude_profile(tables, kind, lat):
    """Step 1: for every tabulated date, interpolate to the requested latitude."""
    if not 0 <= lat <= 60:
        raise ValueError("Latitude must be between 0 and 60 degrees North (range of the ephemeris tables).")
    days = [d for d, _ in tables[kind]]
    return days, [_interpolate(LAT_COLUMNS, vals, lat) for _, vals in tables[kind]]


def compute_year(tables, lat, lon, utc_hours):
    """Sunrise & sunset (standard time, minutes after midnight) for every day of the year."""
    if not -180 <= lon <= 180:
        raise ValueError("Longitude must be between -180 and 180 degrees.")
    year = tables["year"]
    correction = 4.0 * (utc_hours * 15 - lon)               # minutes; + if west of the meridian
    rise_days, rise_vals = latitude_profile(tables, "sunrise", lat)
    set_days, set_vals = latitude_profile(tables, "sunset", lat)
    rows, d = [], date(year, 1, 1)
    while d.year == year:
        n = (d - date(year, 1, 1)).days + 1
        rise_lmt = _interpolate(rise_days, rise_vals, n)    # Step 2: interpolate in date
        set_lmt = _interpolate(set_days, set_vals, n)
        rows.append({"date": d, "rise": rise_lmt + correction, "set": set_lmt + correction,
                     "length": set_lmt - rise_lmt})
        d += timedelta(days=1)
    return {"year": year, "lat": lat, "lon": lon, "utc_hours": utc_hours,
            "correction": correction, "rows": rows}


def nearest_minute(minutes):
    return int(math.floor(minutes + 0.5)) % 1440


def hhmm(minutes):
    m = nearest_minute(minutes)
    return f"{m // 60:02d}:{m % 60:02d}"


def grid_cells(result, key):
    """{(month, day): 'HH:MM'} for key = 'rise' or 'set'."""
    return {(r["date"].month, r["date"].day): hhmm(r[key]) for r in result["rows"]}


def location_text(result):
    return f"Latitude {result['lat']:.5f}   Longitude {result['lon']:.5f}"


# ======================================================================================
# SECTION 6 - DOWNLOAD FILES (Excel, PDF, CSV)
# ======================================================================================
KINDS = (("rise", "Sunrise"), ("set", "Sunset"))


def make_excel(result):
    """Sheets: Sunrise, Sunset (days x months, like the web page) and Daily list."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="DDDDDD")
    zone = format_utc_offset(result["utc_hours"])
    note = f"Local standard time ({zone}). Accuracy about +-1 minute. Source: Indian Astronomical Ephemeris, IMD."

    for key, label in KINDS:
        ws = wb.create_sheet(label)
        ws["A1"] = f"{label} Table for {result['year']}"
        ws["A1"].font = Font(bold=True, size=14)
        ws["A2"] = f"Location: {location_text(result)}"
        ws["A3"] = f"Time zone offset: {zone}"
        ws["A4"] = note
        ws.append([])
        ws.append(["Day"] + MONTH_NAMES)
        for c in ws[6]:
            c.font = Font(bold=True); c.fill = head_fill; c.alignment = Alignment(horizontal="center")
        cells = {(r["date"].month, r["date"].day): nearest_minute(r[key]) for r in result["rows"]}
        for day in range(1, 32):
            ws.append([day] + [(cells[(m, day)] / 1440 if (m, day) in cells else None) for m in range(1, 13)])
        for row in ws.iter_rows(min_row=7, max_row=37, min_col=2, max_col=13):
            for c in row:
                c.number_format = "hh:mm"; c.alignment = Alignment(horizontal="center")
        ws.column_dimensions["A"].width = 8
        for col in "BCDEFGHIJKLM":
            ws.column_dimensions[col].width = 8
        ws.freeze_panes = "B7"

    ws = wb.create_sheet("Daily list")
    ws["A1"] = f"Daily sunrise and sunset {result['year']}  -  {location_text(result)}  -  {zone}"
    ws["A1"].font = Font(bold=True)
    ws.append([])
    ws.append(["Date", "Day", "Sunrise", "Sunset", "Day length"])
    for c in ws[3]:
        c.font = Font(bold=True); c.fill = head_fill
    for r in result["rows"]:
        ws.append([r["date"], r["date"].strftime("%a"), nearest_minute(r["rise"]) / 1440,
                   nearest_minute(r["set"]) / 1440, nearest_minute(r["length"]) / 1440])
    for row in ws.iter_rows(min_row=4, min_col=1, max_col=5):
        row[0].number_format = "yyyy-mm-dd"
        for c in row[2:]:
            c.number_format = "hh:mm"
    for col, w in zip("ABCDE", (12, 6, 10, 10, 11)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A4"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_csv(result):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["date", "weekday", "sunrise", "sunset", "day_length"])
    for r in result["rows"]:
        w.writerow([r["date"].isoformat(), r["date"].strftime("%a"), hhmm(r["rise"]), hhmm(r["set"]),
                    hhmm(r["length"])])
    return out.getvalue()


def make_pdf(result):
    """Two landscape pages: the sunrise table, then the sunset table."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    zone = format_utc_offset(result["utc_hours"])
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24,
                            topMargin=18, bottomMargin=14, title=f"Sunrise and sunset {result['year']}")
    story = []
    for i, (key, label) in enumerate(KINDS):
        cells = grid_cells(result, key)
        data = [["Day"] + MONTH_NAMES]
        for day in range(1, 32):
            data.append([str(day)] + [cells.get((m, day), "") for m in range(1, 13)])
        table = Table(data, colWidths=[30] + [58] * 12, rowHeights=[13.5] * 32, repeatRows=1)
        table.setStyle(TableStyle([
            ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTNAME", (0, 1), (0, -1), "Helvetica-Bold")]))
        story += [Paragraph(f"{label} Table for {result['year']}", styles["Title"]),
                  Paragraph(f"Location: {location_text(result)} &nbsp;&nbsp; Time zone offset: {zone}",
                            styles["Normal"]),
                  Paragraph("All times are local standard time. Accuracy about +-1 minute. "
                            "Source: Indian Astronomical Ephemeris, IMD.", styles["Normal"]),
                  Spacer(1, 6), table]
        if i == 0:
            story.append(PageBreak())
    doc.build(story)
    return buf.getvalue()


# ======================================================================================
# SECTION 7 - SHOWING THE TABLES ON THE WEB PAGE
# ======================================================================================
PAGE_CSS = """
<style>
table.sun {border-collapse: collapse; width: 100%; font-size: 0.9rem;}
table.sun th, table.sun td {border: 1px solid rgba(128,128,128,0.35); padding: 7px 4px; text-align: center;}
table.sun th {background: rgba(128,128,128,0.12);}
table.sun td:first-child, table.sun tbody th {font-weight: 700;}
</style>
"""


def grid_html(result, key):
    cells = grid_cells(result, key)
    head = "<tr><th>Day</th>" + "".join(f"<th>{m}</th>" for m in MONTH_NAMES) + "</tr>"
    body = ""
    for day in range(1, 32):
        tds = "".join(f"<td>{cells.get((m, day), '')}</td>" for m in range(1, 13))
        body += f"<tr><th>{day}</th>{tds}</tr>"
    return f"<div style='overflow-x:auto'><table class='sun'><thead>{head}</thead><tbody>{body}</tbody></table></div>"


# ======================================================================================
# SECTION 8 - ADMIN LOGIN
# ======================================================================================
def get_admin_credentials():
    """Username/password come from Streamlit Secrets (or environment variables when testing).
    They are NEVER stored in this file."""
    user = pw = None
    try:
        user, pw = st.secrets.get("ADMIN_USERNAME"), st.secrets.get("ADMIN_PASSWORD")
    except Exception:
        pass
    user = user or os.environ.get("ADMIN_USERNAME")
    pw = pw or os.environ.get("ADMIN_PASSWORD")
    return (str(user) if user else None), (str(pw) if pw else None)


def check_login(username, password, real_user, real_pw):
    a = hmac.compare_digest(username.encode(), real_user.encode())
    b = hmac.compare_digest(password.encode(), real_pw.encode())
    return a and b


# ======================================================================================
# SECTION 9 - THE PAGES
# ======================================================================================
def calculator_page():
    settings = load_settings()
    all_tables = load_all_tables()
    default_tables = active_tables(all_tables, settings)      # the year the admin made active
    if default_tables is None:
        st.warning("No ephemeris table is loaded yet. The administrator must upload one in the Admin tab.")
        return
    try:
        utc_hours = parse_utc_offset(settings["utc_offset"])
    except ValueError:
        utc_hours = 5.75

    years = sorted(all_tables)
    st.caption(f"Time zone {format_utc_offset(utc_hours)}  ·  Accuracy about ±1 minute")

    with st.form("location_form"):
        st.markdown("**Location and year**")
        c1, c2, c3 = st.columns(3)
        lat_text = c1.text_input("Latitude (°N, 0 to 60)", value="27.7")
        lon_text = c2.text_input("Longitude (°E)", value="85.317")
        year_choice = c3.selectbox("Year", years, index=years.index(default_tables["year"]))
        st.caption("Decimal like 27.7172, or degrees-minutes like 27°43'N.  "
                   "Note: 27.42 means 27.42°, not 27°42'.")
        go = st.form_submit_button("Show sunrise and sunset data", type="primary")

    if go:
        try:
            st.session_state["query"] = (parse_coord(lat_text), parse_coord(lon_text), int(year_choice))
        except ValueError as e:
            st.session_state.pop("query", None)
            st.error(str(e))
    if "query" not in st.session_state:
        return

    lat, lon, year = st.session_state["query"]
    tables = all_tables.get(year, default_tables)             # fall back if that year was removed
    try:
        result = compute_year(tables, lat, lon, utc_hours)
    except ValueError as e:
        st.error(str(e))
        return

    st.markdown(f"### Location: {location_text(result)}")
    st.markdown(f"**Time zone offset:** {format_utc_offset(utc_hours)}  \n"
                "All times are in local standard time.")

    name = f"sunrise_sunset_{result['year']}_lat{lat:.3f}_lon{lon:.3f}"
    d1, d2, d3, _ = st.columns([1.3, 1.3, 1.3, 3])
    d1.download_button("⬇ Excel (.xlsx)", make_excel(result), f"{name}.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    d2.download_button("⬇ PDF", make_pdf(result), f"{name}.pdf", "application/pdf")
    d3.download_button("⬇ CSV", make_csv(result), f"{name}.csv", "text/csv")

    for key, label in KINDS:
        st.subheader(f"{label} Table for {result['year']}")
        st.markdown(grid_html(result, key), unsafe_allow_html=True)


def admin_page():
    real_user, real_pw = get_admin_credentials()
    if not (real_user and real_pw):
        st.info("The admin login is not set up yet.\n\n"
                "On Streamlit Cloud open your app → ⋮ menu → **Settings → Secrets** and paste:\n\n"
                "```\nADMIN_USERNAME = \"admin\"\nADMIN_PASSWORD = \"choose-a-strong-password\"\n```\n"
                "Save, then reload this page. (Never write the password inside app.py or GitHub.)")
        return

    if not st.session_state.get("is_admin"):
        with st.form("login_form"):
            u = st.text_input("Username")
            p = st.text_input("Password", type="password")
            if st.form_submit_button("Log in"):
                if check_login(u, p, real_user, real_pw):
                    st.session_state["is_admin"] = True
                    st.rerun()
                else:
                    time_module.sleep(1.5)          # slows down password guessing
                    st.error("Wrong username or password.")
        return

    # ------------------------------------------------------------------ logged in
    top1, top2 = st.columns([5, 1])
    top1.success("Logged in as administrator.")
    if top2.button("Log out"):
        st.session_state["is_admin"] = False
        st.rerun()
    if "flash" in st.session_state:
        st.success(st.session_state.pop("flash"))

    settings = load_settings()
    all_tables = load_all_tables()

    # ---- A. add a new year from the PDF
    st.subheader("1. Add a new year (upload the ephemeris PDF)")
    pdf = st.file_uploader("Indian Astronomical Ephemeris PDF, e.g. IAE_2027.pdf", type="pdf")
    if pdf is not None:
        try:
            new = cached_tables_from_pdf(pdf.getvalue())
            st.success(f"Found the {new['year']} tables ({len(new['sunrise'])} dates each for sunrise and sunset).")
            b1, b2 = st.columns(2)
            if b1.button(f"Save {new['year']} and make it the default year", type="primary"):
                try:
                    save_tables(new)
                    settings["year"] = new["year"]
                    save_settings(settings)
                    st.session_state["flash"] = f"{new['year']} saved and activated."
                    st.rerun()
                except OSError as e:
                    st.error(f"Could not write files on the server: {e}")
            b2.download_button(f"⬇ Keep a copy: sun_tables_{new['year']}.csv", tables_to_csv(new),
                               f"sun_tables_{new['year']}.csv", "text/csv",
                               help="Upload this file to GitHub next to app.py to keep the year permanently.")
        except PdfParseError as e:
            st.error(str(e))
            with st.expander("Technical details (copy these and send them to the developer)"):
                st.code(e.details or "(no extra details)")
        except Exception as e:
            st.error(f"Could not read this PDF: {e}")

    # ---- B. settings
    st.subheader("2. Settings")
    if not all_tables:
        st.warning("No tables yet - upload a PDF above.")
        return
    years = sorted(all_tables)
    current = active_tables(all_tables, settings)["year"]
    with st.form("settings_form"):
        year = st.selectbox("Default year (pre-selected for visitors, who can still pick any other year)", years, index=years.index(current))
        offset = st.text_input("Time zone as UTC offset", value=settings["utc_offset"],
                               help="Nepal +05:45 · India +05:30 · Bangladesh +06:00 · Bhutan +06:00")
        try:
            meridian = parse_utc_offset(offset) * 15
            st.caption(f"= {format_utc_offset(parse_utc_offset(offset))}  →  standard meridian {meridian:g}°E")
        except ValueError:
            pass
        if st.form_submit_button("Save settings", type="primary"):
            try:
                parse_utc_offset(offset)
                settings.update(year=int(year), utc_offset=offset.strip())
                save_settings(settings)
                st.session_state["flash"] = "Settings saved."
                st.rerun()
            except ValueError as e:
                st.error(str(e))
            except OSError as e:
                st.error(f"Could not write settings on the server: {e}")

    with st.expander("Make these settings permanent (they can reset when the app restarts)"):
        st.write("On Streamlit Cloud the server's files can be reset when the app restarts or is "
                 "redeployed. To keep settings forever, edit **settings.json** in GitHub to contain:")
        st.code(json.dumps({"year": current, "utc_offset": settings["utc_offset"]}, indent=2), language="json")
        st.write("and upload any new `sun_tables_YYYY.csv` (use the 'Keep a copy' button) next to `app.py`.")


def main():
    st.set_page_config(page_title="Sunrise & Sunset - IMD Ephemeris", page_icon="🌅", layout="wide")
    st.markdown(PAGE_CSS, unsafe_allow_html=True)
    st.title("🌅 Sunrise & Sunset calculator")
    tab_public, tab_admin = st.tabs(["Sunrise & Sunset", "🔒 Admin"])
    with tab_public:
        calculator_page()
    with tab_admin:
        admin_page()


if __name__ == "__main__":
    main()
