"""Limit WeeWX network submissions to live, commissioned archive intervals."""

import math
import time
from collections import deque

import weewx.accum
import weewx.restx
from weeutil.weeutil import startOfDay

from canones_weather.station import ARCHIVE_INTERVAL as STEP

SLOTS_PER_HOUR = 3600 // STEP
WS90_REPORT_SECONDS = 8.8
COMMON = ("outTemp", "outHumidity", "radiation")


def readings(record, fields):
    return {key: record[key] for key in fields if record.get(key) is not None and math.isfinite(record[key])}


class LiveArchive:
    """Filter before handing records to either built-in upload thread."""

    def __init__(self, engine, config_dict):
        self.started = time.time()
        self.last = 0
        self.rain = deque(maxlen=25 * SLOTS_PER_HOUR)
        self.wind = deque()
        super().__init__(engine, config_dict)
        if hasattr(self, "archive_queue"):
            self.bind(weewx.NEW_LOOP_PACKET, self.capture_wind)

    def capture_wind(self, event):
        packet = event.packet
        if packet["usUnits"] != weewx.METRICWX:
            return
        stamp = packet["dateTime"]
        # WeeWX collects more packets before it delivers the previous archive.
        while self.wind and self.wind[0][0] <= stamp - self.wind_seconds - STEP:
            self.wind.popleft()
        self.wind.append((stamp, readings(packet, ("windSpeed", "windDir", "windGust"))))

    def wind_window(self, end, seconds):
        # Reject gaps long enough to miss a WS90 transmission. Repeated polls
        # represent time at the reported value, not independent sensor readings.
        last = end - seconds
        if self.started > last:
            return []
        samples = []
        for stamp, wind in self.wind:
            if last < stamp <= end:
                if stamp - last > WS90_REPORT_SECONDS:
                    return []
                samples.append(wind)
                last = stamp
        return samples if end - last <= WS90_REPORT_SECONDS else []

    def new_archive_record(self, event):
        if getattr(event, "origin", None) != "software":
            return
        record = event.record
        end = record["dateTime"]
        if (
            record["usUnits"] != weewx.METRICWX
            or record["interval"] * 60 != STEP
            or end - STEP < self.started
            or end <= self.last
            or not 0 <= time.time() - end < STEP
        ):
            return

        data = self.observations(record)
        if "outTemp" not in data or not 0 < data.get("outHumidity", 0) <= 100:
            return

        amount = record.get("rain")
        valid_rain = amount is not None and math.isfinite(amount) and amount >= 0
        if end != self.last + STEP or not valid_rain:
            self.rain.clear()
        if valid_rain:
            self.rain.append(amount)
        self.last = end

        # Explicit None prevents WeeWX from filling gaps from the mixed archive.
        values = list(self.rain)
        day_slots = (end - startOfDay(end)) // STEP
        for field, slots in (("hourRain", SLOTS_PER_HOUR), ("rain24", 24 * SLOTS_PER_HOUR), ("dayRain", day_slots)):
            data[field] = sum(values[-slots:]) if slots and len(values) >= slots else None
        data.update(dateTime=end, usUnits=weewx.METRICWX)
        self.archive_queue.put(data)


class Wunderground(LiveArchive, weewx.restx.StdWunderground):
    wind_seconds = WS90_REPORT_SECONDS

    def observations(self, record):
        data = readings(record, COMMON + ("barometer", "dewpoint", "UV", "windGust"))
        recent = self.wind_window(record["dateTime"], self.wind_seconds)
        if recent and "windSpeed" in recent[-1]:
            data.update(readings(recent[-1], ("windSpeed", "windDir")))
        return data


class CWOP(LiveArchive, weewx.restx.StdCWOP):
    wind_seconds = 600

    def observations(self, record):
        data = readings(record, COMMON + ("altimeter",))
        end = record["dateTime"]
        winds = self.wind_window(end, 120)
        if winds and all("windSpeed" in wind for wind in winds):
            mean = weewx.accum.VecStats()
            for wind in winds:
                mean.addSum((wind["windSpeed"], wind.get("windDir")))
            data["windSpeed"] = mean.avg
            # Report north as 360. Calm or cancelling vectors have no bearing.
            if mean.dirsumtime == mean.count and mean.vec_avg > 1e-9:
                data["windDir"] = round(mean.vec_dir) or 360
        gusts = self.wind_window(end, self.wind_seconds)
        if gusts and all("windGust" in wind for wind in gusts):
            data["windGust"] = max(wind["windGust"] for wind in gusts)
        return data
