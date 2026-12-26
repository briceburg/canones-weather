"""Recover missing archive intervals from the GW3000 SD card."""

import argparse
import csv
import fcntl
import hashlib
import io
import json
import logging
import math
import os
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from zoneinfo import ZoneInfo

import weedb
import weewx
import weewx.manager
import weewx.units
from configobj import ConfigObj

from canones_weather.station import (
    ARCHIVE_INTERVAL,
    HISTORY_RETENTION_SECONDS,
    SCHEMA_VERSION,
    archive_generation_start,
    instant,
    load_station,
)

log = logging.getLogger(__name__)
FILE_NAME = re.compile(r"\d{6}(?:Allsensors_)?[A-Z]\.csv")
MAX_BYTES = 16_000_000
MAX_ALIGNMENT_SECONDS = 120
UPPER_LIMITS = {"outHumidity": 100, "extraHumid1": 100, "windDir": 360}
FIELDS = {
    "Outdoor Temperature": "outTemp",
    "Outdoor Humidity": "outHumidity",
    "Wind": "windSpeed",
    "Gust": "windGust",
    "Wind Direction": "windDir",
    "Solar Rad": "radiation",
}
GARAGE_FIELDS = {"CH1 Temperature": "extraTemp1", "CH1 Humidity": "extraHumid1"}
UNITS = {
    "°C": "degree_C",
    "℃": "degree_C",
    "°F": "degree_F",
    "℉": "degree_F",
    "%": "percent",
    "mph": "mile_per_hour",
    "m/s": "meter_per_second",
    "km/h": "km_per_hour",
    "knots": "knot",
    "deg": "degree_compass",
    "W/m2": "watt_per_meter_squared",
}


def sd_records(name, body, zone, missing, *, off_grid_minutes=None):
    """Convert SD samples close to a missing archive interval."""
    auxiliary = "Allsensors_" in name
    fields = GARAGE_FIELDS if auxiliary else FIELDS
    required = {"extraTemp1"} if auxiliary else set(FIELDS.values())
    reader = csv.DictReader(io.StringIO(body.decode("utf-8-sig")), strict=True)
    columns = {}
    for header in reader.fieldnames or []:
        if not auxiliary and header == "UV-Index":
            if "UV" in columns:
                raise ValueError("Ambiguous SD UV column")
            columns["UV"] = (header, "uv_index", "uv_index", "group_uv")
        match = re.fullmatch(r"(.+)\(([^()]*)\)", header)
        if match and match[1] in fields:
            field, unit = fields[match[1]], match[2]
            if field in columns or unit not in UNITS:
                raise ValueError(f"Ambiguous or unsupported SD column: {header}")
            target, group = weewx.units.getStandardUnitType(weewx.METRICWX, field)
            columns[field] = (header, UNITS[unit], target, group)
    if not {"Time", "Timestamp"}.issubset(reader.fieldnames or []) or not required.issubset(columns):
        raise ValueError("SD file lacks required sensor columns")
    for raw in reader:
        # The gateway can be appending the final CSV line during a download.
        if None in raw or any(value is None for value in raw.values()):
            raise ValueError("Incomplete SD CSV row; retry a complete download")
        epoch = int(raw["Timestamp"])
        stamp = (epoch + ARCHIVE_INTERVAL // 2) // ARCHIVE_INTERVAL * ARCHIVE_INTERVAL
        candidate = stamp in missing and abs(epoch - stamp) <= MAX_ALIGNMENT_SECONDS
        phase = epoch % ARCHIVE_INTERVAL // 60
        if not candidate and (not phase or off_grid_minutes is None):
            continue
        try:
            local = datetime.fromtimestamp(epoch, zone)
        except (OverflowError, OSError, ValueError):
            continue
        if local.strftime("%Y-%m-%d %H:%M") != raw["Time"]:
            continue
        matches_month = local.strftime("%Y%m") == name[:6]
        # Count timestamp-consistent primary rows, including rows eligible for recovery.
        if matches_month and phase and off_grid_minutes is not None:
            off_grid_minutes[phase] += 1
        if not candidate:
            continue
        if not matches_month:
            raise ValueError("SD record date does not match its file month")
        values = {}
        for field, (header, unit, target, group) in columns.items():
            if raw[header] in ("", "--", "---"):
                continue
            try:
                value = weewx.units.convert((float(raw[header]), unit, group), target)[0]
            except KeyError as error:
                raise ValueError(f"Unsupported units in {header}") from error
            if (
                not math.isfinite(value)
                or (field not in ("outTemp", "extraTemp1") and value < 0)
                or value > UPPER_LIMITS.get(field, math.inf)
            ):
                raise ValueError(f"Invalid SD observation in {header}")
            values[field] = value
        if values:
            yield {
                "dateTime": stamp,
                "usUnits": weewx.METRICWX,
                "interval": ARCHIVE_INTERVAL // 60,
                "_source_file": name,
                "_logged_at": epoch,
                **values,
            }


def missing_intervals(query, first, last, now, *, mask=None):
    """Find holes within existing station history and away from the live boundary."""
    if first is None:
        return set()
    start = max(first + 1, last - HISTORY_RETENTION_SECONDS)
    stop = min(last - ARCHIVE_INTERVAL, int(now // ARCHIVE_INTERVAL) * ARCHIVE_INTERVAL - 2 * ARCHIVE_INTERVAL)
    start = (start + ARCHIVE_INTERVAL - 1) // ARCHIVE_INTERVAL * ARCHIVE_INTERVAL
    if mask is not None:
        begin, end = mask
        if not start <= begin <= end <= stop:
            raise ValueError("Simulated gap must fit inside the closed 90-day recovery window")
        return set(range(begin, end + 1, ARCHIVE_INTERVAL))
    existing = {row[0] for row in query("SELECT dateTime FROM archive WHERE dateTime BETWEEN ? AND ?", (start, stop))}
    return set(range(start, stop + 1, ARCHIVE_INTERVAL)) - existing


def plan_recovery(snapshots):
    candidates = {}
    for records in snapshots:
        for record in records:
            stamp = record["dateTime"]
            candidates[stamp] = None if stamp in candidates else record
    return [record for _, record in sorted(candidates.items()) if record is not None]


class RecoveryManager(weewx.manager.DaySummaryManager):
    """Insert a recovered row and its provenance in the same SQLite transaction."""

    def _set_day_summary(self, day_accum, lastUpdate, cursor, key_set=None):
        # Historical inserts must not move the live summary watermark backwards.
        return super()._set_day_summary(day_accum, None, cursor, key_set)

    def _addSingleRecord(self, record, cursor, log_success=True, log_failure=True, update=False):
        if update:
            raise ValueError("Recovery cannot overwrite observations")
        source, logged_at = record["_source_file"], record["_logged_at"]
        garage_source = record.get("_garage_source")
        record = {key: value for key, value in record.items() if not key.startswith("_")}
        cursor.execute("SAVEPOINT sd_record")
        try:
            super()._addSingleRecord(record, cursor, log_success, log_failure, update=False)
            cursor.execute(
                "INSERT INTO canones_recovery (dateTime, logged_at, source_file) VALUES (?, ?, ?)",
                (record["dateTime"], logged_at, source),
            )
            if garage_source:
                cursor.execute(
                    "INSERT INTO canones_recovery_garage (dateTime, logged_at, source_file) VALUES (?, ?, ?)",
                    (record["dateTime"], *garage_source),
                )
        except Exception:
            cursor.execute("ROLLBACK TO sd_record")
            raise
        finally:
            cursor.execute("RELEASE sd_record")


def apply_recovery(manager, records):
    if not records:
        return 0
    with weedb.Transaction(manager.connection) as cursor:
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS canones_recovery "
            "(dateTime INTEGER PRIMARY KEY, logged_at INTEGER NOT NULL, source_file TEXT NOT NULL)"
        )
        if any("_garage_source" in record for record in records):
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS canones_recovery_garage "
                "(dateTime INTEGER PRIMARY KEY, logged_at INTEGER NOT NULL, source_file TEXT NOT NULL)"
            )
    return manager.addRecord(records, log_success=False, update=False)


def download(url):
    request = Request(url, headers={"User-Agent": "canones-weather/0.1 (SD recovery)"})
    with build_opener(ProxyHandler({})).open(request, timeout=10) as response:
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("SD response exceeds the download limit")
    return body


def run(config, *, dry_run=False):
    """Run independently of the collector; the next normal export publishes recovery."""
    if config["DataBindings"]["wx_binding"]["manager"] != "weewx.manager.DaySummaryManager":
        raise ValueError("SD recovery requires the WeeWX daily-summary archive")
    manager_dict = weewx.manager.get_manager_dict_from_config(config, "wx_binding")
    database = manager_dict["database_dict"]
    if database["driver"] != "weedb.sqlite" or manager_dict["table_name"] != "archive":
        raise ValueError("SD recovery requires the WeeWX SQLite archive")
    host = config["EcowittHttp"]["ip_address"]
    address = urlsplit(f"//{host}")
    if not address.hostname or address.username is not None or address.netloc != host:
        raise ValueError("Explicit gateway host configuration is required")
    station = load_station()
    zone = ZoneInfo(station["timezone"])
    os.environ["TZ"] = zone.key
    time.tzset()
    cache = Path(config["WEEWX_ROOT"]) / "recovery"
    cache.mkdir(mode=0o750, parents=True, exist_ok=True)
    current = json.loads((Path(config["CanonesJSON"]["output_root"]) / "current.json").read_text())
    if (
        current.get("kind") != "live"
        or current.get("station", {}).get("id") != station["id"]
        or current.get("schema_version") != SCHEMA_VERSION
        or current.get("verified") is not False
    ):
        raise ValueError("Automatic SD recovery is limited to the unverified dataset")
    with (cache / "lock").open("w") as lock, RecoveryManager.open(database) as manager:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        generation_start = archive_generation_start(manager)
        generation = current["generation_started_at"]
        if generation_start is None or instant(generation).timestamp() != generation_start:
            raise ValueError("Recovery archive does not match the published dataset")
        first = manager.first_timestamp
        boundary_path = config["CanonesJSON"].get("recovery_boundary")
        if boundary_path:
            try:
                boundary = json.loads(Path(boundary_path).read_text())
            except FileNotFoundError:
                boundary = {}
            if boundary and boundary["generation_started_at"] == generation:
                first = min(first, int(instant(boundary["previous_at"]).timestamp()))
        now = time.time()
        missing = missing_intervals(manager.genSql, first, manager.last_timestamp, now)
        # Only a clean scan with no candidates can defer the same old gaps until tomorrow UTC.
        receipt = cache / "checked-gaps"
        digest = None
        if missing and not dry_run and max(missing) <= now - 3600:
            identity = [host, generation, int(now // 86400), sorted(missing)]
            digest = hashlib.sha256(json.dumps(identity).encode()).digest()
        deferred = digest is not None and receipt.exists() and receipt.read_bytes() == digest

        def read_file(name):
            base = f"http://{host}" if name == "get_sdmmc_info" else f"http://{address.hostname}:81"
            return download(f"{base}/{name}")

        pending = set() if deferred else missing
        records, failures, off_grid_minutes = read_candidates(read_file, pending, zone, cache=cache)
        inserted = 0 if dry_run else apply_recovery(manager, records)
        if digest and not (deferred or records or failures):
            receipt.write_bytes(digest)
        return {
            "missing": len(missing),
            "deferred": deferred,
            "candidates": len(records),
            "inserted": inserted,
            "failed_files": failures,
            "sd_rows_by_off_grid_minute": dict(sorted(off_grid_minutes.items())),
            "dry_run": dry_run,
        }


def sd_inventory(read_file):
    info = json.loads(read_file("get_sdmmc_info"))
    if info.get("sd_status") != "normal" or int(info["info"]["Interval"]) != ARCHIVE_INTERVAL // 60:
        raise ValueError("A healthy SD card with five-minute logging is required")
    return [
        item["name"]
        for item in info.get("file_list", [])
        if item.get("type") == "file" and FILE_NAME.fullmatch(item.get("name", ""))
    ]


def read_candidates(read_file, missing, zone, *, cache=None):
    if not missing:
        return [], [], Counter()
    months = {
        datetime.fromtimestamp(stamp + offset, zone).strftime("%Y%m")
        for stamp in missing
        for offset in (-MAX_ALIGNMENT_SECONDS, MAX_ALIGNMENT_SECONDS)
    }
    snapshots, failures = {}, []
    off_grid_minutes = Counter()
    downloaded = Counter()
    for name in sd_inventory(read_file):
        if name[:6] not in months:
            continue
        try:
            body = read_file(name)
            downloaded[name[:6]] += len(body)
            if downloaded[name[:6]] > MAX_BYTES:
                raise ValueError("SD recovery month exceeds the download limit")
            if not body.endswith(b"\n"):
                raise ValueError("Incomplete SD CSV download")
            # The first header/data lines identify one append-only log generation.
            prefix = b"\n".join(body.splitlines()[:2])
            cache_name = name[:-4] + "-" + hashlib.sha256(prefix).hexdigest()[:16] + ".csv"
            cached = cache / cache_name if cache is not None else None
            previous = cached.read_bytes() if cached is not None and cached.exists() else b""
            if not body.startswith(previous):
                raise ValueError("Previously validated SD history was rewritten or truncated")
            file_phases = Counter()
            parsed = list(
                sd_records(
                    cache_name, body, zone, missing, off_grid_minutes=None if "Allsensors_" in name else file_phases
                )
            )
            if cached is not None and body != previous:
                temporary = cached.with_suffix(".tmp")
                temporary.write_bytes(body)
                temporary.replace(cached)
            snapshots[name] = parsed
            off_grid_minutes.update(file_phases)
        except (OSError, ValueError, csv.Error) as error:
            log.error("SD file %s could not be validated: %s", name, error)
            failures.append(name)
    failed_primary = {name[:6] for name in failures if "Allsensors_" not in name}
    failed_auxiliary = {name[:6] for name in failures if "Allsensors_" in name}
    primary, auxiliary = [], []
    for name, rows in snapshots.items():
        if "Allsensors_" in name:
            if name[:6] not in failed_auxiliary:
                auxiliary.append(rows)
        elif name[:6] not in failed_primary:
            primary.append(rows)
    records = plan_recovery(primary)
    garage_by_stamp = {row["dateTime"]: row for row in plan_recovery(auxiliary)}
    for record in records:
        garage = garage_by_stamp.get(record["dateTime"])
        # Join the two gateway logs before treating them as one archive sample.
        if garage and garage["_logged_at"] // 60 == record["_logged_at"] // 60:
            record.update({field: garage[field] for field in GARAGE_FIELDS.values() if field in garage})
            record["_garage_source"] = (garage["_logged_at"], garage["_source_file"])
    return records, failures, off_grid_minutes


def rain_audit(read_file, connection, zone, window):
    """Compare a closed archive window with bounds from original SD sample times."""
    start, end = window
    if not 0 < end - start <= HISTORY_RETENTION_SECONDS:
        raise ValueError("Rain audit requires an increasing window of at most 90 days")
    first, last = start - ARCHIVE_INTERVAL, end + ARCHIVE_INTERVAL
    months = {datetime.fromtimestamp(stamp, zone).strftime("%Y%m") for stamp in (*range(first, last, 86400), last)}
    counters = {}
    units = {"Piezo Yearly Rain(in)": Decimal("25.4"), "Piezo Yearly Rain(mm)": Decimal(1)}
    for name in sd_inventory(read_file):
        if "Allsensors_" in name or name[:6] not in months:
            continue
        body = read_file(name)
        if len(body) > MAX_BYTES or not body.endswith(b"\n"):
            raise ValueError(f"Incomplete or oversized rain audit file: {name}")
        rows = csv.DictReader(io.StringIO(body.decode("utf-8-sig")), strict=True)
        columns = [header for header in rows.fieldnames or () if header in units]
        if len(columns) != 1:
            raise ValueError(f"Expected one piezo yearly counter in {name}")
        column = columns[0]
        for row in rows:
            stamp = int(row["Timestamp"])
            if not first <= stamp <= last:
                continue
            local = datetime.fromtimestamp(stamp, zone)
            if local.strftime("%Y-%m-%d %H:%M") != row["Time"] or local.strftime("%Y%m") != name[:6]:
                raise ValueError("Inconsistent SD rain sample timestamp")
            try:
                value = Decimal(row[column]) * units[column]
            except (InvalidOperation, TypeError) as error:
                raise ValueError("Invalid SD piezo counter") from error
            if not value.is_finite() or value < 0 or stamp in counters:
                raise ValueError("Invalid or duplicate SD piezo counter")
            counters[stamp] = value

    stamps = sorted(counters)
    if (
        not stamps
        or stamps[0] > start
        or stamps[-1] < end
        or datetime.fromtimestamp(stamps[0], zone).year != datetime.fromtimestamp(stamps[-1], zone).year
        or any(
            b // 60 - a // 60 != ARCHIVE_INTERVAL // 60 or counters[b] < counters[a] for a, b in zip(stamps, stamps[1:])
        )
    ):
        raise ValueError("SD rain audit needs uninterrupted counter samples without a reset, bracketing the window")
    inner_start = next(stamp for stamp in stamps if stamp >= start)
    inner_end = next(stamp for stamp in reversed(stamps) if stamp <= end)
    outer_start = next(stamp for stamp in reversed(stamps) if stamp <= start)
    outer_end = next(stamp for stamp in stamps if stamp >= end)
    lower = max(Decimal(0), counters[inner_end] - counters[inner_start])
    upper = counters[outer_end] - counters[outer_start]

    archive = connection.execute(
        "SELECT dateTime, rain, usUnits FROM archive WHERE dateTime > ? AND dateTime <= ? ORDER BY dateTime",
        (start, end),
    ).fetchall()
    complete = [row[0] for row in archive] == list(range(start + ARCHIVE_INTERVAL, end + 1, ARCHIVE_INTERVAL)) and all(
        row[1] is not None for row in archive
    )
    archive_total = (
        sum(
            weewx.units.convert(weewx.units.ValueTuple(value, *weewx.units.getStandardUnitType(system, "rain")), "mm")[
                0
            ]
            for _, value, system in archive
        )
        if complete
        else None
    )
    return {
        "start": start,
        "end": end,
        "sd_lower_mm": float(lower),
        "sd_upper_mm": float(upper),
        "archive_mm": round(archive_total, 4) if archive_total is not None else None,
    }


def replay(archive, sd_directory, *, mask=None, rain_window=None):
    """Plan recovery with a read-only archive copy and a captured SD inventory."""

    def read_file(name):
        path = sd_directory / ("sd-info.json" if name == "get_sdmmc_info" else name)
        with path.open("rb") as stream:
            return stream.read(MAX_BYTES + 1)

    zone = ZoneInfo(load_station()["timezone"])
    with closing(sqlite3.connect(f"{archive.resolve().as_uri()}?mode=ro", uri=True)) as connection:
        first, last = connection.execute(
            "SELECT (SELECT MIN(dateTime) FROM archive), (SELECT MAX(dateTime) FROM archive)"
        ).fetchone()
        if last is None:
            raise ValueError("Replay requires a nonempty SQLite archive")
        # Use the saved archive boundary so a replay does not depend on when it is run.
        missing = missing_intervals(connection.execute, first, last, last + ARCHIVE_INTERVAL, mask=mask)
        rain = rain_audit(read_file, connection, zone, rain_window) if rain_window else None
    records, failures, off_grid_minutes = read_candidates(read_file, missing, zone)
    return {
        "dry_run": True,
        "inserted": 0,
        "candidates": len(records),
        "records": records,
        "unfilled": sorted(missing - {row["dateTime"] for row in records}),
        **({"rain_audit": rain} if rain is not None else {}),
        "failed_files": failures,
        "sd_rows_by_off_grid_minute": dict(sorted(off_grid_minutes.items())),
    }


def archive_stamp(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None and stamp.timestamp() % ARCHIVE_INTERVAL == 0:
            return int(stamp.timestamp())
    except (ValueError, OverflowError, OSError):
        pass
    raise argparse.ArgumentTypeError("expected an ISO 8601 five-minute archive timestamp with an offset")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, nargs="?", help="Installed WeeWX configuration")
    parser.add_argument("--dry-run", action="store_true", help="Validate and report without inserting archive rows")
    parser.add_argument("--replay", type=Path, nargs=2, metavar=("ARCHIVE", "SD_DIR"), help="Plan from a saved capture")
    parser.add_argument(
        "--mask", type=archive_stamp, nargs=2, metavar=("FIRST", "LAST"), help="Simulate missing intervals"
    )
    parser.add_argument(
        "--rain-window",
        type=archive_stamp,
        nargs=2,
        metavar=("START", "END"),
        help="Compare rain totals over a closed archive window",
    )
    args = parser.parse_args()
    if bool(args.config) == bool(args.replay):
        parser.error("provide either a WeeWX config or --replay ARCHIVE SD_DIR")
    if (args.mask or args.rain_window) and not args.replay:
        parser.error("--mask and --rain-window require --replay")
    logging.basicConfig(level=logging.INFO)
    if args.replay:
        result = replay(*args.replay, mask=args.mask, rain_window=args.rain_window)
    else:
        result = run(ConfigObj(str(args.config)), dry_run=args.dry_run)
    if args.config and not args.dry_run:
        report = log.info if result["inserted"] or result["failed_files"] else log.debug
        report(
            "SD recovery: %d gaps, %d eligible, %d inserted, %d files failed",
            result["missing"],
            result["candidates"],
            result["inserted"],
            len(result["failed_files"]),
        )
    print(json.dumps(result))
    return bool(result["failed_files"])


if __name__ == "__main__":
    raise SystemExit(main())
