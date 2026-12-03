# Secco Spring station

| Setting | Value |
| --- | --- |
| Location | Cañones, New Mexico |
| Latitude, longitude | `36.150028, -106.445500` |
| Time zone | `America/Denver` |
| Outdoor array | Ecowitt WS90 |
| Gateway | GW3000, second-story room, Ethernet; address configured locally |
| WS90 mounting | Pole in a small clearing, about 16 ft (4.9 m) above ground |
| Ground elevation | 7,060 ft (2,151.888 m); distinct from mounting height |
| Collector host | Raspberry Pi shared with radio-pad |

Report wind at its measured mounting height and exposure; do not apply an
assumed height correction. Ground elevation is required for pressure calibration
and weather-network station metadata.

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

## Outages and recovery

The GW3000 SD card and WeeWX archive are both configured for five-minute logging.
WeeWX polls live data every 20 seconds. The gateway can start its five-minute
cycle on a different minute from the WeeWX archive. The card records independently
of the Pi while the gateway has power and receives sensor data. It cannot recover
readings from before recording began or while power or reception was lost. See
[disaster recovery](disaster-recovery.md) for R2 retention and outage behavior.

The [SD recovery timer](../deploy/raspberry-pi/README.md#recover-missing-pilot-observations)
can fill absent records within the latest 90 days of pilot history after live
collection resumes. It reads primary monthly files such as `YYYYMMA.csv` and
requires agreement between the local and epoch timestamps. A sample can fill the
nearest WeeWX archive boundary within two minutes. If multiple primary samples
qualify for the same interval, recovery leaves the gap. Existing archive rows
take precedence. WeeWX's built-in startup catch-up remains disabled.

The gateway also writes monthly auxiliary files such as
`YYYYMMAllsensors_A.csv`. These contain the WN31 garage readings in
`CH1 Temperature` and `CH1 Humidity` when channel 1 is reporting. Recovery
includes these fields when a unique auxiliary sample and the primary sample
share the same original logging minute. It preserves the auxiliary filename and timestamp in
`canones_recovery_garage`.

SD samples use the units in the CSV header. Solar radiation already in W/m²
bypasses the live lux correction. Rain stays missing because counter differences
can overlap rainfall already recorded across an outage. Recovered samples
contribute to the usual summaries and may differ from the live polling
aggregates. The private archive records their origin in `canones_recovery`.

SD recovery needs gateway HTTP on port 80 for the file list and TCP port 81 for
downloads. The Pi can use its LAN connection for both. See the
[GW3000 SD-card manual](https://oss.ecowitt.net/uploads/20260320/GW3000Manual.pdf#page=72).

During internet outages, collection should continue while the Pi, gateway, LAN,
and sensor reception remain available. Compare archive and export observation
timestamps with collector and publisher logs to distinguish collection gaps from
delayed uploads. See the [disaster recovery runbook](disaster-recovery.md) for
outage scenarios, archive backups, and restore checks.

## Commissioning

1. Mount the WS90 in its permanent location and confirm the garage WN31 is on channel 1.
2. Validate primary temperature/humidity, channel mapping, sensor-loss behavior,
   rainfall, wind, elevation, and pressure configuration.
3. Take an off-device pilot backup and preserve its archive. Start a separate
   commissioned archive and dataset; do not backfill it with unverified pilot data.
4. Publish the new dataset at the existing URLs and verify its public values and
   timestamps. Remove the pilot notice only with verified sensor provenance.
5. Configure Wunderground/CWOP station identities and credentials separately,
   and inspect the actual outbound fields before enabling submissions.

After activation, verify CWOP/MADIS station lookup and quality-control results,
and add the assigned public station links to this document. Follow
[publishing and discovery](publishing.md) for contribution and indexing details;
CWOP distribution is separate from enrollment in GHCN-Daily.
