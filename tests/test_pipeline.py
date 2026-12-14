import pandas as pd
import pytest

import src.pipeline as pipeline


@pytest.fixture
def recorded_runs(monkeypatch):
    """Replace database access with an in-memory log of finish_run calls."""
    calls = []
    monkeypatch.setattr(pipeline, "get_engine", lambda: object())
    monkeypatch.setattr(pipeline, "start_run", lambda engine: 1)
    monkeypatch.setattr(
        pipeline,
        "finish_run",
        lambda engine, run_id, status, rows, error: calls.append((status, rows, error)),
    )
    return calls


def test_successful_run_is_recorded(monkeypatch, recorded_runs):
    monkeypatch.setattr(pipeline, "extract", lambda: ["raw.json"])
    monkeypatch.setattr(pipeline, "transform", lambda paths: pd.DataFrame({"a": [1, 2]}))
    monkeypatch.setattr(pipeline, "load", lambda df, engine: len(df))

    assert pipeline.run() == 2
    assert recorded_runs == [("success", 2, None)]


def test_failed_run_is_recorded_and_error_is_raised(monkeypatch, recorded_runs):
    def broken_extract():
        raise RuntimeError("API unreachable")

    monkeypatch.setattr(pipeline, "extract", broken_extract)

    with pytest.raises(RuntimeError, match="API unreachable"):
        pipeline.run()

    assert recorded_runs == [("failed", None, "API unreachable")]
