"""Shared fixtures for isolated station archives and publishing."""

import time
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import pytest
import weewx.manager
import weewx.schemas.wview_extended
from botocore.exceptions import ClientError


@pytest.fixture
def object_store(monkeypatch):
    objects = {}
    uploaded = []

    def get_object(*, Bucket, Key):
        if Key not in objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        body = objects[Key]
        return {"Body": BytesIO(body), "ETag": sha256(body).hexdigest()}

    def put_object(**request):
        key = request["Key"]
        if "IfNoneMatch" in request:
            assert request["IfNoneMatch"] == "*" and key not in objects
        else:
            assert request["IfMatch"] == sha256(objects[key]).hexdigest()
        objects[key] = request["Body"]
        uploaded.append(request)

    def paginate(**request):
        contents = [
            {"Key": key, "Size": len(body)} for key, body in objects.items() if key.startswith(request["Prefix"])
        ]
        return [{"Contents": contents}]

    client = SimpleNamespace(
        get_object=get_object,
        put_object=put_object,
        get_paginator=lambda _: SimpleNamespace(paginate=paginate),
    )
    monkeypatch.setattr("canones_weather.publish.publishing_client", lambda _: client)
    return client, objects, uploaded


@pytest.fixture
def station_timezone(monkeypatch):
    try:
        with monkeypatch.context() as patch:
            patch.setenv("TZ", "America/Denver")
            time.tzset()
            yield
    finally:
        time.tzset()


@pytest.fixture
def database(tmp_path):
    return {"driver": "weedb.sqlite", "database_name": str(tmp_path / "archive.sdb")}


@pytest.fixture
def open_archive(station_timezone):
    def create(database):
        return weewx.manager.DaySummaryManager.open_with_create(database, schema=weewx.schemas.wview_extended.schema)

    return create
