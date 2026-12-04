"""Streamlit web app:  streamlit run app.py"""
import io
from datetime import date

import pandas as pd
import streamlit as st

from sunriset import parse_coord, sun_times
from sunriset.core import date_range, get_tables

st.set_page_config(page_title="Sunrise / Sunset from IMD Ephemeris", page_icon="🌅", layout="wide")
st.title("🌅 Sunrise & sunset from the Indian Astronomical Ephemeris")
st.caption("Interpolated from IMD/PAC Kolkata tables (Greenwich-meridian LMT, 0–60° N, 4-day interval). "
           "Accuracy ≈ ±1 minute (tables are rounded to whole minutes).")

ZONES = {"Nepal – NST (UTC+05:45, 86.25°E)": 86.25, "India – IST (UTC+05:30, 82.5°E)": 82.5, "Custom": None}

with st.sidebar:
    st.header("Settings")
    zone = st.selectbox("Time zone / standard meridian", list(ZONES))
    std = ZONES[zone] if ZONES[zone] is not None else st.number_input("Standard meridian (°E)", value=86.25, step=0.25)
    method = st.radio("Interpolation", ["linear", "cubic"], help="linear = IMD's published method")
    st.markdown("Coordinates may be decimal (`27.7172`) or DMS (`27°43'N`, `85 19 26 E`). "
                "**Note:** `27.4200` is 27.42°, not 27°42′.")

tab1, tab2 = st.tabs(["Single place", "Many places (CSV)"])

with tab1:
    c1, c2, c3, c4 = st.columns([2, 2, 2, 2])
    name = c1.text_input("Place", "Kathmandu")
    lat_s = c2.text_input("Latitude", "27.7172")
    lon_s = c3.text_input("Longitude", "85.3240")
    day = c4.date_input("Date", date.today() if date.today().year == 2026 else date(2026, 6, 21),
                        min_value=date(2026, 1, 1), max_value=date(2026, 12, 31))
    try:
        lat, lon = parse_coord(lat_s), parse_coord(lon_s)
        r = sun_times(day, lat, lon, std_meridian=std, method=method)
        a, b, c = st.columns(3)
        a.metric("Sunrise", r.sunrise); b.metric("Sunset", r.sunset); c.metric("Day length", r.day_length)
        with st.expander("Working (as in the manual method)"):
            st.write(f"LMT sunrise {r.sunrise_lmt_min // 60:.0f} h {r.sunrise_lmt_min % 60:.2f} min · "
                     f"LMT sunset {r.sunset_lmt_min // 60:.0f} h {r.sunset_lmt_min % 60:.2f} min")
            st.write(f"Longitude correction 4×({std} − {lon:.4f}) = {r.longitude_correction_min:+.2f} min")
        days = list(date_range(date(2026, 1, 1), date(2026, 12, 31)))
        df = pd.DataFrame([{"name": name, **sun_times(d, lat, lon, std_meridian=std, method=method).as_dict()}
                           for d in days])
        chart = pd.DataFrame({"sunrise (h)": [sun_times(d, lat, lon, std_meridian=std, method=method).sunrise_min / 60 for d in days],
                              "sunset (h)": [sun_times(d, lat, lon, std_meridian=std, method=method).sunset_min / 60 for d in days]},
                             index=pd.to_datetime(days))
        st.line_chart(chart)
        st.download_button("⬇ Download full-year CSV", df.to_csv(index=False), f"{name or 'place'}_2026.csv", "text/csv")
    except ValueError as e:
        st.error(str(e))

with tab2:
    st.write("Upload a CSV with columns **name, lat, lon** (optional **std_meridian**).")
    up = st.file_uploader("places.csv", type="csv")
    c1, c2 = st.columns(2)
    d1 = c1.date_input("From", date(2026, 1, 1), min_value=date(2026, 1, 1), max_value=date(2026, 12, 31), key="d1")
    d2 = c2.date_input("To", date(2026, 12, 31), min_value=date(2026, 1, 1), max_value=date(2026, 12, 31), key="d2")
    if up is not None:
        try:
            places = pd.read_csv(up, dtype=str)
            rows = []
            for _, p in places.iterrows():
                s = float(p["std_meridian"]) if "std_meridian" in p and pd.notna(p["std_meridian"]) else std
                for d in date_range(d1, d2):
                    rows.append({"name": p["name"], **sun_times(d, parse_coord(p["lat"]), parse_coord(p["lon"]),
                                                                std_meridian=s, method=method).as_dict()})
            out = pd.DataFrame(rows)
            st.dataframe(out, use_container_width=True, height=400)
            st.download_button("⬇ Download CSV", out.to_csv(index=False), "sun_times.csv", "text/csv")
        except (ValueError, KeyError) as e:
            st.error(f"{type(e).__name__}: {e}")
