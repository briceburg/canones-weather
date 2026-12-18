# Secco Spring station

| Setting | Value |
| --- | --- |
| Location | Cañones, New Mexico |
| Latitude, longitude | `36.149844, -106.445310` |
| Time zone | `America/Denver` |
| Outdoor array | Ecowitt WS90 |
| Gateway | GW3000, second-story room, Ethernet; address configured locally |
| WS90 mounting | Pole in a semi-open area, 17 ft (5.18 m) above ground |
| Ground elevation | [USGS estimate](https://epqs.nationalmap.gov/v1/json?x=-106.445310&y=36.149844&units=Meters&wkid=4326) of 2,147.07 m (7,044 ft) |
| GW3000 barometer | Approximately level with the WS90, about 7,061 ft (2,152 m) above sea level |
| Collector host | Raspberry Pi shared with radio-pad |

Report wind at the measured height without correction. WeeWX adds the
barometer’s estimated 17 ft offset to ground elevation for pressure calculations.
Steep terrain makes the ground estimate sensitive to GPS position.

## Collection requirements

Configure WeeWX for 20-second gateway polling and five-minute SQLite archive
records. Use standard aggregation: average temperatures, vector-aggregated wind
direction, maximum observed gust, and interval rain totals. Verify field mapping,
units, timestamps, and gust capture against the gateway observations.

The publisher checks for changed public snapshots every five minutes,
independently of website deployments. See the [public data contract](data.md)
for each snapshot's cadence.

## Satellite backhaul

Budget **64 kbit/s of available throughput in each direction** for the
five-minute publisher. It reads previous objects before uploading changes.
Measure peak traffic at local midnight when all history tiers can change.
Allow extra time for initial uploads and outage recovery.

## Sensor mapping

Use the WS90 for outdoor weather fields. A WN32 overrides WS90 temperature and
humidity in the gateway; use a WN31 auxiliary channel for garage readings instead.
Verify channel mapping and loss/fallback behavior using actual values, not sensor
IDs alone. The garage WN31 uses channel 1. Select **Garage** under **Chart
sources** in the dashboard’s Temperature view to plot its readings separately
from the outdoor station.

Wunderground and CWOP submissions require verified outdoor observations,
supported derived values, and valid station metadata. Keep upload services
disabled until mapping is verified; exclude indoor and garage temperatures.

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
   and timestamps before removing the pilot notice.
4. Configure Wunderground/CWOP station identities and credentials separately,
   and inspect the actual outbound fields before enabling submissions.

After activation, verify CWOP/MADIS station lookup and quality-control results,
and add the assigned public station links to this document. Follow
[publishing and discovery](publishing.md) for contribution and indexing details;
CWOP distribution is separate from enrollment in GHCN-Daily.
