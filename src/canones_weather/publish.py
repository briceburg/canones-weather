"""Publish changed weather snapshots to a bucket-scoped R2 destination."""

import argparse
import fcntl
import gzip
import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from canones_weather import station
from canones_weather.jsonio import load_snapshot, write_json
from canones_weather.station import HISTORY_FILES, instant, load_station, validate_live_feed

log = logging.getLogger(__name__)
EXPIRED_DETAIL = b'{"expired":true}'


def publishing_client(config):
    endpoint = urlsplit(config["endpoint_url"])
    if (
        endpoint.scheme != "https"
        or not endpoint.hostname
        or not endpoint.hostname.endswith(".r2.cloudflarestorage.com")
    ):
        raise ValueError("Publisher endpoint must be an R2 HTTPS origin")
    return boto3.client(
        "s3",
        endpoint_url=config["endpoint_url"],
        region_name="auto",
        config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 3}),
    )


def read_object(client, bucket, key):
    try:
        response = client.get_object(Bucket=bucket, Key=key)
    except ClientError as error:
        if error.response["Error"]["Code"] not in ("NoSuchKey", "404", "NotFound"):
            raise
        return None, {"IfNoneMatch": "*"}
    with response["Body"] as body:
        return load_snapshot(body.read()), {"IfMatch": response["ETag"]}


def compatible_history(previous, incoming):
    if previous is None:
        return
    for key in ("schema_version", "kind", "station_id"):
        if previous[key] != incoming[key]:
            raise ValueError("Stored history does not match the incoming station feed")
    if previous["verified"] is not incoming["verified"]:
        raise ValueError("Stored history belongs to a different verification status")


def measurement_fields(row):
    return {key for key, value in row.items() if value is not None and key not in ("at", "source", "logged_at")}


def has_readings(row):
    return bool(measurement_fields(row))


def merge_history(previous, incoming, first):
    compatible_history(previous, incoming)
    if previous is None:
        return incoming
    cadence = incoming["cadence"]
    if previous["cadence"] != cadence or instant(previous["through"]) > instant(incoming["through"]):
        raise ValueError("Stored history is newer than the incoming feed or has a different cadence")
    rows = {instant(row["at"]): row for row in previous["rows"]}
    zone = ZoneInfo(load_station()["timezone"])
    first_day = first.astimezone(zone).date()
    for row in incoming["rows"]:
        stamp = instant(row["at"])
        if stamp in rows and has_readings(rows[stamp]):
            partial = stamp < first and (
                (cadence == "daily" and stamp.astimezone(zone).date() == first_day)
                or (cadence == "hourly" and first < stamp + timedelta(hours=1))
            )
            if not has_readings(row) or partial:
                continue
        rows[stamp] = row
    through = instant(incoming["through"])
    blanks = dict.fromkeys(key for row in rows.values() for key in row if key != "at")
    if cadence in ("recent", "hourly"):
        recent = cadence == "recent"
        step = timedelta(seconds=station.ARCHIVE_INTERVAL) if recent else timedelta(hours=1)
        # Recent rows mark interval ends, hourly rows mark interval starts.
        stop = through + step if recent else through
        cutoff = stop - timedelta(days=1 if recent else station.HOURLY_HISTORY_DAYS)
        rows = {stamp: row for stamp, row in rows.items() if stamp >= cutoff}
        stamp = min(rows, default=stop)
        while stamp < stop:
            rows.setdefault(stamp, {"at": stamp.isoformat().replace("+00:00", "Z"), **blanks})
            stamp += step
    elif rows:
        # Keep days with no surviving observations visible across archive replacements.
        day = min(rows).astimezone(zone).date()
        stop = through.astimezone(zone).date()
        while day < stop:
            stamp = datetime.combine(day, datetime.min.time(), zone).astimezone(timezone.utc)
            rows.setdefault(stamp, {"at": stamp.isoformat().replace("+00:00", "Z"), **blanks})
            day += timedelta(days=1)
    return {**incoming, "rows": [rows[stamp] for stamp in sorted(rows)]}


def merge_detail(previous, incoming):
    if previous == {"expired": True}:
        return previous
    compatible_history(previous, incoming)
    if previous is None:
        return incoming
    if previous["date"] != incoming["date"]:
        raise ValueError("Stored detail is for a different date")
    rows = {instant(row["at"]): row for row in previous["rows"]}
    for row in incoming["rows"]:
        stamp = instant(row["at"])
        old = rows.get(stamp)
        if old is None or (has_readings(row) and (old.get("source") == "sd" or row.get("source") != "sd")):
            rows[stamp] = row
    return {**incoming, "rows": [rows[stamp] for stamp in sorted(rows)]}


def expire_detail(client, bucket, prefix, cutoff, receipts):
    """Retire covered detail with a conditional write, keeping the key sealed."""
    base = f"{prefix}/history/detail/"
    zone = ZoneInfo(load_station()["timezone"])
    covered = None
    expired = retained = 0
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=base):
        for item in page.get("Contents", ()):
            # Valid detail envelopes are larger than the retired marker.
            if item["Size"] == len(EXPIRED_DETAIL):
                continue
            key = item["Key"]
            name = key.removeprefix(base)
            try:
                day = date.fromisoformat(name.removesuffix(".json"))
            except ValueError:
                continue
            if name != f"{day.isoformat()}.json" or day.isoformat() >= cutoff:
                continue
            if covered is None:
                daily, _ = read_object(client, bucket, f"{prefix}/{HISTORY_FILES['daily']}")
                covered = {
                    instant(row["at"]).astimezone(zone).date(): measurement_fields(row)
                    for row in (daily or {}).get("rows", [])
                }
            detail, condition = read_object(client, bucket, key)
            rows = (detail or {}).get("rows")
            if rows and all(
                measurement_fields(row)
                <= covered.get((instant(row["at"]).astimezone(zone) - timedelta(microseconds=1)).date(), set())
                for row in rows
            ):
                # R2 offers atomic If-Match on PUT. A marker also prevents a
                # stale publisher from recreating this date after retirement.
                try:
                    client.put_object(
                        Bucket=bucket, Key=key, Body=EXPIRED_DETAIL, ContentType="application/json", **condition
                    )
                except ClientError as error:
                    if error.response["Error"]["Code"] != "PreconditionFailed":
                        raise
                    retained += 1
                    continue
                receipts.pop(f"history/detail/{name}", None)
                expired += 1
            else:
                retained += 1
    if retained:
        log.info("Retained %d detail files outside the window for the next retention check", retained)
    return expired


def publish(config, *, state_dir):
    root = Path(config["source_root"])
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{config['key_prefix'].strip('/')}/v{station.SCHEMA_VERSION}"
    bucket = config["bucket"]
    destination = [config["endpoint_url"], bucket, prefix]
    receipt = state_dir / (sha256(json.dumps(destination).encode()).hexdigest() + ".json")
    with receipt.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # The collector commits current last. Read it first, then reject newer data.
        current = json.loads((root / "current.json").read_bytes())
        histories = {name: json.loads((root / name).read_bytes()) for name in HISTORY_FILES.values()}
        validate_live_feed({**histories, "current.json": current})
        observed_at = instant(current["observed_at"])
        generation = current["generation_started_at"]
        first = instant(generation)
        detail_prefix = "history/detail/"
        cutoff = (
            observed_at.astimezone(timezone.utc).date() - timedelta(days=station.HISTORY_RETENTION_DAYS)
        ).isoformat()
        try:
            receipts = json.loads(receipt.read_bytes())
        except (FileNotFoundError, ValueError):
            receipts = {}
        if not isinstance(receipts, dict):
            receipts = {}

        detail = {}
        for path in sorted((root / detail_prefix).glob("????-??-??.json")):
            if path.stem < cutoff:
                continue
            name = detail_prefix + path.name
            body = path.read_bytes()
            digest = sha256(body).hexdigest()
            if receipts.get(name) == digest:
                continue
            data = json.loads(body)
            if data["generation_started_at"] != generation:
                continue
            station.validate_rows(data["rows"])
            if (
                data["schema_version"] != station.SCHEMA_VERSION
                or data["verified"] is not current["verified"]
                or data["kind"] != "live"
                or data["station_id"] != current["station"]["id"]
                or data["date"] != path.stem
                or any(instant(row["at"]) > observed_at or row["at"][:10] != path.stem for row in data["rows"])
            ):
                raise ValueError("Archive detail does not match the station, observation time, or date")
            detail[name] = (data, digest)

        client = publishing_client(config)
        current_key = f"{prefix}/current.json"
        previous_current, current_condition = read_object(client, bucket, current_key)
        if previous_current:
            if previous_current["station"]["id"] != current["station"]["id"]:
                raise ValueError("Stored observations belong to a different station")
            if (
                previous_current["schema_version"] != station.SCHEMA_VERSION
                or previous_current["verified"] is not current["verified"]
            ):
                raise ValueError("Stored observations belong to a different verification status")
            if instant(previous_current["observed_at"]) > observed_at:
                raise ValueError("Stored observations are newer than the local feed")
        boundary_file = state_dir / "recovery-boundary.json"
        if previous_current and previous_current["generation_started_at"] != generation:
            previous_at = previous_current["observed_at"]
            if instant(previous_at) < first:
                write_json(
                    boundary_file,
                    {"generation_started_at": generation, "previous_at": previous_at},
                    if_changed=True,
                )
        archive_start = current["record_started_at"]
        # An interrupted upload can leave durable history without current.json.
        prior = previous_current
        if prior is None:
            daily = HISTORY_FILES["daily"]
            prior, _ = read_object(client, bucket, f"{prefix}/{daily}")
            compatible_history(prior, histories[daily])
        if prior:
            archive_start = min(archive_start, prior["record_started_at"], key=instant)
        current["record_started_at"] = archive_start

        uploaded = expired = 0

        def put(name, data, condition):
            nonlocal uploaded
            body = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
            if name.startswith("history/"):
                body = gzip.compress(body, compresslevel=6, mtime=0)
                condition = {**condition, "ContentEncoding": "gzip"}
            client.put_object(
                Bucket=bucket,
                Key=f"{prefix}/{name}",
                Body=body,
                ContentType="application/json",
                CacheControl="public, max-age=60",
                **condition,
            )
            uploaded += 1
            log.debug("Published %s for dataset %s", name, generation)

        for name, data in histories.items():
            data["record_started_at"] = archive_start
        history_objects = {
            name: (data, sha256(json.dumps(data, sort_keys=True).encode()).hexdigest())
            for name, data in histories.items()
        }
        for name, (data, digest) in {**detail, **history_objects}.items():
            if receipts.get(name) == digest:
                continue
            previous, condition = read_object(client, bucket, f"{prefix}/{name}")
            merged = merge_detail(previous, data) if name in detail else merge_history(previous, data, first)
            if merged != previous:
                if previous and not merged.get("expired"):
                    station.validate_rows(merged["rows"], summary=data.get("cadence") in ("daily", "hourly"))
                put(name, merged, condition)
            receipts[name] = digest
            write_json(receipt, receipts)

        if current != previous_current:
            put("current.json", current, current_condition)

        # Expiration follows the observation date and runs only after a successful publish.
        if receipts.get("detail_cutoff") != cutoff:
            expired = expire_detail(client, bucket, prefix, cutoff, receipts)
            receipts["detail_cutoff"] = cutoff
            write_json(receipt, receipts)

        if uploaded or expired:
            log.info(
                "R2 publication complete through %s: %d objects uploaded, %d expired",
                current["observed_at"],
                uploaded,
                expired,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument(
        "--state-dir", type=Path, default=os.getenv("STATE_DIRECTORY"), help="Private directory for upload receipts"
    )
    args = parser.parse_args()
    if args.state_dir is None:
        parser.error("set --state-dir when running outside the publisher service")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("botocore.credentials").setLevel(logging.WARNING)
    try:
        publish(json.loads(args.config.read_text()), state_dir=args.state_dir)
    except ClientError as error:
        code = error.response["Error"]["Code"]
        if code in ("SignatureDoesNotMatch", "InvalidAccessKeyId", "AccessDenied"):
            log.error("R2 rejected %s (%s). Check the publisher key and bucket permissions", error.operation_name, code)
        else:
            log.error("R2 %s failed (%s)", error.operation_name, code)
        raise SystemExit(1) from None
    except BotoCoreError as error:
        log.error("R2 publication failed (%s)", type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
