import numpy as np
import pandas as pd

from src.load import to_records


def test_to_records_turns_missing_values_into_none():
    df = pd.DataFrame(
        {
            "pm2_5": [np.nan, 12.5],
            "api": pd.array([pd.NA, 70], dtype="Int64"),
            "api_category": [None, "Moderate"],
        }
    )

    records = to_records(df)

    assert records[0] == {"pm2_5": None, "api": None, "api_category": None}
    assert records[1] == {"pm2_5": 12.5, "api": 70, "api_category": "Moderate"}


def test_to_records_returns_plain_python_numbers():
    # psycopg2 cannot store numpy scalar types such as numpy.int64
    df = pd.DataFrame({"api": pd.array([70], dtype="Int64"), "pm10": np.array([1.5])})

    record = to_records(df)[0]

    assert type(record["api"]) is int
    assert type(record["pm10"]) is float
