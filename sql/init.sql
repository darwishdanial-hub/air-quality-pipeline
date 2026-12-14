-- Schema for the Malaysia air quality pipeline.
-- Run automatically by the Postgres container on its first start.

-- One row per location per hour. The primary key is the natural key of the data:
-- it makes duplicates impossible and lets the loader upsert (idempotent re-runs).
CREATE TABLE IF NOT EXISTS air_quality_hourly (
    location            TEXT             NOT NULL,
    measured_at_utc     TIMESTAMPTZ      NOT NULL,
    measured_at_myt     TIMESTAMP        NOT NULL,  -- Malaysia local time (UTC+8)
    pm10                DOUBLE PRECISION,           -- all concentrations in µg/m³
    pm2_5               DOUBLE PRECISION,
    ozone               DOUBLE PRECISION,
    nitrogen_dioxide    DOUBLE PRECISION,
    sulphur_dioxide     DOUBLE PRECISION,
    carbon_monoxide     DOUBLE PRECISION,
    api                 INTEGER CHECK (api >= 0),   -- estimated Air Pollutant Index
    api_category        TEXT,
    dominant_pollutant  TEXT,
    extracted_at        TIMESTAMPTZ      NOT NULL,
    loaded_at           TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (location, measured_at_utc)
);

CREATE INDEX IF NOT EXISTS idx_air_quality_hourly_time
    ON air_quality_hourly (measured_at_utc);

-- Latest reading per location, for the dashboard
CREATE OR REPLACE VIEW v_latest_api AS
SELECT DISTINCT ON (location)
    location, measured_at_myt, api, api_category, dominant_pollutant, pm2_5, pm10
FROM air_quality_hourly
ORDER BY location, measured_at_utc DESC;

-- One row per pipeline run: when it ran, whether it worked, how much it loaded
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id         SERIAL       PRIMARY KEY,
    started_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    finished_at    TIMESTAMPTZ,
    status         TEXT         NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    rows_loaded    INTEGER,
    error_message  TEXT
);
