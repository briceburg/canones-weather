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


PRESSURE_FIELDS = (
    ("station_pressure_hpa", "pressure", "avg", "mbar"),
    ("sea_level_pressure_hpa", "barometer", "avg", "mbar"),
    ("altimeter_hpa", "altimeter", "avg", "mbar"),
)
HISTORY_FIELDS = (
    *PRESSURE_FIELDS,
    ("temperature_c", "outTemp", "avg", "degree_C"),
    ("garage_temperature_c", "extraTemp1", "avg", "degree_C"),
    ("humidity_pct", "outHumidity", "avg", "percent"),
    ("wind_speed_m_s", "windSpeed", "avg", "meter_per_second"),
    ("wind_gust_m_s", "windGust", "max", "meter_per_second"),
    ("rain_mm", "rain", "sum", "mm"),
    ("solar_w_m2", "radiation", "avg", "watt_per_meter_squared"),
)
SUMMARY_FIELDS = HISTORY_FIELDS + (
    ("temperature_min_c", "outTemp", "min", "degree_C"),
    ("temperature_max_c", "outTemp", "max", "degree_C"),
    ("garage_temperature_min_c", "extraTemp1", "min", "degree_C"),
    ("garage_temperature_max_c", "extraTemp1", "max", "degree_C"),
)


def validate_rows(rows, *, summary=False):
    fields = SUMMARY_FIELDS if summary else HISTORY_FIELDS
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Expected a history row")
        for field, *_ in fields:
            value = row.get(field, ...)
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError(f"Missing or invalid {field} at {row.get('at')}")


def load_station():
    station = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    for key in ("id", "name", "timezone"):
        if not isinstance(station.get(key), str) or not station[key].strip():
            raise ValueError(f"Station metadata requires a nonempty {key}")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", station["id"]):
        raise ValueError("Station ID must be a lowercase identifier, independent of its display name")
    ZoneInfo(station["timezone"])
    interval = station.get("publish_interval_minutes")
    if type(interval) is not int or interval not in (5, 10, 15, 20, 30, 60):
        raise ValueError("publish_interval_minutes must be 5, 10, 15, 20, 30 or 60")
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


def feed_stale_minutes(station):
    """Allow two extra archive intervals for publication and browser refresh."""
    return station["publish_interval_minutes"] + 2 * ARCHIVE_INTERVAL // 60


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
        validate_rows(tier["rows"], summary=cadence != "recent")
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
