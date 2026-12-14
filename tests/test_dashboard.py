"""Integration test: renders the dashboard against the real database.

Skipped automatically when Postgres is not reachable (for example in CI).
"""

from pathlib import Path

import pytest
from sqlalchemy import text

APP_PATH = Path(__file__).resolve().parent.parent / "dashboard" / "app.py"


def database_available() -> bool:
    try:
        from src.load import get_engine

        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1 FROM air_quality_hourly LIMIT 1"))
        return True
    except Exception:
        return False


@pytest.mark.integration
@pytest.mark.skipif(not database_available(), reason="Postgres not reachable")
def test_dashboard_renders_without_errors():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP_PATH, default_timeout=60).run()

    assert not at.exception
    assert not at.error
    assert [s.value for s in at.subheader] == [
        "Current API by city",
        "API trend by city",
        "Pipeline health",
    ]
