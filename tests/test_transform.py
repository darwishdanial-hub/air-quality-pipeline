import math

import pandas as pd
import pytest

from src.extract import POLLUTANTS
from src.transform import (
    WARMUP_HOURS,
    add_api,
    categorise,
    clean,
    find_duplicate_series,
)


def raw_rows(location="kuala_lumpur", hours=3, start="2026-12-14T08:00",
             extracted_at="2026-12-14T10:30:00+00:00", **values):
    """Build rows shaped like read_raw() output: string times, one column per pollutant."""
    times = pd.date_range(start, periods=hours, freq="h").strftime("%Y-%m-%dT%H:%M")
    df = pd.DataFrame({"measured_at_utc": times})
    for col in POLLUTANTS:
        df[col] = values.get(col, 1.0)
    df["location"] = location
    df["extracted_at"] = extracted_at
    return df


def cleaned_rows(location="kuala_lumpur", hours=30, **values):
    """Build rows shaped like clean() output, all in the past."""
    return clean(raw_rows(location, hours=hours, start="2026-12-01T00:00", **values))


# ---------------------------------------------------------------- clean


def test_clean_drops_forecast_hours():
    df = clean(raw_rows(hours=4))  # 08:00-11:00, extracted at 10:30

    assert df["measured_at_utc"].dt.hour.tolist() == [8, 9, 10]


def test_clean_treats_negative_values_as_missing():
    df = raw_rows(hours=1)
    df.loc[0, "pm2_5"] = -5.0

    result = clean(df)

    assert math.isnan(result.loc[0, "pm2_5"])
    assert result.loc[0, "pm10"] == 1.0


def test_clean_drops_rows_with_no_readings():
    df = raw_rows(hours=2)
    df.loc[0, POLLUTANTS] = None

    result = clean(df)

    assert len(result) == 1


def test_clean_keeps_latest_extraction_for_duplicate_hours():
    older = raw_rows(hours=1, extracted_at="2026-12-14T09:00:00+00:00", pm2_5=10.0)
    newer = raw_rows(hours=1, extracted_at="2026-12-14T10:00:00+00:00", pm2_5=20.0)

    result = clean(pd.concat([older, newer]))

    assert len(result) == 1
    assert result.loc[0, "pm2_5"] == 20.0


# ---------------------------------------------------------------- categorise


@pytest.mark.parametrize(
    "api, expected",
    [
        (0, "Good"),
        (50, "Good"),
        (51, "Moderate"),
        (100, "Moderate"),
        (101, "Unhealthy"),
        (200, "Unhealthy"),
        (201, "Very Unhealthy"),
        (300, "Very Unhealthy"),
        (301, "Hazardous"),
        (float("nan"), None),
    ],
)
def test_categorise_boundaries(api, expected):
    assert categorise(api) == expected


# ---------------------------------------------------------------- add_api


def test_api_is_100_when_pm25_is_at_the_national_limit():
    zeros = {col: 0.0 for col in POLLUTANTS}
    df = cleaned_rows(hours=30, **{**zeros, "pm2_5": 35.0})

    result = add_api(df)

    assert (result["api"] == 100).all()
    assert (result["dominant_pollutant"] == "pm2_5").all()
    assert (result["api_category"] == "Moderate").all()


def test_api_drops_warmup_hours():
    df = cleaned_rows(hours=30)

    result = add_api(df)

    assert len(result) == 30 - WARMUP_HOURS


def test_api_uses_the_worst_pollutant():
    zeros = {col: 0.0 for col in POLLUTANTS}
    df = cleaned_rows(hours=30, **{**zeros, "pm2_5": 17.5})  # PM2.5 sub-index 50
    df.loc[df.index[-1], "nitrogen_dioxide"] = 560.0           # 1 h NO2 at 2x limit

    result = add_api(df)
    last = result.iloc[-1]

    assert last["api"] == 200
    assert last["dominant_pollutant"] == "nitrogen_dioxide"
    assert result.iloc[0]["api"] == 50


# ---------------------------------------------------------------- data quality


def test_duplicate_series_flags_locations_sharing_most_pollutants():
    a = cleaned_rows("kuala_lumpur", hours=5, pm2_5=20.0)
    b = cleaned_rows("puchong", hours=5, pm2_5=20.0)
    b["carbon_monoxide"] = 999.0  # one pollutant differs, as seen in real data

    result = find_duplicate_series(pd.concat([a, b]))

    assert len(result) == 1
    loc_a, loc_b, identical = result[0]
    assert (loc_a, loc_b) == ("kuala_lumpur", "puchong")
    assert "carbon_monoxide" not in identical
    assert len(identical) == len(POLLUTANTS) - 1


def test_duplicate_series_ignores_different_locations():
    a = cleaned_rows("kuala_lumpur", hours=5, pm2_5=20.0, pm10=30.0, ozone=40.0)
    b = cleaned_rows("johor_bahru", hours=5, pm2_5=21.0, pm10=31.0, ozone=41.0)

    assert find_duplicate_series(pd.concat([a, b])) == []
