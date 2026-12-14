import json
from datetime import datetime, timezone

import pytest
import requests

import src.extract as extract_module
from src.transform import read_raw_file

RUN_TS = datetime(2026, 12, 14, 8, 30, 0, tzinfo=timezone.utc)
PAYLOAD = {"hourly": {"time": ["2026-12-14T07:00", "2026-12-14T08:00"], "pm2_5": [10.0, 12.0]}}


def test_save_raw_writes_dated_file_with_metadata(tmp_path):
    path = extract_module.save_raw(PAYLOAD, "ipoh", RUN_TS, raw_dir=tmp_path)

    assert path == tmp_path / "2026-12-14" / "ipoh_083000.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["location"] == "ipoh"
    assert record["extracted_at"] == RUN_TS.isoformat()
    assert record["payload"] == PAYLOAD


def test_saved_raw_file_can_be_read_by_transform(tmp_path):
    path = extract_module.save_raw(PAYLOAD, "ipoh", RUN_TS, raw_dir=tmp_path)

    df = read_raw_file(path)

    assert len(df) == 2
    assert set(df["location"]) == {"ipoh"}
    assert df["pm2_5"].tolist() == [10.0, 12.0]


def test_extract_skips_a_failing_location(tmp_path, monkeypatch):
    monkeypatch.setattr(extract_module, "LOCATIONS", {"ipoh": (4.6, 101.1), "melaka": (2.2, 102.3)})

    def fake_fetch(session, lat, lon, past_days):
        if lat == 4.6:
            raise requests.ConnectionError("network down")
        return PAYLOAD

    monkeypatch.setattr(extract_module, "fetch_location", fake_fetch)

    saved = extract_module.extract(raw_dir=tmp_path)

    assert [p.name.split("_")[0] for p in saved] == ["melaka"]


def test_extract_fails_when_every_location_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(extract_module, "LOCATIONS", {"ipoh": (4.6, 101.1)})

    def always_fail(session, lat, lon, past_days):
        raise requests.Timeout("too slow")

    monkeypatch.setattr(extract_module, "fetch_location", always_fail)

    with pytest.raises(RuntimeError, match="every location"):
        extract_module.extract(raw_dir=tmp_path)
