"""Protect the boundary between the mixed archive and live network feeds."""

from queue import SimpleQueue
from types import SimpleNamespace

import pytest
import weewx

from canones_weather import networks


@pytest.mark.parametrize("uploader", [networks.Wunderground, networks.CWOP])
def test_live_rain_never_uses_history_or_bridges_a_gap(monkeypatch, uploader):
    now = 1_800_000_000
    monkeypatch.setattr(networks.time, "time", lambda: now)
    service = uploader(None, {})
    service.archive_queue = SimpleQueue()
    record = dict(
        dateTime=now,
        usUnits=weewx.METRICWX,
        interval=5,
        outTemp=1,
        outHumidity=40,
        rain=0.5,
        dayRain=100,
        inTemp=22,
        extraTemp1=12,
        soilTemp1=5,
    )
    event = SimpleNamespace(origin="software", record=record)
    service.new_archive_record(event)
    assert service.archive_queue.empty()

    for index in range(12):
        now += 300
        record["dateTime"] = now
        service.new_archive_record(event)
        data = service.archive_queue.get_nowait()
        assert not {"extraTemp1", "inTemp", "soilTemp1"} & data.keys()
        assert data["hourRain"] == (6 if index == 11 else None)
        assert data["rain24"] is None
        assert data["dayRain"] != 100

    now += 300
    record["dateTime"] = now
    event.origin = "hardware"
    service.new_archive_record(event)
    assert service.archive_queue.empty()
    now += 300
    record["dateTime"] = now
    event.origin = "software"
    service.new_archive_record(event)
    assert service.archive_queue.get_nowait()["hourRain"] is None
