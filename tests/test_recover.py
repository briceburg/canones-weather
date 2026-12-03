import csv
import gzip
import io
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import weedb
import weewx
import weewx.manager
import weewx.schemas.wview_extended
import weewx.xtypes
from configobj import ConfigObj
from weeutil.weeutil import TimeSpan

from canones_weather import recover
from canones_weather.export import ExportCache, export

ZONE = ZoneInfo("America/Denver")
START = int(datetime(2026, 11, 21, 12, tzinfo=ZONE).timestamp())


@pytest.fixture(autouse=True)
def station_timezone(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setenv("TZ", ZONE.key)
        time.tzset()
        yield
    time.tzset()


def sd_file(rows, *, auxiliary=False):
    stream = io.StringIO()
    fields = {
        "Outdoor Temperature(°F)": "68",
        "Outdoor Humidity(%)": "45",
        "Wind(mph)": "10",
        "Gust(mph)": "15",
        "Wind Direction(deg)": "180",
        "Solar Rad(W/m2)": "316.81",
        "UV-Index": "2",
        "Piezo Yearly Rain(in)": "0.65",
    }
    if auxiliary:
        fields = {"CH1 Temperature(°F)": "23", "CH1 Humidity(%)": "49"}
    writer = csv.DictWriter(stream, ["Time", "Timestamp", *fields])
    writer.writeheader()
    for stamp, overrides in rows:
        timestamp = datetime.fromtimestamp(stamp, ZONE).strftime("%Y-%m-%d %H:%M")
        writer.writerow({"Time": timestamp, "Timestamp": stamp + 26} | fields | overrides)
    return stream.getvalue().encode()


def record(stamp, temperature=3):
    return {"dateTime": stamp, "interval": 5, "usUnits": weewx.METRICWX, "outTemp": temperature, "rain": 0}


def test_recovery_preserves_existing_rows_units_and_atomic_provenance(tmp_path):
    database = {"driver": "weedb.sqlite", "database_name": str(tmp_path / "archive.sdb")}
    body = sd_file([(START, {"Wind(mph)": "invalid"}), (START + 300, {}), (START + 600, {"Outdoor Humidity(%)": "--"})])
    with weewx.manager.DaySummaryManager.open_with_create(
        database, schema=weewx.schemas.wview_extended.schema
    ) as collector:
        collector.addRecord([record(START), record(START + 1200)])
    with recover.RecoveryManager.open(database) as manager:
        original = manager.getRecord(START)
        missing = recover.missing_intervals(
            manager.genSql, manager.first_timestamp, manager.last_timestamp, START + 3600
        )
        planned = recover.plan_recovery([recover.sd_records("202611A.csv", body, ZONE, missing)])
        assert [row["dateTime"] for row in planned] == [START + 300, START + 600]
        # A live record arriving after planning must win the insert race.
        with weewx.manager.DaySummaryManager.open(database) as collector:
            collector.addRecord(record(START + 300, 7))
        watermark = manager._read_metadata("lastUpdate")
        assert recover.apply_recovery(manager, planned) == 1
        assert manager._read_metadata("lastUpdate") == watermark
        recovered = manager.getRecord(START + 600)
        assert recovered["outTemp"] == pytest.approx(20)
        assert recovered["windSpeed"] == pytest.approx(4.4704)
        assert recovered["radiation"] == pytest.approx(316.81)
        assert recovered["UV"] == 2
        assert recovered["rain"] is None
        assert recovered["outHumidity"] is None
        assert manager.getRecord(START) == original
        assert manager.getRecord(START + 300)["outTemp"] == 7
        assert list(manager.genSql("SELECT * FROM canones_recovery")) == [(START + 600, START + 626, "202611A.csv")]
        missing = recover.missing_intervals(
            manager.genSql, manager.first_timestamp, manager.last_timestamp, START + 3600
        )
        assert not list(recover.sd_records("202611A.csv", body, ZONE, missing))

        # A provenance insert failure must also roll back the archive and summary writes.
        candidate = next(recover.sd_records("202611A.csv", sd_file([(START + 900, {})]), ZONE, missing))
        with weedb.Transaction(manager.connection) as cursor:
            cursor.execute("INSERT INTO canones_recovery VALUES (?, ?, ?)", (START + 900, START + 926, "existing.csv"))
        span = TimeSpan(START - 1, START + 1200)
        before = weewx.xtypes.get_aggregate("outTemp", span, "count", manager)[0]
        assert recover.apply_recovery(manager, [candidate]) == 0
        assert manager.getRecord(START + 900) is None
        assert weewx.xtypes.get_aggregate("outTemp", span, "count", manager)[0] == before


def test_recovery_leaves_ambiguous_timestamps_missing():
    rows = [
        (START + 480, {}),
        (START + 600, {}),
        (START + 900, {}),
        (START + 1053, {}),  # The logged epoch is 121 seconds short of the next boundary.
        (START + 1200, {"Time": "2026-11-21 12:30"}),
    ]
    body = sd_file(rows)
    missing = set(range(START + 300, START + 1800, 300))
    parsed = recover.sd_records("202611A.csv", body, ZONE, missing)
    duplicate = sd_file([(START + 600, {"Solar Rad(W/m2)": "999"})])
    plan = recover.plan_recovery([parsed, recover.sd_records("202611B.csv", duplicate, ZONE, missing)])
    assert [row["dateTime"] for row in plan] == [START + 900]
    with pytest.raises(ValueError, match="unsupported SD column"):
        list(recover.sd_records("202611A.csv", body.replace(b"Wind(mph)", b"Wind(furlongs/day)"), ZONE, missing))


def test_export_reuses_closed_tiers_until_recovery_changes_them(tmp_path):
    database = {"driver": "weedb.sqlite", "database_name": str(tmp_path / "archive.sdb")}
    root = tmp_path / "public"
    daily = root / "history/daily.json"
    hourly = root / "history/hourly.json"
    cache = ExportCache()
    latest = record(START + 86400 + 600)
    with weewx.manager.DaySummaryManager.open_with_create(
        database, schema=weewx.schemas.wview_extended.schema
    ) as collector:
        preceding = record(latest["dateTime"] - 300)
        collector.addRecord([record(START + 300), preceding])
        export(collector, preceding, root, cache=cache)
        before = {path: path.stat().st_ino for path in (daily, hourly)}
        collector.addRecord(latest)
        export(collector, latest, root, cache=cache)
        assert {path: path.stat().st_ino for path in before} == before
        closed = {path: json.loads(path.read_bytes()) for path in before}
        current = (root / "current.json").read_bytes()
        with recover.RecoveryManager.open(database) as manager:
            recovered = record(START + 600, 15) | {"_source_file": "202611A.csv", "_logged_at": START + 626}
            assert recover.apply_recovery(manager, [recovered]) == 1
        export(collector, latest, root, cache=cache)
    assert (root / "current.json").read_bytes() == current
    for path, previous in closed.items():
        corrected = json.loads(path.read_bytes())
        assert corrected["through"] == previous["through"]
        assert corrected["rows"][0]["temperature_c"] == pytest.approx(9)
        assert previous["rows"][0]["temperature_c"] == 3


def test_failed_sd_file_retains_validated_cache_and_defers_its_month(tmp_path, monkeypatch):
    database = {"driver": "weedb.sqlite", "database_name": str(tmp_path / "archive.sdb")}
    with weewx.manager.DaySummaryManager.open_with_create(
        database, schema=weewx.schemas.wview_extended.schema
    ) as manager:
        manager.addRecord([record(START), record(START + 1200)])
        export(manager, record(START + 1200), tmp_path / "public")
    config = ConfigObj(
        {
            "WEEWX_ROOT": str(tmp_path),
            "EcowittHttp": {"ip_address": "gateway.example"},
            "CanonesJSON": {"output_root": str(tmp_path / "public")},
            "DataBindings": {
                "wx_binding": {
                    "database": "archive_sqlite",
                    "table_name": "archive",
                    "manager": "weewx.manager.DaySummaryManager",
                }
            },
            "Databases": {"archive_sqlite": {"database_name": "archive.sdb", "database_type": "SQLite"}},
            "DatabaseTypes": {"SQLite": {"driver": "weedb.sqlite", "SQLITE_ROOT": str(tmp_path)}},
        }
    )
    bodies = {
        "202611A.csv": sd_file([(START, {})]),
        "202611Allsensors_B.csv": sd_file([(START + 305, {}), (START + 600, {})], auxiliary=True),
        "202611B.csv": sd_file(
            [
                (START + 300, {}),
                (START + 660, {}),
                (START + 960, {"Time": "2026-11-21 12:20"}),
                (START + 1020, {"Timestamp": str(10**20)}),
            ]
        ),
    }

    def download(url):
        if url.endswith("get_sdmmc_info"):
            return json.dumps(
                {
                    "sd_status": "normal",
                    "info": {"Interval": "5"},
                    "file_list": [{"name": name, "type": "file"} for name in bodies],
                }
            ).encode()
        value = bodies[url.rsplit("/", 1)[1]]
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(recover, "download", download)
    result = recover.run(config, dry_run=True)
    assert result["inserted"] == 0
    assert result["candidates"] == 2
    assert result["sd_rows_by_off_grid_minute"] == {1: 1}
    original = {path.name: path.read_bytes() for path in (tmp_path / "recovery").glob("*.csv")}
    bodies["202611A.csv"] = OSError("Gateway SD download unavailable")
    result = recover.run(config)
    assert result["failed_files"] == ["202611A.csv"]
    assert result["inserted"] == 0
    assert {path.name: path.read_bytes() for path in (tmp_path / "recovery").glob("*.csv")} == original
    bodies["202611A.csv"] = sd_file([(START, {})])
    assert recover.run(config)["inserted"] == 2
    assert recover.run(config)["inserted"] == 0
    with recover.RecoveryManager.open(database) as manager:
        assert manager.getRecord(START + 300)["extraTemp1"] == pytest.approx(-5)
        assert manager.getRecord(START + 300)["extraHumid1"] == 49
        assert manager.getRecord(START + 600)["extraTemp1"] is None
        assert manager.getRecord(START + 600)["rain"] is None
        assert manager.getSql("SELECT logged_at, source_file FROM canones_recovery_garage") == (
            START + 331,
            next((tmp_path / "recovery").glob("202611Allsensors_B-*.csv")).name,
        )


def test_offline_replay_masks_an_interval_without_writing_archive(tmp_path):
    archive = tmp_path / "backup.sdb"
    database = {"driver": "weedb.sqlite", "database_name": str(archive)}
    with weewx.manager.DaySummaryManager.open_with_create(
        database, schema=weewx.schemas.wview_extended.schema
    ) as manager:
        manager.addRecord([record(START + step * 300) for step in range(4)])
    files = {
        "202611A.csv": sd_file([(START + 360, {})]),
        "202611Allsensors_A.csv": sd_file([(START + 363, {})], auxiliary=True),
    }
    for name, body in files.items():
        (tmp_path / name).write_bytes(body)
    (tmp_path / "sd-info.json").write_text(
        json.dumps(
            {
                "sd_status": "normal",
                "info": {"Interval": "5"},
                "file_list": [{"name": name, "type": "file"} for name in files],
            }
        )
    )
    before = archive.read_bytes()
    assert not recover.replay(archive, tmp_path)["records"]
    replay = recover.replay(archive, tmp_path, mask=(START + 300, START + 600))
    assert replay["dry_run"] and replay["inserted"] == 0
    assert replay["unfilled"] == [START + 600]
    assert replay["records"][0]["dateTime"] == START + 300
    assert replay["records"][0]["extraTemp1"] == pytest.approx(-5)
    assert replay["records"][0]["extraHumid1"] == 49
    assert replay["records"][0]["_logged_at"] == START + 386
    (tmp_path / "202611Allsensors_A.csv").unlink()
    fallback = recover.replay(archive, tmp_path, mask=(START + 300, START + 600))
    assert fallback["failed_files"] == ["202611Allsensors_A.csv"]
    assert "extraTemp1" not in fallback["records"][0]
    assert fallback["records"][0]["UV"] == 2
    assert archive.read_bytes() == before


def test_rain_audit_reports_window_bounds_without_assigning_intervals(tmp_path):
    database = {"driver": "weedb.sqlite", "database_name": str(tmp_path / "archive.sdb")}
    with weewx.manager.DaySummaryManager.open_with_create(
        database, schema=weewx.schemas.wview_extended.schema
    ) as manager:
        manager.addRecord([record(START), record(START + 300), record(START + 600) | {"rain": 0.254}])
    counter = "Piezo Yearly Rain(in)"
    path = tmp_path / "202611A.csv"
    path.write_bytes(
        sd_file(
            [
                (START - 240, {}),
                (START + 60, {}),
                (START + 360, {counter: "0.66"}),
                (START + 660, {counter: "0.66"}),
            ]
        )
    )
    (tmp_path / "sd-info.json").write_text(
        json.dumps(
            {
                "sd_status": "normal",
                "info": {"Interval": "5"},
                "file_list": [{"name": path.name, "type": "file"}],
            }
        )
    )
    archive = tmp_path / "archive.sdb"
    report = recover.replay(archive, tmp_path, mask=(START + 300, START + 300), rain_window=(START, START + 600))
    assert report["rain_audit"] == {
        "start": START,
        "end": START + 600,
        "sd_lower_mm": 0.254,
        "sd_upper_mm": 0.254,
        "archive_mm": 0.254,
    }
    assert "rain" not in report["records"][0]
    ambiguous = recover.replay(archive, tmp_path, rain_window=(START, START + 300))
    assert ambiguous["rain_audit"]["sd_lower_mm"] == 0
    assert ambiguous["rain_audit"]["sd_upper_mm"] == 0.254


def test_replacement_fills_initial_gap_and_publishes_it(tmp_path, monkeypatch, object_store):
    from canones_weather.publish import publish

    def make_archive(name, start, end):
        database = {"driver": "weedb.sqlite", "database_name": str(tmp_path / f"{name}.sdb")}
        with weewx.manager.DaySummaryManager.open_with_create(
            database, schema=weewx.schemas.wview_extended.schema
        ) as manager:
            manager.addRecord([record(start), record(end)])
            export(manager, record(end), tmp_path / name)
        return database

    _, objects, _ = object_store
    destination = {
        "bucket": "test",
        "endpoint_url": "https://example.r2.cloudflarestorage.com",
        "key_prefix": "canones",
    }
    make_archive("old", START - 300, START)
    publish({**destination, "source_root": tmp_path / "old"}, state_dir=tmp_path / "old-publisher")

    database = make_archive("new", START + 900, START + 1200)
    publisher = {**destination, "source_root": tmp_path / "new"}
    state = tmp_path / "new-publisher"
    publish(publisher, state_dir=state)

    config = {
        "WEEWX_ROOT": str(tmp_path),
        "EcowittHttp": {"ip_address": "gateway.example"},
        "CanonesJSON": {
            "output_root": str(tmp_path / "new"),
            "recovery_boundary": str(state / "recovery-boundary.json"),
        },
        "DataBindings": {
            "wx_binding": {
                "database": "archive_sqlite",
                "table_name": "archive",
                "manager": "weewx.manager.DaySummaryManager",
            }
        },
        "Databases": {"archive_sqlite": {"database_name": database["database_name"], "database_type": "SQLite"}},
        "DatabaseTypes": {"SQLite": {"driver": "weedb.sqlite"}},
    }
    name = "202611A.csv"
    files = {
        "get_sdmmc_info": json.dumps(
            {
                "sd_status": "normal",
                "info": {"Interval": "5"},
                "file_list": [{"name": name, "type": "file"}],
            }
        ).encode(),
        name: sd_file([(START + 300, {}), (START + 600, {})]),
    }
    monkeypatch.setattr(recover, "download", lambda url: files[url.rsplit("/", 1)[-1]])
    assert recover.run(ConfigObj(config))["inserted"] == 2
    with recover.RecoveryManager.open(database) as manager:
        export(manager, manager.getRecord(START + 1200), publisher["source_root"])
        assert manager.firstGoodStamp() == START + 300
    assert recover.run(ConfigObj(config))["missing"] == 0

    publish(publisher, state_dir=state)
    detail = json.loads(gzip.decompress(objects["canones/history/detail/2026-11-21.json"]))
    assert len(detail["rows"]) == 6
    recovered = [row for row in detail["rows"] if row.get("source") == "sd"]
    assert len(recovered) == 2 and all(row["logged_at"] and row["rain_mm"] is None for row in recovered)
    current = json.loads(objects["canones/current.json"])
    assert current["deployment"]["dataset_id"] == f"pilot-{START + 900}"


def test_sd_download_budget_is_independent_per_month(monkeypatch):
    october = int(datetime(2026, 10, 1, 12, tzinfo=ZONE).timestamp())
    files = {
        "202610A.csv": sd_file([(october, {})]),
        "202611A.csv": sd_file([(START, {})]),
    }
    monkeypatch.setattr(recover, "MAX_BYTES", max(map(len, files.values())))
    files["get_sdmmc_info"] = json.dumps(
        {
            "sd_status": "normal",
            "info": {"Interval": "5"},
            "file_list": [{"name": name, "type": "file"} for name in files],
        }
    ).encode()
    rows, failures, _ = recover.read_candidates(files.__getitem__, {october, START}, ZONE)
    assert not failures
    assert [row["dateTime"] for row in rows] == [october, START]
