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


def test_wind_windows_ignore_delayed_archive_and_missing_polls(monkeypatch):
    end = 1_800_000_000
    monkeypatch.setattr(networks.time, "time", lambda: end - 900)
    wu, cwop = networks.Wunderground(None, {}), networks.CWOP(None, {})
    archive = dict(dateTime=end, windSpeed=1, windDir=90, windGust=5)
    for offset in range(-600, 16, 5):
        # A peak before the five-minute archive and a stronger one just after it.
        gust = 12 if offset <= -600 or offset > 0 else 8 if offset == -480 else 5
        packet = dict(
            dateTime=end + offset,
            usUnits=weewx.METRICWX,
            windGust=gust,
            windSpeed=2 if -120 < offset <= 0 else 4,
            windDir=350 if offset <= -60 else 10,
        )
        for service in (wu, cwop):
            service.capture_wind(SimpleNamespace(packet=packet))
    assert wu.observations(archive) == {"windSpeed": 2, "windDir": 10, "windGust": 5}
    assert cwop.observations(archive) == {"windSpeed": 2, "windDir": 360, "windGust": 8}

    # A missed poll inside the gust window must not invalidate the later mean.
    for offset in range(25, 301, 5):
        cwop.capture_wind(SimpleNamespace(packet=dict(packet, dateTime=end + offset)))
    archive["dateTime"] += 300
    assert cwop.observations(archive) == {"windSpeed": 4, "windDir": 10}
    assert wu.observations(archive) == {"windGust": 5}
