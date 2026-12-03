"""Shared fixtures for publishing to an isolated object store."""

from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import pytest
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
        return [
            {
                "Contents": [
                    {"Key": key, "Size": len(body)}
                    for key, body in objects.items()
                    if key.startswith(request["Prefix"])
                ]
            }
        ]

    client = SimpleNamespace(
        get_object=get_object,
        put_object=put_object,
        get_paginator=lambda _: SimpleNamespace(paginate=paginate),
    )
    monkeypatch.setattr("canones_weather.publish.publishing_client", lambda _: client)
    return client, objects, uploaded
