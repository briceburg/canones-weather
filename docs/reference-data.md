# Regional reference history

Choose a comparison under **Chart sources**. From 24h (station only) or an
incompatible view, selection opens 7d for hourly data or 30d for daily data.
Daily sources also support 1yr, All history, Seasons and Monsoon. Presets clear
incompatible selections. After other range or measurement changes, use the
arrow beside a hidden source to open a compatible period.

References never backfill local conditions, WeeWX or weather-network submissions.
Sample mode overlays real references on a labeled synthetic station series with
an illustrative archive start. Switch to Live for hourly feeds outside the fixed
sample window.

## Station locations

Station names link to the observing sites on OpenStreetMap.

| Station | Data source | Elevation |
| --- | --- | --- |
| [Abiquiu Dam, NM][abiquiu-map] (USC00290041) | NOAA daily observations with same-station RCC-ACIS reports, about 10.2 km / 6.3 mi away | 1,944.6 m |
| [Valles Caldera, NM][valles-map] (USW00003062) | NOAA USCRN daily and hourly observations at Los Alamos 13 W, about 33 km / 21 mi away | 2,656.6 m |
| [Albuquerque airport, NM][albuquerque-map] (USW00023050) | NOAA daily observations | 1,618.5 m |
| [Santa Fe airport, NM][santa-fe-map] (USW00023049) | NOAA daily observations, about 68 km / 42 mi away | 1,916.3 m |
| [Gila Hot Springs, NM][gila-hot-springs-map] (USC00293530) | RCC-ACIS cooperative station observations about 48 km / 30 mi north of Silver City. Recent reports may be preliminary. | 1,717.9 m |
| [Downtown Charleston, SC][charleston-map] (USW00013782) | NOAA daily observations | 3 m |
| [Crozier, VA][crozier-map] (USC00442142) | RCC-ACIS cooperative station observations. Recent reports may be preliminary. | 85.3 m |
| [Bodega Marine Laboratory, CA][bodega-map] (USW00093245) | NOAA U.S. Climate Reference Network daily and hourly observations, coastal Sonoma County | 19.2 m |
| [Milwaukee Mitchell Airport, WI][milwaukee-map] (USW00014839) | NOAA daily observations in the Lake Michigan region | 203.3 m |
| [Port de Sóller, Mallorca][soller-map] (B051A) | AEMET OpenData daily observations from September 2020 in the exported record | 5 m |
| [Secco Spring, NM][secco-map] | Local observations with sensor sources in JSON | 2,147 m |

[abiquiu-map]: https://www.openstreetmap.org/?mlat=36.2403&mlon=-106.4278#map=14/36.2403/-106.4278
[valles-map]: https://www.openstreetmap.org/?mlat=35.8584&mlon=-106.5214#map=14/35.8584/-106.5214
[albuquerque-map]: https://www.openstreetmap.org/?mlat=35.0419&mlon=-106.6156#map=14/35.0419/-106.6156
[santa-fe-map]: https://www.openstreetmap.org/?mlat=35.6108&mlon=-106.0958#map=14/35.6108/-106.0958
[gila-hot-springs-map]: https://www.openstreetmap.org/?mlat=33.1975&mlon=-108.2075#map=14/33.1975/-108.2075
[charleston-map]: https://www.openstreetmap.org/?mlat=32.7750&mlon=-79.9239#map=14/32.7750/-79.9239
[crozier-map]: https://www.openstreetmap.org/?mlat=37.6664&mlon=-77.8769#map=14/37.6664/-77.8769
[bodega-map]: https://www.openstreetmap.org/?mlat=38.3208&mlon=-123.0747#map=14/38.3208/-123.0747
[milwaukee-map]: https://www.openstreetmap.org/?mlat=42.9550&mlon=-87.9044#map=14/42.9550/-87.9044
[soller-map]: https://www.openstreetmap.org/?mlat=39.7956&mlon=2.6914#map=14/39.7956/2.6914
[secco-map]: https://www.openstreetmap.org/?mlat=36.149844&mlon=-106.445310#map=14/36.149844/-106.445310

Abiquiu Dam is about 207 m below Secco Spring. Gila Hot Springs is about 434 m
below Secco Spring and provides a southwestern New Mexico monsoon comparison.
Valles Caldera is about 505 m higher and provides a mountain comparison.
Differences in terrain, elevation, exposure, and storms are part of these comparisons.

Use Albuquerque and Santa Fe airports for recent regional daily temperature and
precipitation comparisons. Their GHCN-Daily records can lag while NOAA processes
the observations. Abiquiu Dam is the closest historical comparison and can have
gaps within its record and at the most recent dates.

## Variables and boundaries

All references supply daily temperature highs and lows in degrees Celsius and
precipitation in millimetres. Reference precipitation can include snow water
equivalent.

| Additional daily metric | Reference stations | Provider fields |
| --- | --- | --- |
| Average wind speed (m/s) | Albuquerque, Santa Fe, Downtown Charleston, Milwaukee, Port de Sóller | NOAA GHCN-Daily `AWND`, AEMET `velmedia` |
| Average relative humidity (%) | Valles Caldera, Bodega Marine, Port de Sóller | NOAA USCRN `RH_DAILY_AVG`, AEMET `hrMedia` |

The peak gust series comes from Secco Spring. Wind exposure and sensor heights
vary by site.

[GHCN-Daily fields](https://www.ncei.noaa.gov/pub/data/ghcn/daily/readme.txt),
[USCRN daily01 fields](https://www.ncei.noaa.gov/pub/data/uscrn/products/daily01/README.txt),
and [AEMET daily climatology fields](https://opendata.aemet.es/opendata/sh/b3aa9d28).

Daily timestamps label the provider's reporting date in America/Denver. Crozier
and Gila Hot Springs retain their cooperative observer reporting dates. Bodega
and Valles Caldera retain the USCRN local standard time calendar. Port de Sóller retains AEMET reporting dates and its
07:00–07:00 precipitation reporting period. NOAA missing values,
quality-flagged values, and presumed-zero measurements are excluded. Trace
precipitation remains a flagged zero and is identified in daily tooltips.
Multiday precipitation is not divided into invented daily totals.

Seasonal and monsoon tooltips show each source's coverage by measurement as
a percentage of calendar days. Striped bars indicate partial precipitation
totals. Missing days stay missing. Compare totals with reporting windows in mind.
Time-series charts mark the start of local observations when `record_started_at` is available.

## Hourly comparison

The USCRN hourly feeds cover up to 30 days. Their published timestamps identify
the start of each completed UTC hour, one hour before NOAA's interval-end timestamp.
Temperature extrema come from `T_MIN` and `T_MAX`. Precipitation is the measured
hour total in mm. Relative humidity and solar irradiance are hourly means in
percent and W/m². Failed solar and humidity flags remain in `quality_flags` and
the affected fields are null. Missing hours appear as nulls in the chart.
The source label shows the end of the last hour with a usable reading for the
selected metric. In Live mode it marks that metric delayed after three hours.

GHCN-Hourly combines airport reports at regular and irregular times. An airport
temperature report is a point observation, and its nominal hourly precipitation
can be a running total repeated across several reports. The dashboard uses
the airports' daily summaries.

Before adding an hourly reference, verify the exact station identifier and any
site or instrumentation changes, document the units and measurement method,
and preserve original timestamps, source codes, and quality flags. Compare
like measurements and preserve gaps, including missing precipitation between
reports. Target at least 95% of expected hours per metric across the advertised
history. Check the hourly refresh over several weeks to measure how often the
latest usable reading arrives within three hours. The target is 95% of checks.

[Valles Caldera station history](https://www.ncei.noaa.gov/access/isis/station.htm?showNotes=true&stationid=1138),
[USCRN hourly02 format](https://www.ncei.noaa.gov/pub/data/uscrn/products/hourly02/README.txt),
and [GHCN-Hourly documentation](https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/doc/ghcnh_DOCUMENTATION.pdf).

## Abiquiu gaps and supplemental reports

A November 2026 audit found 12 whole months absent from GHCN's Abiquiu file
across 2016–2025. These omissions are distinct from individual missing values and
quality exclusions; an absent file record does not establish why a report is missing.
RCC-ACIS, used by NWS NOWData, holds additional reports for the same station.

The refresh requests that exact GHCN station ID and validates the response identity
and daily calendar. GHCN remains primary. Only fields in absent monthly records
can be supplemented; existing values, explicit missing days, and quality rejections
are never overridden. Only unflagged observations and precipitation traces are
accepted. No interpolation, nearby stations, or divided multiday totals fill gaps.

For the audited 2016–2025 period (3,653 days):

| Daily field | GHCN alone | With RCC-ACIS supplements |
| --- | --- | --- |
| Minimum temperature | 3,175 | 3,436 |
| Maximum temperature | 3,245 | 3,509 |
| Precipitation | 3,273 | 3,541 |

July and August 2022 remain missing in both feeds. Supplemented daily values carry
`field_sources` provenance, shown in tooltips; source metadata retains the request
URL and policy. RCC-ACIS can include preliminary reports, so supplementation is
not a claim of finalized NCEI data. If its request fails or is incomplete, the
Abiquiu refresh fails without replacing its last published file; peers still refresh.
See [ACIS documentation](https://docs.rcc-acis.org/acisws/) and
[NWS's explanation of archive/preliminary differences](https://www.weather.gov/climateservices/nowdatafaq).

## Refreshing controls

NOAA and RCC-ACIS downloads need no credentials. Port de Sóller uses the free
[AEMET OpenData API key](https://opendata.aemet.es/centrodedescargas/altaUsuario).
Set `AEMET_API_KEY` in the environment or in the ignored local `.env` file. The
published JSON records download URLs, citations, elevations, retrieval time, and
source notes. Retain those attributions when redistributing it; the repository's
software license does not replace provider data terms.
Port de Sóller observations are © AEMET. See [AEMET’s reuse terms](https://www.aemet.es/en/nota_legal).

```sh
uv run --env-file .env python -m canones_weather.reference --start-year 2016 --output tmp/reference
uv run python -m canones_weather.reference --hourly --output tmp/reference
# To publish, use uv run --group station, add --publish-config tmp/publisher.json,
# and provide bucket-scoped credentials.
```

Refreshes write to ignored `tmp/reference/` and can publish independently of
Pages. Use `--source` for one station (`abiquiu`, `valles-caldera`, `albuquerque`,
`santa-fe`, `gila-hot-springs`, `charleston`, `crozier`, `bodega`, `milwaukee` or
`soller`). The default `all` refreshes each independently. A failure preserves
that source's last validated R2 object.

Without an end year, refreshes use the latest available reporting dates.
`--hourly` writes Bodega and Valles Caldera under `hourly/` locally and in R2.
`start_at` and `through` bound stored intervals. `available_through` tracks usable
coverage across metrics and `retrieved_at` records download time. The dashboard
periodically revalidates selected sources in both modes and shows coverage
for the selected measurement.

The [daily reference workflow](../.github/workflows/reference-data.yml) and
[hourly reference workflow](../.github/workflows/reference-hourly.yml) have their
own schedules and can be dispatched manually from `main`. Daily feeds refresh
once a day at 07:17 UTC. Hourly feeds refresh at minute 43 so new NOAA hours can
arrive between updates. Source-code pushes use PR validation and leave publishing
to the scheduled or manual runs. The workflows publish references separately
from the station collector. Configure repository secrets
`R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY` with the existing bucket-scoped
publisher key, and repository variable `R2_PUBLISHER_CONFIG` with the non-secret
OpenTofu publisher output. The Sóller job uses the repository secret
`AEMET_API_KEY`. The normal Sóller job reads its previous validated R2 object and
requests the latest 14 covered dates plus any new dates. A normal update uses one
AEMET metadata request and one download. It keeps prior observations for dates
AEMET omits and replaces a date if AEMET returns a revision. Provider downloads
retry transient HTTP failures and rate limits, honoring `Retry-After` up to
60 seconds. Use the daily workflow's
`soller_full` dispatch option to bootstrap a missing archive or rebuild older
history. Keep source downloads out of Git.

[Public feed freshness checks](../.github/workflows/reference-freshness.yml)
allow four hours since retrieval for hourly feeds and 48 hours for daily feeds.
If an hourly download is stale or the feed is unavailable or invalid, the
workflow attempts a backup refresh and checks again. Recent downloads with
older observations raise a warning after six hours for hourly feeds. Daily
warnings use 7 days for RCC-ACIS and USCRN, 10 days for AEMET, and 21 days by
default. Abiquiú Dam uses a 45-day station override. Use a station override
when its normal reporting cadence differs from the provider's.
`bin/check-references` and `bin/check-references --hourly` can also run on an
independent scheduler without publishing credentials.

The Actions summary separates retrieval from each field’s latest observation.
Comparison targets are 24 of 30 reporting dates through today in Denver and
18 of 24 completed UTC hours (interval ends). Gaps count missing slots through
the feed’s last observation, excluding trailing provider lag. A missing field
or low count warns without triggering refresh. Temperature pairs require both
extremes on the same date. Reported zero rain counts.

The live comparison shows how many of the last 24 completed hours or 30
reporting dates through today have a plotted value for the selected metric.
Either temperature extreme counts for the chart. The monitoring summary
also checks paired highs and lows.

Keep sparse Abiquiú, Bodega and Sóller histories for historical comparisons.
For recent New Mexico coverage, compare Valles Caldera separately. Same-station
ACIS airport data can be earlier than GHCN. Verify reporting days, units and
flags before supplementing missing records, and never replace rejected values.

The hourly refresh workflow independently checks successful scheduled freshness
runs. It warns after 9 hours without an hourly check or 36 hours without a daily
check. Manual runs do not reset these timers. If GitHub stops scheduling both
workflows, detection requires an external monitor.

GitHub can disable public-repository schedules after 60 days without repository
activity. Watch workflow results and configure GitHub failure notifications;
manual dispatch is available after re-enabling a disabled schedule. Do not create
artificial commits as a keepalive. A fresh download cannot remove provider lag.

## Provider links

- [NOAA Abiquiu Dam record](https://www.ncei.noaa.gov/pub/data/ghcn/daily/all/USC00290041.dly),
  [station metadata](https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-stations.txt),
  [format/quality flags](https://www.ncei.noaa.gov/pub/data/ghcn/daily/readme.txt),
  and [GHCN-Daily citation](https://doi.org/10.7289/V5D21VHZ).
- [NOAA Albuquerque airport record](https://www.ncei.noaa.gov/pub/data/ghcn/daily/all/USW00023050.dly)
  and [Santa Fe airport record](https://www.ncei.noaa.gov/pub/data/ghcn/daily/all/USW00023049.dly).
- [NOAA Gila Hot Springs station record](https://www.ncei.noaa.gov/pub/data/ghcn/daily/all/USC00293530.dly)
  and [RCC-ACIS data access](https://docs.rcc-acis.org/acisws/).
- [NOAA Downtown Charleston record](https://www.ncei.noaa.gov/pub/data/ghcn/daily/all/USW00013782.dly),
  [NOAA Milwaukee Mitchell Airport record](https://www.ncei.noaa.gov/pub/data/ghcn/daily/all/USW00014839.dly),
  [RCC-ACIS Crozier data access](https://docs.rcc-acis.org/acisws/),
  and [NOAA USCRN daily data and format](https://www.ncei.noaa.gov/pub/data/uscrn/products/daily01/).
- [AEMET Port de Sóller station](https://www.aemet.es/en/eltiempo/observacion/ultimosdatos?l=B051A)
  and [AEMET OpenData climatological observations](https://opendata.aemet.es/dist/).
- [NOAA data access and public-domain guidance](https://www.noaa.gov/office-education/outreach-communication/faq).
