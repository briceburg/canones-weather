import gzip
import json

import pytest
from botocore.exceptions import ClientError

from canones_weather.jsonio import write_json
from canones_weather.publish import EXPIRED_DETAIL, expire_detail, main, merge_detail, publish


@pytest.fixture
def snapshots(tmp_path):
    observed_at = "2026-11-25T20:25:00Z"
    deployment = {"phase": "pilot", "dataset_id": "pilot-check", "notice": "Pilot data"}
    live = {"schema_version": 1, "kind": "live"}
    documents = {
        "current.json": {
            **live,
            "deployment": deployment.copy(),
            "station": {"id": "canones"},
            "observed_at": observed_at,
            "outdoor": {"verified": False},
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
            "deployment": deployment.copy(),
            "record_started_at": "2026-11-24T20:00:00Z",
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
    ["sample", "reference", "dataset", "observation", "future_history", "cadence", "unverified_production"],
)
def test_rejects_inconsistent_publication_before_connecting(snapshots, monkeypatch, invalid):
    config, documents, state_dir = snapshots
    current = documents["current.json"]
    recent = documents["history/recent.json"]
    daily = documents["history/daily.json"]
    if invalid in ("sample", "reference"):
        recent["kind"] = invalid
    elif invalid == "dataset":
        daily["deployment"]["dataset_id"] = "different-archive"
    elif invalid == "observation":
        recent["through"] = "2026-11-25T20:20:00Z"
    elif invalid == "future_history":
        daily["through"] = "2026-11-26T07:00:00Z"
    elif invalid == "cadence":
        daily["cadence"] = "hourly"
    else:
        for document in documents.values():
            document["deployment"]["phase"] = "production"
        assert current["outdoor"]["verified"] is False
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
        if interrupted and request["Key"] == "canones/history/hourly.json":
            raise ConnectionError("Connection interrupted during hourly upload")
        save(**request)

    client.put_object = put_object

    def keys():
        return [request["Key"] for request in uploaded]

    with pytest.raises(ConnectionError):
        publish(config, state_dir=state_dir)
    assert keys() == ["canones/history/daily.json"]

    interrupted = False
    config_file = state_dir.parent / "config.json"
    write_json(config_file, {**config, "source_root": str(config["source_root"])})
    monkeypatch.setenv("STATE_DIRECTORY", str(state_dir))
    monkeypatch.setattr("sys.argv", ["publish", str(config_file)])
    main()
    assert keys() == [
        "canones/history/daily.json",
        "canones/history/hourly.json",
        "canones/history/recent.json",
        "canones/current.json",
    ]
    for request in uploaded[:-1]:
        assert request["ContentEncoding"] == "gzip"
        assert json.loads(gzip.decompress(request["Body"]))["kind"] == "live"
    assert "ContentEncoding" not in uploaded[-1]
    uploaded.clear()
    publish(config, state_dir=state_dir)
    assert keys() == []

    daily = documents["history/daily.json"]
    daily["rows"] = [{"at": "2026-11-24T07:00:00Z", "rain_mm": 2.5}]
    write_json(config["source_root"] / "history/daily.json", daily)
    publish(config, state_dir=state_dir)
    assert keys() == ["canones/history/daily.json"]


def test_replacement_retains_daily_history_and_publishes_recovery_boundary(snapshots, object_store, tmp_path):
    config, documents, state_dir = snapshots
    _, objects, uploads = object_store
    daily = documents["history/daily.json"]
    daily["rows"] = [{"at": "2026-11-24T07:00:00Z", "rain_mm": 2.5}]
    for name, data in documents.items():
        write_json(config["source_root"] / name, data)
    publish(config, state_dir=state_dir)
    daily_key = "canones/history/daily.json"
    objects[daily_key] = gzip.decompress(objects[daily_key])
    old_config = config
    config = {**config, "source_root": tmp_path / "replacement-public"}

    current = documents["current.json"]
    start = "2026-11-26T15:00:00Z"
    current["observed_at"] = current["generation_started_at"] = start
    for data in documents.values():
        data["deployment"]["dataset_id"] = "replacement"
        if "cadence" in data:
            data["record_started_at"] = start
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
            "schema_version": 1,
            "station_id": "canones",
            "date": "2026-11-26",
            "deployment": current["deployment"],
            "rows": [{"at": start, "rain_mm": 0}],
        },
    )
    objects["canones/history/detail/2026-08-01.json"] = b"{}"
    objects["canones/history/detail/keep.json"] = b"{}"
    replacement_state = tmp_path / "replacement"
    publish(config, state_dir=replacement_state)

    after = json.loads(gzip.decompress(objects[daily_key]))
    assert after["record_started_at"] == "2026-11-24T20:00:00Z"
    assert after["rows"] == [
        {"at": "2026-11-24T07:00:00Z", "rain_mm": 2.5},
        {"at": "2026-11-25T07:00:00Z", "rain_mm": None},
    ]
    assert json.loads((replacement_state / "recovery-boundary.json").read_text()) == {
        "dataset_id": "replacement",
        "previous_at": "2026-11-25T20:25:00Z",
    }
    assert "canones/history/detail/2026-11-26.json" in objects
    assert "canones/history/detail/2026-08-01.json" in objects
    assert "canones/history/detail/keep.json" in objects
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


def test_detail_expiry_retains_uncovered_dates_and_seals_covered_dates(object_store):
    client, objects, uploaded = object_store
    base = "canones/history/detail/"
    objects["canones/history/daily.json"] = gzip.compress(
        json.dumps(
            {
                "rows": [
                    {"at": "2026-08-02T06:00:00Z", "rain_mm": 1},
                    {"at": "2026-08-03T06:00:00Z", "temperature_c": 10},
                ],
            }
        ).encode()
    )
    covered = "2026-08-03.json"
    uncovered = "2026-08-04.json"
    # One UTC file spans two station days. The interval ending at local
    # midnight counts toward the earlier day.
    objects[base + covered] = json.dumps(
        {
            "rows": [
                {"at": "2026-08-03T06:00:00Z", "rain_mm": 1},
                {"at": "2026-08-03T06:05:00Z", "temperature_c": 10},
            ]
        }
    ).encode()
    objects[base + uncovered] = gzip.compress(
        json.dumps({"rows": [{"at": "2026-08-04T06:05:00Z", "rain_mm": 0}]}).encode()
    )
    receipts = {f"history/detail/{covered}": "old", f"history/detail/{uncovered}": "old"}

    assert expire_detail(client, "test-weather", "canones", "2026-09-01", receipts) == 1
    assert set(receipts) == {f"history/detail/{uncovered}"}
    assert objects[base + uncovered].startswith(b"\x1f\x8b")
    assert objects[base + covered] == EXPIRED_DETAIL
    assert merge_detail(json.loads(EXPIRED_DETAIL), {"rows": [{"rain_mm": 2}]}) == {"expired": True}
    assert expire_detail(client, "test-weather", "canones", "2026-09-01", receipts) == 0
    assert len(uploaded) == 1


def test_detail_expiry_leaves_a_concurrently_updated_object_intact(object_store):
    client, objects, _ = object_store
    key = "canones/history/detail/2026-08-03.json"
    objects["canones/history/daily.json"] = b'{"rows":[{"at":"2026-08-02T06:00:00Z","rain_mm":1}]}'
    objects[key] = b'{"rows":[{"at":"2026-08-03T06:00:00Z","rain_mm":1}]}'
    corrected = b'{"rows":[{"at":"2026-08-03T06:00:00Z","rain_mm":1,"temperature_c":10}]}'

    def change_before_retirement(**request):
        assert request["Key"] == key and request["IfMatch"]
        objects[key] = corrected
        raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")

    client.put_object = change_before_retirement
    receipts = {"history/detail/2026-08-03.json": "old"}
    assert expire_detail(client, "test-weather", "canones", "2026-09-01", receipts) == 0
    assert objects[key] == corrected
    assert receipts == {"history/detail/2026-08-03.json": "old"}
