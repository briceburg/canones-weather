import json
import runpy
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from canones_weather import reference
from canones_weather.reference import document, noaa_rows


@pytest.mark.parametrize(
    ("retrieval_hours", "status", "message"),
    [(1, 0, "::warning::hourly/bodega: observations through"), (5, 3, "hourly/bodega: retrieval timestamp age")],
)
def test_hourly_freshness_distinguishes_upstream_lag_from_stale_retrieval(
    monkeypatch, capsys, retrieval_hours, status, message
):
    now = datetime.now(timezone.utc)

    def download(url):
        key = url.rsplit("/", 1)[-1].removesuffix(".json")
        age = retrieval_hours if key == "bodega" else 1
        lag = 29 if key == "bodega" else 2
        return json.dumps(
            {
                "schema_version": 1,
                "kind": "reference",
                "source": {"id": key},
                "retrieved_at": (now - timedelta(hours=age)).isoformat(),
                "available_through": (now - timedelta(hours=lag)).isoformat(),
                "hourly": [{"at": (now - timedelta(hours=lag + 1)).isoformat(), "rain_mm": 0}],
            }
        )

    script = Path(__file__).resolve().parents[1] / "bin/check-references"
    monkeypatch.setattr(reference, "download", download)
    monkeypatch.setattr(sys, "argv", [str(script), "--hourly"])
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(script), run_name="__main__")
    assert result.value.code == status
    assert message in capsys.readouterr().err


def test_noaa_excludes_failed_quality_and_presumed_zero_but_retains_trace():
    def line(element, values):
        slots = ["-9999   "] * 31
        for day, value, measurement, quality in values:
            slots[day - 1] = f"{value:5d}{measurement}{quality}0"
        return f"USC00290041202402{element}" + "".join(slots)

    text = "\n".join(
        [
            line("TMAX", [(1, 125, " ", " "), (2, 333, " ", "X")]),
            line("PRCP", [(1, 25, " ", " "), (3, 0, "P", " "), (4, 0, "T", " ")]),
            line("AWND", [(1, 42, " ", " "), (2, 66, " ", "X")]),
        ]
    )
    rows = noaa_rows(text, date(2024, 2, 1), date(2024, 2, 29), include_wind=True)
    assert rows[date(2024, 2, 1)] == {"temperature_max_c": 12.5, "rain_mm": 2.5, "wind_speed_m_s": 4.2}
    assert date(2024, 2, 2) not in rows
    assert date(2024, 2, 3) not in rows
    assert rows[date(2024, 2, 4)] == {"rain_mm": 0.0, "precipitation_trace": True}


def test_failed_provider_preserves_its_cache_and_does_not_stop_peer(tmp_path, monkeypatch):
    prior = tmp_path / "abiquiu.json"
    prior.write_text("previous validated snapshot\n")
    data = document(
        {"id": "albuquerque"}, {date(2025, 1, 1): {"temperature_min_c": 1.0}}, date(2025, 1, 1), date(2025, 1, 1)
    )

    def fetch(key, args):
        if key == "abiquiu":
            raise OSError("Provider unavailable")
        return {**data, "source": {"id": key}}

    monkeypatch.setattr(reference, "fetch_reference", fetch)
    monkeypatch.setattr(sys, "argv", ["reference", "--output", str(tmp_path)])
    assert reference.main() == 1
    assert prior.read_text() == "previous validated snapshot\n"
    for key in reference.STATIONS.keys() - {"abiquiu"}:
        assert json.loads((tmp_path / f"{key}.json").read_text())["source"]["id"] == key


def test_abiquiu_supplement_recovers_absent_months_without_overriding_ghcn(monkeypatch):
    slots = ["-9999   "] * 31
    slots[30] = f"{306:5d} S0"  # GHCN rejected this value, despite ACIS supplying it.
    text = "USC00290041202401TMAX" + "".join(slots)
    rows = reference.noaa_rows(text, date(2024, 1, 31), date(2024, 2, 2))
    response = {
        "meta": {"sids": ["USC00290041 6"]},
        "data": [
            ["2024-01-31", ["32", " "], ["87", " "], ["0.10", " "]],
            ["2024-02-01", ["14", " "], ["50", " "], ["T", "T"]],
            ["2024-02-02", ["M", "M"], ["M", "M"], ["0.50", "S"]],
        ],
    }
    monkeypatch.setattr(reference, "download", lambda url: json.dumps(response))
    reference.supplement_abiquiu(text, rows, date(2024, 1, 31), date(2024, 2, 2))
    assert "temperature_max_c" not in rows[date(2024, 1, 31)]
    recovered = rows[date(2024, 2, 1)]
    assert recovered["temperature_min_c"] == -10
    assert recovered["temperature_max_c"] == 10
    assert recovered["rain_mm"] == 0 and recovered["precipitation_trace"]
    assert recovered["field_sources"] == {field: "rcc-acis" for field in reference.FIELDS.values()}
    assert date(2024, 2, 2) not in rows
    response["data"].pop()
    with pytest.raises(ValueError, match="Incomplete"):
        reference.supplement_abiquiu(text, rows, date(2024, 1, 31), date(2024, 2, 2))
    response["meta"]["sids"] = ["USW00023050 6"]
    with pytest.raises(ValueError, match="different station"):
        reference.supplement_abiquiu(text, rows, date(2024, 1, 31), date(2024, 2, 2))


def test_reference_day_preserves_precipitation_when_temperature_is_missing():
    day = date(2025, 7, 1)
    data = document({"id": "abiquiu"}, {day: {"rain_mm": 2.54}}, day, day)
    assert data["daily"][0]["rain_mm"] == 2.54
    assert data["daily"][0]["temperature_min_c"] is None
    assert data["daily"][0]["temperature_max_c"] is None


def test_uscrn_uses_native_daily_units_and_leaves_missing_fields_empty():
    text = """93245 20261119 2.622 -123.07 38.32 -9999.0 6.5 -9999.0 -9999.0 1.2 8.64 R 12.1 6.2 9.2 80.0 60.0 70.2
93245 20261120 2.622 -123.07 38.32 14.9 7.8 11.3 11.0 -9999.0 -9999.0 R 14.0 7.2 10.2 -9999.0 -9999.0 -9999.0
"""
    rows = reference.uscrn_rows(text, "USW00093245", 2026)
    assert rows == {
        date(2026, 11, 19): {"temperature_min_c": 6.5, "rain_mm": 1.2, "humidity_pct": 70.2},
        date(2026, 11, 20): {"temperature_min_c": 7.8, "temperature_max_c": 14.9},
    }
    with pytest.raises(ValueError, match="station"):
        reference.uscrn_rows(text, "USW00003062", 2026)
    with pytest.raises(ValueError, match="Incomplete USCRN annual file"):
        reference.uscrn_rows(text, "USW00093245", 2026, complete_year=True)


@pytest.mark.parametrize(("runner_day", "last_record"), [(1, 30), (2, 31), (3, 31)])
def test_bodega_refresh_handles_the_local_year_rollover(monkeypatch, runner_day, last_record):
    class RunnerTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, runner_day, 7, 17, tzinfo=timezone.utc).astimezone(tz or timezone.utc)

    def download(url):
        if "/2026/" in url:
            raise HTTPError(url, 404, "Not yet available", None, None)
        return (
            f"93245 202512{last_record} 2.622 -123.07 38.32 14.9 7.8 11.3 11.0 0.0 12.0 R 14.0 7.2 10.2 80.0 60.0 70.2"
        )

    monkeypatch.setattr(reference, "datetime", RunnerTime)
    monkeypatch.setattr(reference, "download", download)
    data = reference.fetch_reference("bodega", SimpleNamespace(start_year=2025, end_year=None))
    assert data["available_through"] == f"2025-12-{last_record}"
    assert len(data["source"]["download_urls"]) == 1


def test_hourly_reference_uses_completed_utc_hours_and_preserves_quality_gaps(monkeypatch):
    unavailable = True

    def record(day, hour, solar=0, humidity_flag=0):
        return (
            f"03062 {day} {hour} 20251231 1700 2.622 -106.52 35.86 3.5 4.3 4.9 3.3 0.0 "
            f"{solar} 0 0 0 0 0 C -1.3 0 -0.6 0 -2.4 0 33 {humidity_flag} "
            "-99.000 0.247 0.209 0.266 0.244 0.7 1.1 1.5 1.9 2.3"
        )

    def download(url):
        nonlocal unavailable
        assert url.endswith("-NM_Los_Alamos_13_W.txt")
        if unavailable:
            unavailable = False
            raise HTTPError(url, 503, "Service unavailable", None, None)
        if "/2025/" in url:
            return record("20260101", "0000", solar=-99999, humidity_flag=3)
        return "\n".join((record("20260101", "0200", solar=123), record("20260101", "0300")))

    monkeypatch.setattr(reference, "download", download)
    monkeypatch.setattr(reference, "sleep", lambda _: None)
    now = datetime(2026, 1, 1, 2, 17, tzinfo=timezone.utc)
    data = reference.fetch_hourly_reference("valles-caldera", now=now)
    first, gap, last = data["hourly"]
    assert data["source"]["station_id"] == "USW00003062"
    assert data["through"] == data["available_through"] == "2026-01-01T02:00:00+00:00"
    assert first["at"] == "2025-12-31T23:00:00+00:00"
    assert first["rain_mm"] == 0 and first["temperature_min_c"] == 3.3
    assert first["solar_w_m2"] is None and first["humidity_pct"] is None
    assert first["quality_flags"] == {"humidity_pct": "3", "solar_w_m2": "0"}
    assert gap["at"] == "2026-01-01T00:00:00+00:00" and gap["rain_mm"] is None
    assert last["at"] == "2026-01-01T01:00:00+00:00" and last["solar_w_m2"] == 123
    with pytest.raises(ValueError, match="station record"):
        reference.uscrn_hourly_rows(record("20260101", "0200"), "USW00093245", 2026)


def test_aemet_parses_trace_and_skips_multiday_precipitation():
    first, last = date(2026, 11, 19), date(2026, 11, 20)
    records = [
        {"fecha": first.isoformat(), "indicativo": "B051A", "tmin": "7,8", "prec": "Ip", "hrMedia": "89"},
        {"fecha": last.isoformat(), "indicativo": "B051A", "tmax": "14,9", "prec": "Acum", "velmedia": "3,4"},
    ]
    assert reference.aemet_rows(records, "B051A", first, last) == {
        first: {"temperature_min_c": 7.8, "rain_mm": 0.0, "precipitation_trace": True, "humidity_pct": 89},
        last: {"temperature_max_c": 14.9, "wind_speed_m_s": 3.4},
    }
    with pytest.raises(ValueError, match="reporting calendar"):
        reference.aemet_rows([*records, records[-1]], "B051A", first, last)


def test_soller_refresh_reuses_archive_and_retries_rate_limit(monkeypatch):
    class RunnerTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 30, 12, tzinfo=timezone.utc).astimezone(tz or timezone.utc)

    older, previous_day = date(2020, 9, 1), date(2026, 11, 25)
    source = {"id": "soller", "station_id": "B051A", "download_urls": ["https://example.test/archive"]}
    previous = document(source, {older: {"rain_mm": 3}, previous_day: {"rain_mm": 1}}, older, previous_day)
    sleeps, requests = [], []
    data_url = "https://opendata.aemet.es/example"

    def download(url, *, api_key=None):
        requests.append(url)
        if len(requests) == 1:
            raise HTTPError(url, 429, "Rate limited", {"Retry-After": "9"}, None)
        if url == data_url:
            assert api_key is None
            return json.dumps(
                [
                    {"fecha": "2026-11-25", "indicativo": "B051A", "prec": "Ip"},
                    {"fecha": "2026-11-27", "indicativo": "B051A", "prec": "4,5"},
                ]
            )
        assert api_key == "test"
        return json.dumps({"estado": 200, "datos": data_url})

    monkeypatch.setattr(reference, "datetime", RunnerTime)
    monkeypatch.setattr(reference, "download", download)
    monkeypatch.setattr(reference, "sleep", sleeps.append)
    monkeypatch.setenv("AEMET_API_KEY", "test")
    result = reference.fetch_reference(
        "soller", SimpleNamespace(start_year=2016, end_year=None, soller_history=previous)
    )
    assert sleeps == [9]
    assert requests[0] == requests[1] and "/fechaini/2026-11-12" in requests[0]
    assert requests[2:] == [data_url]
    assert result["source"]["download_urls"] == source["download_urls"]
    assert result["daily"][0]["rain_mm"] == 3
    assert result["daily"][-3]["precipitation_trace"] is True
    assert result["daily"][-2]["rain_mm"] is None
    assert result["daily"][-1]["rain_mm"] == 4.5
    assert result["available_through"] == "2026-11-27"


def test_recent_download_warns_on_missing_extreme_but_counts_dry_days(monkeypatch, capsys, tmp_path):
    now = datetime.now(timezone.utc)
    end = now.astimezone(reference.ZONE).date()
    rows = {end - timedelta(days=i): {"temperature_min_c": 0, "temperature_max_c": 1, "rain_mm": 0} for i in range(30)}
    del rows[end]["temperature_max_c"]
    data = document({"id": "abiquiu"}, rows, min(rows), end)
    monkeypatch.setattr(reference, "STATIONS", {"abiquiu": {}})
    monkeypatch.setattr(reference, "download", lambda url: json.dumps(data))
    monkeypatch.setattr(sys, "argv", ["check-references"])
    monkeypatch.setattr(sys, "path", sys.path.copy())
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    script = Path(__file__).resolve().parents[1] / "bin/check-references"
    assert runpy.run_path(str(script))["main"]() == 0
    warnings = capsys.readouterr().err
    assert "high+low 29/30" in warnings and "rain" not in warnings
    assert f"| rain | {end} | 30/30" in summary.read_text()
    assert f"| high | {end - timedelta(days=1)} | 29/30" in summary.read_text()
