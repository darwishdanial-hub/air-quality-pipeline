# Malaysia Air Quality Pipeline

![tests](https://github.com/<your-github-username>/air-quality-pipeline/actions/workflows/tests.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.12-blue)
![PostgreSQL](https://img.shields.io/badge/postgresql-16-336791)

An end-to-end data pipeline that collects hourly air quality data for 9 Malaysian
cities every day, cleans it, calculates an estimated **Air Pollutant Index (API / IPU)**,
loads it into **PostgreSQL** and presents it in a **Streamlit dashboard** with
pipeline health monitoring.

![Dashboard screenshot](docs/dashboard.png)

## What it does

- **Extracts** hourly PM2.5, PM10, O₃, NO₂, SO₂ and CO for 9 cities from the
  Open-Meteo Air Quality API, and stores each response untouched as a raw JSON landing layer.
- **Transforms** the data with pandas: removes forecast hours, invalid values and
  duplicates, converts time zones, and calculates an estimated API with its category
  and dominant pollutant.
- **Loads** into PostgreSQL (Docker) with an idempotent upsert, so re-runs never duplicate data.
- **Runs daily** through Windows Task Scheduler, with retries and logging.
- **Records every run** (status, rows, duration, errors) in an audit table shown on the dashboard.
- **Checks data quality**, warning when two locations return near-identical data.

## Architecture

```mermaid
flowchart LR
    SCHED["Windows Task Scheduler<br/>daily 08:00"] --> RUN["run_pipeline.ps1<br/>starts Docker, retries x3"]
    RUN --> PIPE

    subgraph PIPE["pipeline.py"]
        direction LR
        E["extract.py<br/>requests + retries"] --> T["transform.py<br/>pandas, API calc,<br/>data-quality check"] --> L["load.py<br/>SQLAlchemy upsert"]
    end

    API[("Open-Meteo<br/>Air Quality API")] --> E
    E --> RAW[("data/raw/<br/>JSON landing layer")]
    RAW --> T
    L --> DB[("PostgreSQL 16<br/>Docker")]
    PIPE -->|run status| DB
    DB --> DASH["Streamlit dashboard<br/>map, trends, pipeline health"]
```

## Tech stack

| Area | Tools |
|---|---|
| Language | Python 3.12 |
| Extraction | requests (retry with exponential backoff) |
| Transformation | pandas |
| Storage | PostgreSQL 16, SQLAlchemy, psycopg2 |
| Infrastructure | Docker, Docker Compose |
| Scheduling | Windows Task Scheduler (PowerShell) |
| Dashboard | Streamlit, Plotly |
| Testing / CI | pytest, Streamlit AppTest, GitHub Actions |

## Quick start (Windows)

Prerequisites: Python 3.12, Git and Docker Desktop.

```powershell
# 1. Clone and set up Python
git clone https://github.com/<your-github-username>/air-quality-pipeline.git
cd air-quality-pipeline
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 2. Configure the database: copy the template and set your own password
Copy-Item .env.example .env
notepad .env

# 3. Start PostgreSQL (the schema in sql/init.sql is created automatically)
docker compose up -d --wait

# 4. Run the pipeline once
.venv\Scripts\python.exe -m src.pipeline

# 5. Open the dashboard at http://localhost:8501
.venv\Scripts\python.exe -m streamlit run dashboard/app.py

# 6. Optional: schedule a daily run at 08:00 (no admin rights needed)
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1
```

On macOS or Linux, steps 1–5 work the same (use `.venv/bin/python`); schedule with cron instead of step 6:
`0 8 * * * cd /path/to/air-quality-pipeline && .venv/bin/python -m src.pipeline`

## Project structure

```
air-quality-pipeline/
├── src/
│   ├── extract.py        # Fetch API data, save raw JSON
│   ├── transform.py      # Clean data, calculate API, data-quality check
│   ├── load.py           # Upsert into PostgreSQL
│   └── pipeline.py       # Run all steps, record each run
├── sql/init.sql          # Tables, view and audit table
├── dashboard/app.py      # Streamlit dashboard
├── scripts/              # Scheduler run and registration scripts
├── tests/                # pytest unit and integration tests
├── docker-compose.yml
└── .github/workflows/    # CI
```

## Design decisions

| Decision | Why |
|---|---|
| **Raw JSON landing layer** | The transform can be re-run or fixed without calling the API again. |
| **Idempotent upsert** on `(location, measured_at_utc)` | Daily runs overlap; the primary key makes duplicates impossible and re-runs safe. |
| **Load in one transaction** | A failure never leaves a partial load. |
| **Store UTC, display Malaysia time** | Avoids time zone bugs; local time is a display column only. |
| **Fetch 2 days, keep complete hours only** | Every stored hour has a full 24-hour average behind it, so overlapping runs produce identical values. |
| **Run audit table** (`pipeline_runs`) | "Did last night's run work?" is one query, and it is shown on the dashboard. |
| **Graceful degradation** | One city failing is logged and skipped; the run fails only if every city fails. |
| **Secrets in `.env`** (git-ignored) | No credentials in code or history; `.env.example` documents the settings. |

## How the API is estimated

Malaysia's official API is published by the Department of Environment (DOE) from
ground stations. This project **estimates** a comparable index from modelled data:

1. Average each pollutant over its standard's period: 24 h for PM2.5 and PM10,
   8 h for O₃ and CO, 1 h for NO₂ and SO₂ (an average needs at least 75% of its hours).
2. Sub-index = average ÷ the Malaysian Ambient Air Quality Standard (2020) limit × 100.
3. API = the highest sub-index; categories follow DOE bands
   (0–50 Good, 51–100 Moderate, 101–200 Unhealthy, 201–300 Very Unhealthy, 300+ Hazardous).

| Pollutant | Period | Limit used (µg/m³) |
|---|---|---|
| PM2.5 | 24 h | 35 |
| PM10 | 24 h | 100 |
| O₃ | 8 h | 100 |
| CO | 8 h | 10,000 |
| NO₂ | 1 h | 280 |
| SO₂ | 1 h | 250 |

This is a normalised approximation, not DOE's official breakpoint method.

## Data caveats

- **Modelled, not measured.** Open-Meteo provides CAMS atmospheric model output, not
  readings from monitoring stations.
- **Coarse resolution (~45 km).** During validation, three Klang Valley towns returned
  identical values for 5 of 6 pollutants because they fall in the same model cell.
  They were replaced with cities spread across Malaysia, and the pipeline now warns
  automatically when this happens.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest -v
```

Unit tests cover extraction (with a mocked API), cleaning rules, the API calculation and
category boundaries, the data-quality check, database record conversion, and run
auditing on failure. They need no network or database. A dashboard integration test
renders the app with Streamlit AppTest when PostgreSQL is running and is skipped otherwise.

## Limitations and next steps

- **Orchestration:** move from Task Scheduler to Apache Airflow (or Dagster) for
  dependencies, backfills, alerting and a monitoring UI.
- **Cloud deployment:** run the pipeline and database on a server or managed service
  instead of a local PC.
- **Modelling layer:** add dbt models for daily and monthly aggregates with data tests.
- **Official data:** compare estimates against DOE station readings where available.
- **Alerting:** notify on failed runs or when a city crosses API 100.

## Data source

Air quality data: [Open-Meteo Air Quality API](https://open-meteo.com/en/docs/air-quality-api)
(CAMS, Copernicus Atmosphere Monitoring Service).
