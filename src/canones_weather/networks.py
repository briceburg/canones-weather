"""Limit WeeWX network submissions to live, commissioned archive intervals."""

import math
import time
from collections import deque

import weewx.restx
from weeutil.weeutil import startOfDay

from canones_weather.station import ARCHIVE_INTERVAL as STEP

SLOTS_PER_HOUR = 3600 // STEP
FIELDS = (
    "outTemp",
    "outHumidity",
    "dewpoint",
    "barometer",
    "altimeter",
    "windSpeed",
    "windDir",
    "windGust",
    "radiation",
    "UV",
)


class LiveArchive:
    """Filter before handing records to either built-in upload thread."""

    def __init__(self, engine, config_dict):
        self.started = time.time()
        self.last = 0
        self.rain = deque(maxlen=25 * SLOTS_PER_HOUR)
        super().__init__(engine, config_dict)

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

        data = {key: record[key] for key in FIELDS if record.get(key) is not None and math.isfinite(record[key])}
        if "outTemp" not in data or not 0 < data.get("outHumidity", 0) <= 100:
            return

        amount = record.get("rain")
        valid_rain = amount is not None and math.isfinite(amount) and amount >= 0
        if end != self.last + STEP or not valid_rain:
            self.rain.clear()
        if valid_rain:
            self.rain.append(amount)
        self.last = end

        # Explicit None prevents RESTThread from filling gaps from the mixed
        # pilot/recovery database. Wait for complete live windows after restart.
        values = list(self.rain)
        day_slots = (end - startOfDay(end)) // STEP
        for field, slots in (("hourRain", SLOTS_PER_HOUR), ("rain24", 24 * SLOTS_PER_HOUR), ("dayRain", day_slots)):
            data[field] = sum(values[-slots:]) if slots and len(values) >= slots else None
        data.update(dateTime=end, usUnits=weewx.METRICWX)
        self.archive_queue.put(data)


class Wunderground(LiveArchive, weewx.restx.StdWunderground):
    pass


class CWOP(LiveArchive, weewx.restx.StdCWOP):
    pass
