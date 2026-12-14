"""Load step: upsert transformed rows into PostgreSQL.

Connection settings come from environment variables (see .env.example), so no
password is ever written in the code.
"""

import logging
import os

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import Engine, MetaData, Table, create_engine, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import URL

logger = logging.getLogger(__name__)

TABLE_NAME = "air_quality_hourly"
KEY_COLUMNS = ["location", "measured_at_utc"]
CHUNK_SIZE = 1000


def get_engine() -> Engine:
    """Build a SQLAlchemy engine from POSTGRES_* environment variables (.env)."""
    load_dotenv()
    url = URL.create(
        "postgresql+psycopg2",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5433")),
        database=os.environ["POSTGRES_DB"],
    )
    return create_engine(url, pool_pre_ping=True)


def _to_python(value):
    """Turn pandas/numpy values into plain Python values the database driver accepts."""
    if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return None
    if isinstance(value, np.generic):
        return value.item()
    return value


def to_records(df: pd.DataFrame) -> list[dict]:
    """Convert a DataFrame to a list of dicts with NaN/NA replaced by None."""
    return [
        {col: _to_python(val) for col, val in row.items()}
        for row in df.to_dict(orient="records")
    ]


def load(df: pd.DataFrame, engine: Engine) -> int:
    """Insert rows, updating existing (location, hour) rows. Returns rows written.

    The whole load runs in one transaction: either every row is written or none is.
    """
    if df.empty:
        logger.warning("Nothing to load.")
        return 0

    table = Table(TABLE_NAME, MetaData(), autoload_with=engine)
    records = to_records(df)
    update_cols = [c for c in df.columns if c not in KEY_COLUMNS]

    with engine.begin() as conn:
        for start in range(0, len(records), CHUNK_SIZE):
            chunk = records[start : start + CHUNK_SIZE]
            stmt = insert(table).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=KEY_COLUMNS,
                set_={**{c: stmt.excluded[c] for c in update_cols}, "loaded_at": func.now()},
            )
            conn.execute(stmt)

    logger.info("Loaded %d rows into %s", len(records), TABLE_NAME)
    return len(records)
