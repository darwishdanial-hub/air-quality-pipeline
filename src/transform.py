"""Transform step: turn raw Open-Meteo JSON into a clean hourly table with an estimated API.

Output: one row per (location, hour) with pollutant concentrations, Malaysia time,
an estimated Air Pollutant Index (API / IPU), its category and the dominant pollutant.

About the API estimate
----------------------
Malaysia's official API is published by the Department of Environment (DOE) from
ground monitoring stations. This project estimates a comparable index from
modelled concentrations:

1. Average each pollutant over its standard's averaging period
   (24 h for PM, 8 h for O3 and CO, 1 h for NO2 and SO2).
2. Sub-index = averaged concentration / Malaysian Ambient Air Quality Standard
   (MAAQG 2020) limit x 100, so 100 means "exactly at the national limit".
3. API = the highest sub-index; the pollutant behind it is the dominant pollutant.

This is a normalised approximation, not DOE's official breakpoint table.
Check the limits in STANDARDS against the DOE/MAAQG documents before quoting numbers.
"""

import json
import logging
from pathlib import Path

import pandas as pd

from src.extract import POLLUTANTS, RAW_DIR

logger = logging.getLogger(__name__)

LOCAL_TZ = "Asia/Kuala_Lumpur"

# pollutant column: (averaging period in hours, MAAQG 2020 limit in µg/m³)
STANDARDS = {
    "pm2_5": (24, 35.0),
    "pm10": (24, 100.0),
    "ozone": (8, 100.0),
    "carbon_monoxide": (8, 10_000.0),  # 10 mg/m³
    "nitrogen_dioxide": (1, 280.0),
    "sulphur_dioxide": (1, 250.0),
}

# A rolling average needs at least this share of its window to be valid
MIN_COVERAGE = 0.75

# Hours of history needed before the longest (24 h) average is complete
WARMUP_HOURS = max(hours for hours, _ in STANDARDS.values()) - 1

# Malaysian API categories: upper bound (inclusive) -> label
API_CATEGORIES = [
    (50, "Good"),
    (100, "Moderate"),
    (200, "Unhealthy"),
    (300, "Very Unhealthy"),
    (float("inf"), "Hazardous"),
]

OUTPUT_COLUMNS = [
    "location",
    "measured_at_utc",
    "measured_at_myt",
    *POLLUTANTS,
    "api",
    "api_category",
    "dominant_pollutant",
    "extracted_at",
]


def read_raw_file(path: Path) -> pd.DataFrame:
    """Flatten one raw JSON file into rows: one per hour, one column per pollutant."""
    record = json.loads(Path(path).read_text(encoding="utf-8"))
    hourly = record["payload"]["hourly"]

    df = pd.DataFrame(hourly).rename(columns={"time": "measured_at_utc"})
    df["location"] = record["location"]
    df["extracted_at"] = record["extracted_at"]
    return df


def read_raw(paths: list[Path]) -> pd.DataFrame:
    """Read and stack several raw files."""
    frames = [read_raw_file(p) for p in paths]
    if not frames:
        raise ValueError("No raw files to transform.")
    return pd.concat(frames, ignore_index=True)


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Fix types, drop forecast hours, invalid values and duplicates."""
    df = df.copy()
    df["measured_at_utc"] = pd.to_datetime(df["measured_at_utc"], utc=True)
    df["extracted_at"] = pd.to_datetime(df["extracted_at"], utc=True)

    # Open-Meteo also returns forecast hours: keep only hours that have happened
    df = df[df["measured_at_utc"] <= df["extracted_at"]]

    for col in POLLUTANTS:
        df[col] = pd.to_numeric(df[col], errors="coerce")
        # A negative concentration is physically impossible: treat as missing
        df[col] = df[col].mask(df[col] < 0)

    df = df.dropna(subset=POLLUTANTS, how="all")

    # If the same hour arrives in several runs, keep the most recent extraction
    df = (
        df.sort_values(["location", "measured_at_utc", "extracted_at"])
        .drop_duplicates(subset=["location", "measured_at_utc"], keep="last")
        .reset_index(drop=True)
    )
    return df


def categorise(api: float) -> str | None:
    """Map an API value to its Malaysian category label."""
    if pd.isna(api):
        return None
    for upper, label in API_CATEGORIES:
        if api <= upper:
            return label
    return None


def add_api(df: pd.DataFrame) -> pd.DataFrame:
    """Add api, api_category and dominant_pollutant, then drop warm-up hours."""
    sub_index_cols = [f"si_{col}" for col in STANDARDS]
    parts = []

    for _, group in df.groupby("location", sort=False):
        group = group.sort_values("measured_at_utc").set_index("measured_at_utc")

        for col, (hours, limit) in STANDARDS.items():
            min_periods = max(1, int(hours * MIN_COVERAGE))
            avg = group[col].rolling(f"{hours}h", min_periods=min_periods).mean()
            group[f"si_{col}"] = avg / limit * 100

        # Drop the first hours, whose 24 h averages are built on partial history
        first_hour = group.index.min()
        group = group[group.index >= first_hour + pd.Timedelta(hours=WARMUP_HOURS)]
        parts.append(group.reset_index())

    df = pd.concat(parts, ignore_index=True)

    sub_indices = df[sub_index_cols]
    has_any = sub_indices.notna().any(axis=1)

    df["api"] = sub_indices.max(axis=1).round().astype("Int64")
    df["dominant_pollutant"] = None
    df.loc[has_any, "dominant_pollutant"] = (
        sub_indices[has_any].idxmax(axis=1).str.removeprefix("si_")
    )
    df["api_category"] = df["api"].map(categorise)

    return df.drop(columns=sub_index_cols)


def find_duplicate_series(
    df: pd.DataFrame, min_identical: int = 4
) -> list[tuple[str, str, list[str]]]:
    """Find pairs of locations where most pollutants are identical in every shared hour.

    Returns (location_a, location_b, identical_pollutants) for each pair with at least
    `min_identical` identical pollutant series. This usually means both locations fall
    in the same model grid cell, so one of them adds little information. (Comparing
    all pollutants at once is too strict: nearby towns can share every pollutant
    except one that comes from a finer source.)
    """
    series = {
        location: group.set_index("measured_at_utc")[POLLUTANTS].sort_index()
        for location, group in df.groupby("location")
    }
    names = sorted(series)
    duplicates = []
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            common = series[a].index.intersection(series[b].index)
            if common.empty:
                continue
            identical = [
                col
                for col in POLLUTANTS
                if series[a].loc[common, col].equals(series[b].loc[common, col])
            ]
            if len(identical) >= min_identical:
                duplicates.append((a, b, identical))
    return duplicates


def transform(paths: list[Path]) -> pd.DataFrame:
    """Run the full transform on a list of raw files."""
    cleaned = clean(read_raw(paths))
    for a, b, identical in find_duplicate_series(cleaned):
        logger.warning(
            "Data quality: %s and %s have identical %s in every hour (same model cell?)",
            a, b, ", ".join(identical),
        )
    df = add_api(cleaned)
    # Malaysia local time without a timezone, for readable charts and queries
    df["measured_at_myt"] = df["measured_at_utc"].dt.tz_convert(LOCAL_TZ).dt.tz_localize(None)
    df = df[OUTPUT_COLUMNS].sort_values(["location", "measured_at_utc"]).reset_index(drop=True)
    logger.info("Transform finished: %d rows for %d locations", len(df), df["location"].nunique())
    return df


def latest_raw_files(raw_dir: Path = RAW_DIR) -> list[Path]:
    """Return the raw files of the most recent extract run."""
    files = sorted(raw_dir.glob("*/*.json"))
    if not files:
        return []
    latest_suffix = max(f.parent.name + f.stem.rsplit("_", 1)[-1] for f in files)
    return [f for f in files if f.parent.name + f.stem.rsplit("_", 1)[-1] == latest_suffix]


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    result = transform(latest_raw_files())
    pd.set_option("display.width", 200)
    print(result.tail(8).to_string(index=False))
    print("\nAPI by location (latest hour):")
    print(
        result.sort_values("measured_at_utc")
        .groupby("location")
        .tail(1)[["location", "measured_at_myt", "api", "api_category", "dominant_pollutant"]]
        .to_string(index=False)
    )
