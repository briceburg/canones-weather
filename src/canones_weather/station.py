"""Shared station identity and public feed contract."""

import json
import math
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

METADATA_PATH = Path(__file__).with_name("station.json")
ARCHIVE_INTERVAL = 300  # seconds
HOURLY_HISTORY_DAYS = 30
HISTORY_RETENTION_DAYS = 90
HISTORY_RETENTION_SECONDS = HISTORY_RETENTION_DAYS * 86400
HISTORY_FILES = {cadence: f"history/{cadence}.json" for cadence in ("daily", "hourly", "recent")}


def load_station():
    station = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    for key in ("id", "name", "timezone"):
        if not isinstance(station.get(key), str) or not station[key].strip():
            raise ValueError(f"Station metadata requires a nonempty {key}")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", station["id"]):
        raise ValueError("Station ID must be a lowercase identifier, independent of its display name")
    ZoneInfo(station["timezone"])
    for key, low, high in (
        ("latitude", -90, 90),
        ("longitude", -180, 180),
        ("ground_elevation_m", -500, 9000),
        ("barometer_height_m", 0, float("inf")),
        ("anemometer_height_m", 0, float("inf")),
    ):
        value = station.get(key)
        if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
            raise ValueError(f"Invalid station {key}")
    return station


def station_identity(station):
    """Only expose the version-1 identity fields in feeds and browser settings."""
    return {key: station[key] for key in ("id", "name", "timezone")}


def instant(value):
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            return parsed
    raise ValueError("Station timestamps must include a time zone")


def validate_live_feed(documents, *, check_watermarks=True):
    for path, data in documents.items():
        if not isinstance(data, dict) or data.get("kind") != "live" or data.get("schema_version") != 1:
            raise ValueError(f"{path} must contain version-1 live station data")
    current = documents["current.json"]
    station_id = load_station()["id"]
    deployment = current.get("deployment") or {}
    if (current.get("station") or {}).get("id") != station_id or not deployment.get("dataset_id"):
        raise ValueError("Current observations need the configured station and a dataset ID")
    phase = deployment.get("phase")
    if phase not in ("pilot", "production"):
        raise ValueError("Unknown deployment phase")
    if (current.get("outdoor") or {}).get("verified") is not (phase == "production") or (
        phase == "pilot" and not deployment.get("notice")
    ):
        raise ValueError("Observation provenance does not match the deployment phase")

    observed_at = instant(current.get("observed_at"))
    archive_start = instant(documents[HISTORY_FILES["recent"]].get("record_started_at"))
    if archive_start > observed_at:
        raise ValueError("Current observation predates the archive")
    for cadence, path in HISTORY_FILES.items():
        tier = documents[path]
        if tier.get("station_id") != station_id or tier.get("deployment") != deployment:
            raise ValueError(f"{path} does not match the current station or dataset")
        if tier.get("cadence") != cadence or not isinstance(tier.get("rows"), list):
            raise ValueError(f"{path} does not match its cadence")
        through = instant(tier.get("through"))
        if instant(tier.get("record_started_at")) != archive_start or (tier["rows"] and through < archive_start):
            raise ValueError(f"{path} does not match the archive start")
        if check_watermarks and (through > observed_at or (cadence == "recent" and through != observed_at)):
            raise ValueError(f"{path} does not match the current observation interval")
    return deployment


def archive_generation_start(manager):
    """The first live record identifies a collector even after SD backfill."""
    if "canones_recovery" not in manager.connection.tables():
        return manager.firstGoodStamp()
    row = manager.getSql(
        "SELECT dateTime FROM archive WHERE dateTime NOT IN (SELECT dateTime FROM canones_recovery) "
        "ORDER BY dateTime LIMIT 1"
    )
    return row[0] if row else None
