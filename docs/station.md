# Secco Spring station

| Setting | Value |
| --- | --- |
| Location | Cañones, New Mexico |
| Latitude, longitude | `36.149844, -106.445310` |
| Time zone | `America/Denver` |
| Outdoor array | Ecowitt WS90 |
| Gateway | GW3000, second-story room, Ethernet; address configured locally |
| WS90 mounting | Pole in a semi-open area, 17 ft (5.18 m) above ground |
| Ground elevation | About 7,044 ft (2,147 m) at the station coordinates |
| GW3000 barometer | Approximately level with the WS90, about 7,061 ft (2,152 m) above sea level |
| Collector host | Raspberry Pi shared with radio-pad |

Report wind at its measured mounting height and exposure; do not apply an
assumed height correction. The [USGS terrain estimate](https://epqs.nationalmap.gov/v1/json?x=-106.445310&y=36.149844&units=Meters&wkid=4326)
is 2,147.07 m. A ground-level device reported 2,144 m. Steep terrain makes
the estimate sensitive to horizontal position. Neither value is surveyed.

Use ground elevation for station registration where requested. WeeWX adds
the estimated GW3000 offset of 17 ft to ground elevation for pressure
calculations. The offset describes the barometer relative to the ground at
the station coordinates, regardless of the ground level at the house.

## Collection requirements

Configure WeeWX for 20-second gateway polling and five-minute SQLite archive
records. Use standard aggregation: average temperatures, vector-aggregated wind
direction, maximum observed gust, and interval rain totals. Verify field mapping,
units, timestamps, and gust capture against the gateway observations.

The publisher checks for changed public snapshots every five minutes,
independently of website deployments. See the [public data contract](data.md)
for each snapshot's cadence.

## Satellite backhaul

Allow **64 kbit/s of sustained available throughput in each direction** for
the WS90 and Garage WN31 at the five-minute publishing cadence. Size for the
heaviest scheduled publish, when the recent feed, almost a full UTC day of
detail, the hourly feed, and the daily history can all change in the same
cycle. The publisher downloads prior objects before it merges and uploads
them, so budget for both directions.

| Additional temperature-only channels | Estimated peak gzip payload per direction after ten years | Recommended available throughput per direction |
| --- | ---: | ---: |
| 0 | 250 kB | 64 kbit/s |
| 4 | 420 kB | 128 kbit/s |
| 10 | 680 kB | 256 kbit/s |

For planning, use `250 + 43 × added channels` kB per direction. This
extrapolates measured gzip sizes to a full 30-day hourly window, about 3,650
daily rows, and two full five-minute windows. The per-channel estimate adds
one temperature in each five-minute record and average, minimum, and maximum
in each summary. Use measured sizes for sensors that publish more fields.
The payload-only floor for a five-minute slot is
`8 × (download kB + upload kB) / 300` kbit/s when the transfers are serial
and the rates are symmetric. The recommendations leave most of the slot
available for request latency, retries, and variation. They use available
throughput at the Pi after other traffic, regardless of the plan's advertised
speed. First-time uploads, conversion of plain objects, and recovery after
an outage can take longer than one slot.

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

### Comparison sensors

Keep a shaded, ventilated exterior WN31 on a separate auxiliary channel from
Garage. Compare concurrent readings across sun, overnight cooling and wind
conditions. Keep WS90 as the primary outdoor source. The WS90 measures wind
ultrasonically and rain with a piezoelectric sensor. A level WH40H can provide
independent tipping-bucket totals. Record exposure, maintenance, outages,
resets, rates and totals across several storms before adjusting any gains.
Keep the two rain series separate and retain the WS90 piezo mapping for
submissions. See [rain validation](https://github.com/briceburg/canones-weather/issues/7).
