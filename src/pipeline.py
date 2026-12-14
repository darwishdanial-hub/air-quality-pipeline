"""Run the full pipeline: extract -> transform -> load, and record the run.

Usage:  python -m src.pipeline
Exits with code 1 on failure so a scheduler can detect it.
"""

import logging
import sys
from pathlib import Path

from sqlalchemy import Engine, text

from src.extract import extract
from src.load import get_engine, load
from src.transform import transform

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
logger = logging.getLogger("pipeline")


def setup_logging() -> None:
    """Log to the console and to logs/pipeline.log."""
    LOG_DIR.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(LOG_DIR / "pipeline.log", encoding="utf-8"),
        ],
    )


def start_run(engine: Engine) -> int:
    with engine.begin() as conn:
        return conn.execute(
            text("INSERT INTO pipeline_runs (status) VALUES ('running') RETURNING run_id")
        ).scalar_one()


def finish_run(engine: Engine, run_id: int, status: str, rows: int | None, error: str | None) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE pipeline_runs SET finished_at = now(), status = :status, "
                "rows_loaded = :rows, error_message = :error WHERE run_id = :run_id"
            ),
            {"status": status, "rows": rows, "error": error, "run_id": run_id},
        )


def run() -> int:
    """Run the pipeline once. Returns the number of rows loaded."""
    engine = get_engine()
    run_id = start_run(engine)
    logger.info("Pipeline run %d started", run_id)

    try:
        raw_files = extract()
        df = transform(raw_files)
        rows = load(df, engine)
    except Exception as exc:
        finish_run(engine, run_id, "failed", None, str(exc)[:1000])
        logger.exception("Pipeline run %d failed", run_id)
        raise

    finish_run(engine, run_id, "success", rows, None)
    logger.info("Pipeline run %d succeeded: %d rows", run_id, rows)
    return rows


if __name__ == "__main__":
    setup_logging()
    try:
        run()
    except Exception:
        sys.exit(1)
