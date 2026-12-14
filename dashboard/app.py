"""Streamlit dashboard for the Malaysia air quality pipeline.

Run from the project root:  streamlit run dashboard/app.py
"""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import text

# Make the project root importable when Streamlit runs this file directly
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.extract import LOCATIONS  # noqa: E402
from src.load import get_engine  # noqa: E402

CACHE_SECONDS = 300

# Malaysia's API category colours (blue -> red), always shown with the category name
CATEGORY_ORDER = ["Good", "Moderate", "Unhealthy", "Very Unhealthy", "Hazardous"]
CATEGORY_COLORS = {
    "Good": "#257de0",
    "Moderate": "#0aac23",
    "Unhealthy": "#fbb315",
    "Very Unhealthy": "#f18a59",
    "Hazardous": "#dc3c3d",
}
LINE_COLOR = "#257de0"
THRESHOLD_COLOR = "#c2c2c2"

st.set_page_config(page_title="Malaysia Air Quality", layout="wide")


def city_name(location: str) -> str:
    return location.replace("_", " ").title()


@st.cache_resource
def engine():
    return get_engine()


@st.cache_data(ttl=CACHE_SECONDS)
def query(sql: str, **params) -> pd.DataFrame:
    with engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params)


def load_latest() -> pd.DataFrame:
    df = query("SELECT * FROM v_latest_api")
    coords = pd.DataFrame(
        [(loc, lat, lon) for loc, (lat, lon) in LOCATIONS.items()],
        columns=["location", "lat", "lon"],
    )
    df = df.merge(coords, on="location", how="left")
    df["city"] = df["location"].map(city_name)
    return df.sort_values("api", ascending=False)


def load_history(days: int) -> pd.DataFrame:
    df = query(
        """
        SELECT location, measured_at_myt, api, api_category, dominant_pollutant, pm2_5, ozone
        FROM air_quality_hourly
        WHERE measured_at_utc >= now() - make_interval(days => :days)
        ORDER BY location, measured_at_utc
        """,
        days=days,
    )
    df["city"] = df["location"].map(city_name)
    return df


def load_runs() -> pd.DataFrame:
    return query(
        """
        SELECT run_id, started_at AT TIME ZONE 'Asia/Kuala_Lumpur' AS started_myt, status,
               rows_loaded, ROUND(EXTRACT(EPOCH FROM finished_at - started_at)::numeric, 1)
                   AS duration_s, error_message
        FROM pipeline_runs
        ORDER BY run_id DESC
        LIMIT 20
        """
    )


# ---------------------------------------------------------------- header
st.title("Malaysia Air Quality")
st.caption(
    "Estimated Air Pollutant Index (API / IPU) from modelled Open-Meteo (CAMS) data, "
    "refreshed daily by the pipeline. Not official DOE readings."
)

try:
    latest = load_latest()
except Exception as exc:  # database not running or not initialised
    st.error(f"Could not reach the database. Is the Postgres container running?\n\n{exc}")
    st.stop()

if latest.empty:
    st.info("No data yet. Run the pipeline first:  python -m src.pipeline")
    st.stop()

# ---------------------------------------------------------------- headline tiles
worst = latest.iloc[0]
unhealthy_count = int((latest["api"] > 100).sum())
updated = latest["measured_at_myt"].max()

col1, col2, col3 = st.columns(3)
col1.metric("Highest API now", f"{worst['api']}", f"{worst['city']} · {worst['api_category']}",
            delta_color="off")
col2.metric("Cities above API 100", f"{unhealthy_count} of {len(latest)}")
col3.metric("Latest reading (MYT)", updated.strftime("%d %b %Y, %H:%M"))

# ---------------------------------------------------------------- map + table
st.subheader("Current API by city")
map_col, table_col = st.columns([3, 2])

with map_col:
    fig_map = px.scatter_map(
        latest,
        lat="lat",
        lon="lon",
        color="api_category",
        color_discrete_map=CATEGORY_COLORS,
        category_orders={"api_category": CATEGORY_ORDER},
        hover_name="city",
        hover_data={"api": True, "dominant_pollutant": True, "measured_at_myt": True,
                    "lat": False, "lon": False, "api_category": False},
        labels={"api_category": "API category", "api": "API",
                "dominant_pollutant": "Dominant pollutant", "measured_at_myt": "Time (MYT)"},
        text="city",
        zoom=4.6,
        center={"lat": 4.0, "lon": 108.0},
        map_style="carto-positron",
        height=420,
    )
    fig_map.update_traces(marker={"size": 16}, textposition="top center")
    fig_map.update_layout(margin={"l": 0, "r": 0, "t": 0, "b": 0},
                          legend={"orientation": "h", "y": -0.02})
    st.plotly_chart(fig_map, width="stretch")

with table_col:
    table = latest[["city", "api", "api_category", "dominant_pollutant", "pm2_5", "pm10"]].rename(
        columns={"city": "City", "api": "API", "api_category": "Category",
                 "dominant_pollutant": "Dominant", "pm2_5": "PM2.5 µg/m³", "pm10": "PM10 µg/m³"}
    )
    st.dataframe(table, hide_index=True, width="stretch", height=420)

# ---------------------------------------------------------------- trends
st.subheader("API trend by city")
days = st.radio("Time range", [1, 3, 7, 30], index=2, horizontal=True,
                format_func=lambda d: f"Last {d} day" + ("s" if d > 1 else ""))
history = load_history(days)

if history.empty:
    st.info("No readings in this range yet.")
else:
    city_order = latest["city"].tolist()  # same order as the table: worst first
    fig_trend = px.line(
        history,
        x="measured_at_myt",
        y="api",
        facet_col="city",
        facet_col_wrap=3,
        category_orders={"city": city_order},
        color_discrete_sequence=[LINE_COLOR],
        hover_data={"api_category": True, "dominant_pollutant": True, "city": False},
        labels={"measured_at_myt": "", "api": "API", "api_category": "Category",
                "dominant_pollutant": "Dominant pollutant"},
        height=620,
    )
    fig_trend.update_traces(line={"width": 2})
    for level in (100, 200):
        fig_trend.add_hline(y=level, line_width=1, line_color=THRESHOLD_COLOR,
                            row="all", col="all")
    fig_trend.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))
    fig_trend.update_yaxes(rangemode="tozero")
    fig_trend.update_layout(margin={"l": 0, "r": 0, "t": 30, "b": 0}, hovermode="x")
    st.plotly_chart(fig_trend, width="stretch")
    st.caption("Grey lines mark API 100 (Unhealthy) and 200 (Very Unhealthy).")

    with st.expander("Show data table"):
        st.dataframe(history.drop(columns=["location"]), hide_index=True,
                     width="stretch")

# ---------------------------------------------------------------- pipeline health
st.subheader("Pipeline health")
runs = load_runs()

if runs.empty:
    st.info("No pipeline runs recorded yet.")
else:
    last = runs.iloc[0]
    icon = {"success": "✅", "failed": "❌", "running": "⏳"}.get(last["status"], "")
    success_rate = (runs["status"] == "success").mean() * 100

    h1, h2, h3 = st.columns(3)
    h1.metric("Last run", f"{icon} {last['status'].title()}",
              last["started_myt"].strftime("%d %b %H:%M MYT"), delta_color="off")
    h2.metric("Rows in last run", f"{last['rows_loaded'] or 0}")
    h3.metric(f"Success rate (last {len(runs)} runs)", f"{success_rate:.0f}%")

    st.dataframe(runs, hide_index=True, width="stretch")
