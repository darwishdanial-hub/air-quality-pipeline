import json
import logging
from datetime import datetime
from pathlib import Path

import requests

URL = URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"

LOCATIONS = {
    "puchong": (3.0319, 101.6169)
    "kuala lumpur": (3.1390, 101.6869)
    "shah_alam": (3.0738, 101.5183)
    "johor_bharu"
}