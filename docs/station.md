# Secco Spring station

| Setting | Value |
| --- | --- |
| Location | Cañones, New Mexico |
| Latitude, longitude | `36.149844, -106.445310` |
| Time zone | `America/Denver` |
| Outdoor array | Ecowitt WS90 |
| Gateway | GW3000, second-story room, Ethernet; address configured locally |
| WS90 mounting | Pole in a semi-open area, 17 ft (5.18 m) above ground, aligned approximately to true north |
| Ground elevation | [USGS estimate](https://epqs.nationalmap.gov/v1/json?x=-106.445310&y=36.149844&units=Meters&wkid=4326) of 2,147.07 m (7,044 ft) |
| GW3000 barometer | Approximately level with the WS90, about 7,061 ft (2,152 m) above sea level |
| Collector host | Raspberry Pi shared with radio-pad |
| Weather Underground | [Secco Spring · KNMCAONE4](https://www.wunderground.com/dashboard/pws/KNMCAONE4) |

Report wind at the measured height without correction. Steep terrain makes
ground estimates sensitive to GPS position. Weather Underground lists 7,077 ft
from its map pin. WeeWX uses ground elevation plus the barometer’s 17 ft
offset to calculate sea-level pressure.

## Collection requirements

Configure WeeWX for five-second gateway polling and five-minute SQLite archive
records. Use standard aggregation: average temperatures, vector-aggregated wind
direction, maximum observed gust, and interval rain totals. Verify field mapping,
units, timestamps, and gust capture against the gateway observations.

The [WS90](https://oss.ecowitt.net/uploads/20251226/WS90%20Manual.pdf#page=23)
samples wind every two seconds and transmits about every 8.8 seconds. The
[gateway API](https://oss.ecowitt.net/uploads/20260109/HTTP%20API%20interface%20Protocol%20%28Generic%29-%28V1.0.5-2025-10-08%29%20.pdf#page=3)
reports the latest wind and a rolling gust. Polls can repeat a report. Wind
statistics summarize gateway readings and cannot recover every sensor sample.

The publisher checks for changed public snapshots every five minutes,
independently of website deployments. See the [public data contract](data.md)
for each snapshot's cadence.

## Satellite backhaul

Budget **64 kbit/s of available throughput in each direction** for the
five-minute publisher. It reads previous objects before uploading changes.
Measure peak traffic at local midnight when all history tiers can change.
Allow extra time for initial uploads and outage recovery.

## Sensor mapping

The first record with separate WS90 outdoor and WN31 garage readings ends
December 1, 2026 at 7:35 PM MST. Earlier station temperatures and humidity
include the garage WN32, which overrides the WS90. Keep the WN31 on channel 1.
Verify channel mapping and fallback behavior with actual readings during
sensor loss.

## Gateway SD logging

Configure the GW3000 to log every five minutes. The Pi needs gateway HTTP on
port 80 for the file list and TCP port 81 for downloads. See the
[GW3000 SD-card manual](https://oss.ecowitt.net/uploads/20260320/GW3000Manual.pdf#page=72)
and the [disaster recovery runbook](disaster-recovery.md).

The gateway records Garage in `CH1 Temperature` and `CH1 Humidity` in its
auxiliary CSV. Recovery keeps the matched sample's filename and timestamp in
`canones_recovery_garage`. Primary records use `canones_recovery`. SD solar
values already in W/m² bypass the live lux correction.

## Commissioning

1. Mount the WS90 in its permanent location and confirm the garage WN31 is on channel 1.
2. Validate primary temperature/humidity, channel mapping, sensor-loss behavior,
   rainfall, wind, elevation, and pressure configuration.
3. Keep verified observations in a separate dataset. Confirm its public values
   and timestamps before marking sensor sources as verified.
4. Inspect outbound fields for each network. Exclude unverified, recovered,
   reference, garage and indoor readings. Follow [publishing and discovery](publishing.md)
   for registration and verification.
