"""Shared station identity and public feed contract."""

import json
import math
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

METADATA_PATH = Path(__file__).with_name("station.json")
SCHEMA_VERSION = 2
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
    """Only expose the public identity fields in feeds and browser settings."""
    return {key: station[key] for key in ("id", "name", "timezone")}


def instant(value):
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            return parsed
    raise ValueError("Station timestamps must include a time zone")


def validate_live_feed(documents, *, check_watermarks=True):
    for path, data in documents.items():
        if not isinstance(data, dict) or data.get("kind") != "live" or data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"{path} must contain current-schema live station data")
    current = documents["current.json"]
    station_id = load_station()["id"]
    if current["station"]["id"] != station_id:
        raise ValueError("Unexpected station")
    verified = current["verified"]
    if type(verified) is not bool:
        raise ValueError("Invalid observation provenance")
    generation = current["generation_started_at"]
    observed_at = instant(current["observed_at"])
    archive_start = instant(current["record_started_at"])
    if not archive_start <= instant(generation) <= observed_at:
        raise ValueError("Collector start must fall within the observation record")
    for cadence, path in HISTORY_FILES.items():
        tier = documents[path]
        if (
            tier.get("station_id") != station_id
            or tier.get("verified") is not verified
            or tier.get("generation_started_at") != generation
        ):
            raise ValueError(f"{path} does not match the current station or dataset")
        if tier.get("cadence") != cadence or not isinstance(tier.get("rows"), list):
            raise ValueError(f"{path} does not match its cadence")
        through = instant(tier.get("through"))
        if instant(tier.get("record_started_at")) != archive_start or (tier["rows"] and through < archive_start):
            raise ValueError(f"{path} does not match the archive start")
        if check_watermarks and (through > observed_at or (cadence == "recent" and through != observed_at)):
            raise ValueError(f"{path} does not match the current observation interval")


def archive_generation_start(manager):
    """The first live record identifies a collector even after SD backfill."""
    if "canones_recovery" not in manager.connection.tables():
        return manager.firstGoodStamp()
    row = manager.getSql(
        "SELECT dateTime FROM archive WHERE dateTime NOT IN (SELECT dateTime FROM canones_recovery) "
        "ORDER BY dateTime LIMIT 1"
    )
    return row[0] if row else None
