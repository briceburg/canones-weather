"""Export WeeWX archive observations and summaries to the dashboard JSON format."""

import logging
import math
from datetime import datetime, timezone
from pathlib import Path

import weedb
import weewx
import weewx.engine
import weewx.units
import weewx.xtypes
from weeutil.weeutil import TimeSpan, archiveDaySpan, intervalgen, startOfDay

from canones_weather.jsonio import write_json
from canones_weather.station import (
    ARCHIVE_INTERVAL,
    HISTORY_FILES,
    HISTORY_RETENTION_SECONDS,
    HOURLY_HISTORY_DAYS,
    archive_generation_start,
    load_station,
    station_identity,
)

log = logging.getLogger(__name__)


class ExportCache:
    """Cache closed history for one collector connection and export directory."""

    def __init__(self):
        self.revision = None
        self.summaries = {}
        self.detail_through = None


def iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")


def number(value):
    return round(float(value), 4) if value is not None and math.isfinite(float(value)) else None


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


def archive_rows(manager, start, stop):
    """Use the same five-minute measurements for recent and dated history."""
    for record in manager.genBatchRecords(start, stop):
        metric = weewx.units.to_std_system(
            {"usUnits": record["usUnits"], **{obs: record.get(obs) for _, obs, _, _ in HISTORY_FIELDS}}, weewx.METRICWX
        )
        yield record["dateTime"], {field: number(metric.get(obs)) for field, obs, _, _ in HISTORY_FIELDS}


def detail_days(manager, start, stop):
    recovered = {}
    if "canones_recovery" in manager.connection.tables():
        recovered = dict(
            manager.genSql(
                "SELECT dateTime, logged_at FROM canones_recovery WHERE dateTime > ? AND dateTime <= ?", (start, stop)
            )
        )
    days = {}
    for stamp, values in archive_rows(manager, start, stop):
        at = iso(stamp)
        if stamp in recovered:
            values.update(source="sd", logged_at=iso(recovered[stamp]))
        days.setdefault(at[:10], []).append({"at": at, **values})
    return days


def history_rows(manager, start, stop, interval):
    if start >= stop:
        return []
    # Only days follow the local clock. Both occurrences of a repeated hour count.
    if interval == ARCHIVE_INTERVAL:
        readings = dict(archive_rows(manager, start, stop))
        missing = dict.fromkeys(field for field, *_ in HISTORY_FIELDS)
        return [{"at": iso(t), **readings.get(t, missing)} for t in range(start + interval, stop + 1, interval)]

    spans = (
        intervalgen(start, stop, "day")
        if interval == "day"
        else (TimeSpan(t, t + interval) for t in range(start, stop, interval))
    )
    rows = []
    for span in spans:
        row = {"at": iso(span.start)}
        for field, obs, aggregate, unit in SUMMARY_FIELDS:
            # WeeWX can report zero for a sum over an empty interval.
            if aggregate == "sum" and not weewx.xtypes.get_aggregate(obs, span, "count", manager)[0]:
                row[field] = None
            else:
                value = weewx.xtypes.get_aggregate(obs, span, aggregate, manager)
                row[field] = number(weewx.units.convert(value, unit)[0]) if value[0] is not None else None
        rows.append(row)
    return rows


def export(manager, record, output_root, *, cache=None):
    root = Path(output_root)
    revision = None
    previous = {}
    # Recovery can insert old rows concurrently; all summaries need one snapshot.
    with weedb.Transaction(manager.connection):
        if cache is not None and manager.connection.dbtype == "sqlite":
            # StdArchive uses this connection. A commit by recovery or another
            # writer invalidates closed tiers even if the boundaries are unchanged.
            revision = (manager.connection, manager.getSql("PRAGMA data_version")[0], root)
            if cache.revision == revision:
                previous = cache.summaries
        current, history = documents(manager, record, previous)
        stamp = record["dateTime"]
        earliest = stamp - HISTORY_RETENTION_SECONDS
        detail_start = earliest
        if previous and cache.detail_through is not None:
            # Rewrite the last touched UTC day, including across midnight.
            detail_start = min(cache.detail_through, stamp)
        days = detail_days(manager, detail_start // 86400 * 86400 - 1, stamp)
    detail_root = root / "history" / "detail"
    for date, rows in days.items():
        write_json(
            detail_root / f"{date}.json",
            {
                "schema_version": 1,
                "kind": "live",
                "station_id": current["station"]["id"],
                "deployment": current["deployment"],
                "date": date,
                "rows": rows,
            },
            if_changed=True,
        )
    cutoff = iso(earliest)[:10]
    for path in detail_root.glob("????-??-??.json"):
        if path.stem < cutoff:
            path.unlink(missing_ok=True)
    for cadence, data in history.items():
        path = root / HISTORY_FILES[cadence]
        if data is not previous.get(cadence) or not path.is_file():
            write_json(path, data, if_changed=True)
    write_json(root / "current.json", current, if_changed=True)
    if revision is not None:
        cache.revision = revision
        cache.detail_through = stamp
        cache.summaries = {cadence: history[cadence] for cadence in ("daily", "hourly")}


def documents(manager, record, previous=None):
    station = station_identity(load_station())
    metric = weewx.units.to_std_system(record, weewx.METRICWX)
    timestamp = record["dateTime"]
    first = manager.firstGoodStamp()
    generation_start = archive_generation_start(manager)
    start = archiveDaySpan(first).start
    hourly_stop = int(timestamp // 3600) * 3600
    day_start = startOfDay(timestamp)
    deployment = {
        "phase": "pilot",
        "dataset_id": f"pilot-{generation_start}",
        "notice": (
            "Pilot observations: sensor placement is provisional. Earlier primary temperature and humidity may "
            "come from the former garage WN32. Wunderground/CWOP publishing is disabled."
        ),
    }
    envelope = {"deployment": deployment, "schema_version": 1, "kind": "live"}
    archive = {**envelope, "station_id": station["id"], "record_started_at": iso(first)}
    spans = {
        "daily": (start, day_start, "day"),
        "hourly": (max(int((first - 1) // 3600) * 3600, hourly_stop - HOURLY_HISTORY_DAYS * 86400), hourly_stop, 3600),
        "recent": (
            max(int((first - 1) // ARCHIVE_INTERVAL) * ARCHIVE_INTERVAL, timestamp - 86400),
            timestamp,
            ARCHIVE_INTERVAL,
        ),
    }
    history = {}
    for cadence, (span_start, stop, interval) in spans.items():
        header = {**archive, "cadence": cadence, "through": iso(stop)}
        cached = (previous or {}).get(cadence)
        if cached and all(cached[key] == value for key, value in header.items()):
            history[cadence] = cached
        else:
            history[cadence] = {**header, "rows": history_rows(manager, span_start, stop, interval)}
    rain_today = number(metric.get("dayRain"))
    if rain_today is not None and rain_today < 0:
        rain_today = None
    rain_source = "ws90_daily_counter" if rain_today is not None else None
    if timestamp == day_start:
        rain_today, rain_source = 0.0, "local_midnight_reset"
    elif rain_today is None:
        covered, records, known_rain = manager.getSql(
            "SELECT COALESCE(SUM(interval), 0) * 60, COUNT(*), COUNT(rain) "
            "FROM archive WHERE dateTime > ? AND dateTime <= ?",
            (day_start, timestamp),
        )
        if covered >= timestamp - day_start and records == known_rain:
            aggregate = weewx.xtypes.get_aggregate("rain", TimeSpan(day_start, timestamp), "sum", manager)
            rain_today = weewx.units.convert(aggregate, "mm")[0]
            rain_source = "complete_archive"
    three_hours_ago = iso(timestamp - 3 * 3600)
    earlier = next((r["station_pressure_hpa"] for r in history["recent"]["rows"] if r["at"] == three_hours_ago), None)
    pressure = number(metric.get("pressure"))
    current = {
        **envelope,
        "station": station,
        "observed_at": iso(timestamp),
        "generation_started_at": iso(generation_start),
        "pressure": {
            "source": "GW3000 absolute pressure",
            **{field: number(metric.get(obs)) for field, obs, _, _ in PRESSURE_FIELDS},
            "station_change_3h_hpa": number(pressure - earlier)
            if pressure is not None and earlier is not None
            else None,
        },
        "garage": {
            "source": "GW3000 WN31 channel 1",
            "temperature_c": number(metric.get("extraTemp1")),
        },
        "outdoor": {
            "source": "GW3000 primary outdoor (unverified)",
            "verified": False,
            "temperature_c": number(metric.get("outTemp")),
            "humidity_pct": number(metric.get("outHumidity")),
            "wind_speed_m_s": number(metric.get("windSpeed")),
            "wind_gust_m_s": number(metric.get("windGust")),
            "wind_direction_deg": number(metric.get("windDir")),
            "rain_today_mm": number(rain_today),
            "rain_today_source": rain_source,
            "solar_w_m2": number(metric.get("radiation")),
            "uv_index": number(metric.get("UV")),
        },
    }
    return current, history


class JSONReport(weewx.engine.StdService):
    def __init__(self, engine, config_dict):
        super().__init__(engine, config_dict)
        self.output_root = config_dict["CanonesJSON"]["output_root"]
        self.cache = ExportCache()
        self.bind(weewx.NEW_ARCHIVE_RECORD, self.new_archive_record)

    def new_archive_record(self, event):
        try:
            manager = self.engine.db_binder.get_manager("wx_binding")
            export(manager, event.record, self.output_root, cache=self.cache)
            log.debug("Exported pilot observation at %s", iso(event.record["dateTime"]))
        except Exception:
            log.exception("JSON export failed; archive collection continues")
