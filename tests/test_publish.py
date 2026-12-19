import gzip
import json

import pytest
from botocore.exceptions import ClientError

from canones_weather.jsonio import write_json
from canones_weather.publish import EXPIRED_DETAIL, expire_detail, main, merge_detail, publish
from canones_weather.station import SUMMARY_FIELDS


def rain_row(at, rain):
    return {**dict.fromkeys(field for field, *_ in SUMMARY_FIELDS), "at": at, "rain_mm": rain}


@pytest.fixture
def snapshots(tmp_path):
    observed_at = "2026-11-25T20:25:00Z"
    start = "2026-11-24T20:00:00Z"
    live = {"schema_version": 2, "kind": "live", "generation_started_at": start, "verified": False}
    documents = {
        "current.json": {
            **live,
            "station": {"id": "canones"},
            "observed_at": observed_at,
            "record_started_at": start,
        },
    }
    for cadence, through in [
        ("daily", "2026-11-25T07:00:00Z"),
        ("hourly", "2026-11-25T20:00:00Z"),
        ("recent", observed_at),
    ]:
        documents[f"history/{cadence}.json"] = {
            **live,
            "station_id": "canones",
            "record_started_at": start,
            "cadence": cadence,
            "through": through,
            "rows": [],
        }
    config = {
        "source_root": tmp_path / "public",
        "endpoint_url": "https://example.r2.cloudflarestorage.com",
        "bucket": "test-weather",
        "key_prefix": "canones/",
    }
    return config, documents, tmp_path / "publisher"


@pytest.mark.parametrize(
    "invalid",
    [
        "sample",
        "reference",
        "dataset",
        "observation",
        "future_history",
        "cadence",
        "mixed_provenance",
        "missing_pressure",
    ],
)
def test_rejects_inconsistent_publication_before_connecting(snapshots, monkeypatch, invalid):
    config, documents, state_dir = snapshots
    current = documents["current.json"]
    recent = documents["history/recent.json"]
    daily = documents["history/daily.json"]
    if invalid in ("sample", "reference"):
        recent["kind"] = invalid
    elif invalid == "missing_pressure":
        daily["rows"] = [rain_row("2026-11-24T07:00:00Z", 0)]
        del daily["rows"][0]["station_pressure_hpa"]
    elif invalid == "dataset":
        daily["generation_started_at"] = current["observed_at"]
    elif invalid == "observation":
        recent["through"] = "2026-11-25T20:20:00Z"
    elif invalid == "future_history":
        daily["through"] = "2026-11-26T07:00:00Z"
    elif invalid == "cadence":
        daily["cadence"] = "hourly"
    else:
        current["verified"] = True
    for name, data in documents.items():
        write_json(config["source_root"] / name, data)

    def forbidden_client(*args, **kwargs):
        pytest.fail("Invalid data must be rejected before opening a publishing client")

    monkeypatch.setattr("canones_weather.publish.boto3.client", forbidden_client)
    with pytest.raises(ValueError):
        publish(config, state_dir=state_dir)


def test_failed_publication_resumes_and_same_watermark_corrections_upload(snapshots, monkeypatch, object_store):
    config, documents, state_dir = snapshots
    for name, data in documents.items():
        write_json(config["source_root"] / name, data)

    client, _, uploaded = object_store
    save = client.put_object
    interrupted = True

    def put_object(**request):
        if interrupted and request["Key"] == "canones/v2/history/hourly.json":
            raise ConnectionError("Connection interrupted during hourly upload")
        save(**request)

    client.put_object = put_object

    def keys():
        return [request["Key"] for request in uploaded]

    with pytest.raises(ConnectionError):
        publish(config, state_dir=state_dir)
    assert keys() == ["canones/v2/history/daily.json"]

    interrupted = False
    config_file = state_dir.parent / "config.json"
    write_json(config_file, {**config, "source_root": str(config["source_root"])})
    monkeypatch.setenv("STATE_DIRECTORY", str(state_dir))
    monkeypatch.setattr("sys.argv", ["publish", str(config_file)])
    main()
    assert keys() == [
        "canones/v2/history/daily.json",
        "canones/v2/history/hourly.json",
        "canones/v2/history/recent.json",
        "canones/v2/current.json",
    ]
    for request in uploaded[:-1]:
        assert request["ContentEncoding"] == "gzip"
        assert json.loads(gzip.decompress(request["Body"]))["kind"] == "live"
    assert "ContentEncoding" not in uploaded[-1]
    uploaded.clear()
    publish(config, state_dir=state_dir)
    assert keys() == []

    daily = documents["history/daily.json"]
    daily["rows"] = [rain_row("2026-11-24T07:00:00Z", 2.5)]
    write_json(config["source_root"] / "history/daily.json", daily)
    publish(config, state_dir=state_dir)
    assert keys() == ["canones/v2/history/daily.json"]


@pytest.mark.parametrize("interrupted", [False, True])
def test_replacement_retains_history(snapshots, object_store, tmp_path, interrupted):
    config, documents, state_dir = snapshots
    _, objects, uploads = object_store
    daily = documents["history/daily.json"]
    daily["rows"] = [rain_row("2026-11-24T07:00:00Z", 2.5)]
    for name, data in documents.items():
        write_json(config["source_root"] / name, data)
    publish(config, state_dir=state_dir)
    daily_key = "canones/v2/history/daily.json"
    objects[daily_key] = gzip.decompress(objects[daily_key])
    if interrupted:
        del objects["canones/v2/current.json"]
    old_config = config
    config = {**config, "source_root": tmp_path / "replacement-public"}

    current = documents["current.json"]
    start = "2026-11-26T15:00:00Z"
    current["observed_at"] = start
    for data in documents.values():
        data["generation_started_at"] = data["record_started_at"] = start
    daily["through"] = "2026-11-26T07:00:00Z"
    daily["rows"] = []
    for key in ("hourly", "recent"):
        documents[f"history/{key}.json"]["through"] = start
    for name, data in documents.items():
        write_json(config["source_root"] / name, data)
    write_json(
        config["source_root"] / "history/detail/2026-11-26.json",
        {
            "kind": "live",
            "schema_version": 2,
            "station_id": "canones",
            "date": "2026-11-26",
            "generation_started_at": start,
            "verified": False,
            "rows": [rain_row(start, 0)],
        },
    )
    objects["canones/v2/history/detail/2026-08-01.json"] = b"{}"
    objects["canones/v2/history/detail/keep.json"] = b"{}"
    replacement_state = tmp_path / "replacement"
    publish(config, state_dir=replacement_state)

    after = json.loads(gzip.decompress(objects[daily_key]))
    assert after["record_started_at"] == "2026-11-24T20:00:00Z"
    assert after["rows"] == [
        rain_row("2026-11-24T07:00:00Z", 2.5),
        rain_row("2026-11-25T07:00:00Z", None),
    ]
    boundary = replacement_state / "recovery-boundary.json"
    if interrupted:
        assert not boundary.exists()
    else:
        assert json.loads(boundary.read_text()) == {
            "generation_started_at": start,
            "previous_at": "2026-11-25T20:25:00Z",
        }
    assert "canones/v2/history/detail/2026-11-26.json" in objects
    assert "canones/v2/history/detail/2026-08-01.json" in objects
    assert "canones/v2/history/detail/keep.json" in objects
    uploads.clear()
    with pytest.raises(ValueError, match="newer than the local feed"):
        publish(old_config, state_dir=state_dir)
    assert not uploads


def test_publish_cli_logs_rejected_credential_without_response_details(tmp_path, monkeypatch, caplog):
    config = tmp_path / "config.json"
    write_json(config, {})
    monkeypatch.setattr("sys.argv", ["publish", str(config), "--state-dir", str(tmp_path)])

    def rejected(*args, **kwargs):
        raise ClientError(
            {"Error": {"Code": "SignatureDoesNotMatch", "Message": "private service response"}}, "PutObject"
        )

    monkeypatch.setattr("canones_weather.publish.publish", rejected)
    with pytest.raises(SystemExit) as exit_status:
        main()

    assert exit_status.value.code == 1
    assert "R2 rejected PutObject (SignatureDoesNotMatch)" in caplog.text
    assert "private service response" not in caplog.text


@pytest.mark.parametrize("concurrent_update", [False, True])
def test_detail_expiry_seals_only_covered_unchanged_dates(object_store, concurrent_update):
    client, objects, uploaded = object_store
    covered = "canones/history/detail/2026-08-03.json"
    uncovered = "canones/history/detail/2026-08-04.json"
    objects["canones/history/daily.json"] = gzip.compress(
        b'{"rows":[{"at":"2026-08-02T06:00:00Z","rain_mm":1},{"at":"2026-08-03T06:00:00Z","temperature_c":10}]}'
    )
    # The interval ending at local midnight belongs to the prior station day.
    objects[covered] = (
        b'{"rows":[{"at":"2026-08-03T06:00:00Z","rain_mm":1},{"at":"2026-08-03T06:05:00Z","temperature_c":10}]}'
    )
    objects[uncovered] = gzip.compress(b'{"rows":[{"at":"2026-08-04T06:05:00Z","rain_mm":0}]}')
    corrected = b'{"rows":[{"at":"2026-08-03T06:00:00Z","rain_mm":1,"temperature_c":10}]}'

    if concurrent_update:

        def change_before_retirement(**request):
            assert request["Key"] == covered and request["IfMatch"]
            objects[covered] = corrected
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")

        client.put_object = change_before_retirement

    receipt_key = covered.removeprefix("canones/")
    receipts = {receipt_key: "old"}
    assert expire_detail(client, "test-weather", "canones", "2026-09-01", receipts) == int(not concurrent_update)
    assert objects[covered] == (corrected if concurrent_update else EXPIRED_DETAIL)
    assert uncovered in objects
    assert receipts == ({receipt_key: "old"} if concurrent_update else {})
    if not concurrent_update:
        marker = json.loads(EXPIRED_DETAIL)
        assert merge_detail(marker, {"rows": [{"rain_mm": 2}]}) == marker
        assert expire_detail(client, "test-weather", "canones", "2026-09-02", receipts) == 0
        assert len(uploaded) == 1
