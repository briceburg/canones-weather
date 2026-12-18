# Public observation data

The version 1 public feed contains one current snapshot and three chart history
snapshots. The existing bucket also holds dated public observations and daily
summaries for continuity after a collector replacement.

## Station identity

[`src/canones_weather/station.json`](../src/canones_weather/station.json) is the
shared source for the station ID, display name, and IANA time zone. The exporter,
publisher, sample generator, website build, and Pi configuration use it.

`canones` is the permanent station ID. It identifies the station independently of
its nickname; current observations use `station.id` and history uses `station_id`.
The publisher and dashboard validate that ID, never the display name.
`station.name` is descriptive metadata and may differ in older exported files.

A rename changes only `name` in the metadata file. Rebuild both sites and
reprovision the collector to publish the new name; retain the station ID,
deployment dataset ID, archive, URLs, and `canones/` storage prefix. No observations
need rewriting, and the JSON schema stays at version 1. Changing an ID or time
zone is a separate data/configuration change, not a rename. A replacement archive
still requires the dataset boundary described below.

## Current observations

Publish `canones/current.json`, matching the shape of
[the sample observation](../site/canones/data/sample/current.json):

- `schema_version`: `1`.
- `kind`: `live` for observations, `sample` for illustrative fixtures.
- `station`: ID, display name, and IANA time zone. This dashboard uses `canones`
  and `America/Denver`.
- `observed_at`: the observation's original RFC 3339 timestamp, with an offset.
  Do not substitute the upload time; reconnecting must not make old data fresh.
- `outdoor`: sensor source, whether mapping has been verified, and readings.
- `garage`: WN31 channel 1 provenance and `temperature_c`, when present in the feed.
- `deployment`: phase (`pilot` or `production`), a stable `dataset_id`, and a
  visitor-facing notice. Current and history must identify the same dataset.
  Pilot measurements carry an unverified source and a provisional-placement notice.

Units are explicit in field names: Celsius, percent, metres per second, degrees,
millimetres, watts per square metre, and UV index. `rain_today_mm` is the local-day
accumulation, not a lifetime counter. Keep unavailable readings as `null`, never
zero. The exporter prefers the WS90's measured daily counter, mapped to WeeWX's
standard `dayRain` field (last value, not an interval average). The gateway must
use the station time zone and a midnight daily reset. `rain_today_source` identifies
`ws90_daily_counter`, `complete_archive`, or `local_midnight_reset`; it is `null`
when the total is unavailable. Without the daily counter, the archive must cover
the local day with known rain values. The daily card can therefore show a measured
total while historical intervals remain missing. Site display units do not alter
stored values.

The source and verification fields describe provenance, not permission to upload
to Wunderground/CWOP. Those integrations need independently verified field mapping,
valid station metadata, and their own configuration. Sample data must never enter
production collection or network upload paths.

## Pressure

The optional `pressure` object in `current.json` and the history rows use hPa
(equivalent to mbar). The dashboard also displays inHg. `station_pressure_hpa`
is the measured GW3000 absolute pressure. WeeWX calculates
`sea_level_pressure_hpa` from station pressure, outdoor temperature and elevation,
and `altimeter_hpa` from station pressure and elevation. The current card
prefers sea-level pressure and labels its fallback to measured station pressure.
Use **Pressure → Station** for observations predating the derived values.

The current field `station_change_3h_hpa` compares measured station pressure
with the reading exactly three hours earlier. Either endpoint missing makes
the change unavailable. The dashboard labels changes smaller than 0.5 hPa
in magnitude as steady. Hourly and daily pressure summaries average available
archive values. Seasonal plots average reporting days. Older feeds may omit
pressure fields. Missing reductions remain blank even when station pressure
is available.

## Chart history

Publish the three snapshots under `canones/history/`. Each contains
`schema_version`, `kind`, `station_id`, `cadence`, `through`, `record_started_at`
(the first archived observation), and a `rows` array sorted by timestamp. Live
snapshots also carry the same `deployment` metadata as `current.json`.

| File | Window | `through` |
| --- | --- | --- |
| `recent.json` | Last 24 hours of five-minute observations | Latest archive observation |
| `hourly.json` | Last 30 days of hourly summaries | End of the last completed UTC hour |
| `daily.json` | Daily summaries for the full archive | End of the last completed station-local day |

[The synthetic fixtures](../site/canones/data/sample/history/) use this layout
with daily summaries beginning in January 2024.

Each row includes `at` and the fields below. Use `null` for missing readings.

| Field | Aggregation |
| --- | --- |
| `temperature_c` | Mean outdoor temperature |
| `garage_temperature_c` | Mean temperature from WN31 channel 1 |
| `garage_temperature_min_c`, `garage_temperature_max_c` | Garage interval extrema, included in hourly and daily rows |
| `humidity_pct` | Mean |
| `wind_speed_m_s` | Mean speed |
| `wind_gust_m_s` | Maximum observed gust |
| `rain_mm` | Interval total |
| `solar_w_m2` | Mean light-derived solar irradiance, including nighttime |
| `temperature_min_c`, `temperature_max_c` | Interval extrema, included in hourly and daily rows |

Older feeds can omit the garage fields. The exporter reads garage temperature
from WeeWX `extraTemp1`. Missing channel readings leave gaps in the chart.

Recent timestamps identify five-minute interval ends, matching the archive and
current observation. Hourly and daily timestamps identify interval starts.
Publish completed history intervals using WeeWX archive aggregates. Represent
missing intervals with timestamped rows of `null` values so gaps remain visible
in plots. The dashboard displays times in the station's time zone.

Pilot history can include documented GW3000 SD samples for missing intervals.
These samples retain their source and logged timestamps in the private archive.
See [outage recovery](disaster-recovery.md) for their coverage
and aggregation limitations.
The five-minute chart shows the measured temperature of each archive record.
Hourly and daily temperature charts show recorded lows and highs. See
[chart navigation](../site/README.md#charts) for preset and zoom behavior.

## Retained five-minute observations

Files under `canones/history/detail/YYYY-MM-DD.json` group actual archived
intervals by UTC end date. They use the same measurement fields as the
five-minute chart and keep their original interval-end timestamps. An absent
row represents a missing interval. A recovered row includes `source: "sd"`
and the original gateway sample time in `logged_at`. The publisher expires
dates outside the 90-day detail window once daily summaries in R2 cover
each measurement present in those files. A retired date returns
`{"expired":true}`.

The publisher extends public history across replacements and passes the
previous published observation time to SD recovery. Public history does not
contain the complete SQLite database.

## Serving and freshness

Serve JSON with `Content-Type: application/json` and public-read CORS. The
publisher checks for changed content every five minutes and publishes changed
history files before `current.json`. The five-minute snapshot and the current
observation share a watermark. Hourly and daily snapshots have independent
watermarks, and a recovery can change either file without advancing its
watermark. The dashboard revalidates the current observation and active chart
feed separately and keeps the last validated data for each. A reload revalidates
the displayed files and can pick up published gap repairs.

[Site configuration](../site/README.md) selects feeds by hostname and supports
sample/live modes plus local Pi snapshots. Production defaults to live data;
local previews default to samples. Current and history feeds must match the
selected mode. Live mode rejects sample envelopes and never silently substitutes
sample data. An observation older than 15 minutes is labeled
last-known data. Future timestamps are flagged. If a refresh fails, the previous
observation retains its original timestamp.

## Dataset boundaries

Keep pilot and verified datasets separate. The browser uses summary snapshots
matching the current observation’s dataset ID. Dated five-minute files match
the station and deployment phase so detail survives collector replacements.

## Seasonal comparisons

The Seasons view groups daily rows by meteorological season in America/Denver:
spring March–May, summer June–August, autumn September–November, and winter
December–February. Winter is labeled with both years. Monsoon compares June 15
through September 30 each year, following [NWS Albuquerque's designated window](https://www.weather.gov/abq/prepawaremonsoonhome). Actual monsoon onset varies.

These views average daily temperature highs and lows separately, average daily
means for humidity, wind speed, and solar irradiance, retain the peak gust, and
sum precipitation. Tooltips show coverage as a percentage of calendar days with
a reported value for each measurement. A reported zero counts toward coverage,
and a day with a value can itself be incomplete. Missing values stay missing,
and partial-season totals are never extrapolated. These are observations from
this station's dataset, not regional climate normals.

Spring wind comparisons use mean daily wind speed and maximum recorded gust.
Monsoon defaults to rainfall; other measurements remain selectable. Station
summaries use its daily JSON; reference sources are aggregated separately.

Solar comparisons use the WS90 light-derived irradiance estimate in W/m², including
nighttime readings. The WS90 measures light and UV, not cloud-cover percentage.
Clouds, smoke, shading, sun angle, and day length affect the signal. No cloudiness
percentage or sunshine duration is inferred from it. See [Ecowitt's sensor specifications](https://shop.ecowitt.com/collections/wifi-sensor/products/ws90).

## Reference feeds

Observed reference feeds publish independently of station feeds and website
builds. Keep reference readings separate from the local archive and weather-network
submissions. See [reference data](reference-data.md) for source methods, coverage,
and refreshes.
