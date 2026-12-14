"""Extract step: fetch hourly air quality data from Open-Meteo and save it raw.

Each run writes one untouched JSON file per location to data/raw/, so the
transform step can be re-run later without calling the API again.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"

# (latitude, longitude) for each monitored location.
# Outside Europe the source model (CAMS global) has ~0.4° (~45 km) resolution, so
# locations are kept far enough apart to land in different model cells: nearby
# towns (e.g. Puchong and Shah Alam vs Kuala Lumpur) returned identical data.
LOCATIONS = {
    "kuala_lumpur": (3.1390, 101.6869),
    "johor_bahru": (1.4927, 103.7414),
    "george_town": (5.4141, 100.3288),
    "ipoh": (4.5975, 101.0901),
    "kuantan": (3.8077, 103.3260),
    "melaka": (2.1896, 102.2501),
    "kota_bharu": (6.1254, 102.2381),
    "kuching": (1.5535, 110.3593),
    "kota_kinabalu": (5.9804, 116.0735),
}

# Pollutants used by Malaysia's Air Pollutant Index (all in µg/m³ from Open-Meteo)
POLLUTANTS = [
    "pm10",
    "pm2_5",
    "ozone",
    "nitrogen_dioxide",
    "sulphur_dioxide",
    "carbon_monoxide",
]

REQUEST_TIMEOUT_SECONDS = 30


def build_session() -> requests.Session:
    """Create an HTTP session that retries temporary failures with backoff."""
    retry = Retry(
        total=3,
        backoff_factor=2,  # waits 2s, 4s, 8s between attempts
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def fetch_location(
    session: requests.Session, latitude: float, longitude: float, past_days: int = 2
) -> dict:
    """Fetch hourly pollutant readings for one coordinate. Times are in UTC."""
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": ",".join(POLLUTANTS),
        "timezone": "GMT",
        "past_days": past_days,
        "forecast_days": 1,
    }
    response = session.get(URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


def save_raw(payload: dict, location: str, run_ts: datetime, raw_dir: Path = RAW_DIR) -> Path:
    """Write one API response to data/raw/<YYYY-MM-DD>/<location>_<HHMMSS>.json."""
    out_dir = raw_dir / run_ts.strftime("%Y-%m-%d")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{location}_{run_ts.strftime('%H%M%S')}.json"

    record = {
        "location": location,
        "extracted_at": run_ts.isoformat(),
        "source": URL,
        "payload": payload,
    }
    out_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return out_path


def extract(past_days: int = 2, raw_dir: Path = RAW_DIR) -> list[Path]:
    """Fetch every location and save the raw responses. Returns the saved file paths.

    Two past days are fetched so the transform step has a full 24 hours of
    history for the rolling averages behind each hour it keeps.
    One failing location is logged and skipped so the others still load.
    """
    run_ts = datetime.now(timezone.utc)
    session = build_session()
    saved: list[Path] = []

    for location, (lat, lon) in LOCATIONS.items():
        try:
            payload = fetch_location(session, lat, lon, past_days=past_days)
        except requests.RequestException as exc:
            logger.error("Failed to fetch %s: %s", location, exc)
            continue

        path = save_raw(payload, location, run_ts, raw_dir)
        hours = len(payload.get("hourly", {}).get("time", []))
        logger.info("Saved %s (%d hourly rows) -> %s", location, hours, path)
        saved.append(path)

    if not saved:
        raise RuntimeError("Extract failed for every location; nothing was saved.")

    logger.info("Extract finished: %d/%d locations", len(saved), len(LOCATIONS))
    return saved


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    extract()
