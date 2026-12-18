# Iceburg Weather sites

[Run the local preview](../README.md#explore-locally) with Python 3.11+.
`bin/build-site` combines shared assets with each site’s own files, renders
station metadata and writes `dist/hub` and `dist/canones` for Cloudflare Pages.
The shared headers require asset revalidation and prevent transformations
of HTML while allowing compressed scripts and styles.

`site-config.json` defines domains, feed URLs and default modes. Local previews
start with samples. Select **Live** for public observations or use
[`bin/pi snapshot`](../deploy/raspberry-pi/README.md#inspect-the-pilot-in-the-local-dashboard)
for a local copy. Production defaults to live observations. Missing or stale
live data never triggers a switch to samples.

## Charts

The live 24h view loads five-minute readings on demand as you pan across up
to 90 days of retained observations. Wider windows use summaries. The 7d view
starts with hourly summaries and supports selected measurements from Bodega
Marine and Valles Caldera. Windows wider than 7 days and the 30d, 1yr, and All
history presets use daily summaries. Seasons and Monsoon aggregate daily
records.
In the Temperature view, select **Garage** under **Chart sources** to compare
WN31 channel 1 with the outdoor station or view the garage on its own. Hourly
and daily charts show interval lows and highs. Seasonal charts average daily
lows and highs.
Select **Pressure → Station** for measured GW3000 pressure before WeeWX began
calculating sea-level pressure and altimeter settings.
See [the data contract](../docs/data.md) for stored units and aggregations.

Live presets end at the current time and show gaps for missing readings.
Sample presets end at the sample timestamp. Drag the timeline window to pan
or use Earlier and Later to move one window at a time. Tap or hover to inspect
a reading. To zoom, drag across the plot with a mouse, move the timeline
handles, or enter UTC dates in Set date range. Chart labels and tooltips use
Mountain Time.
A custom window retains its dates across metric changes, unit changes, and feed
refreshes. Select a period or data mode to reset the window. The address bar
updates when chart controls change or a pan or zoom finishes. The **Copy chart
link** icon shares the current view. Preset links reopen relative to the latest
chart cutoff, while custom links retain their selected dates.

The heading's clock uses the visitor's device time, displayed in the configured
station time zone. It is independent of observation timestamps.

## Station metadata

Source HTML uses `{{ station.name }}` and `{{ station.timezone }}` from
`src/canones_weather/station.json`. Use `{{ station.name_json }}` inside
structured-data scripts for JSON escaping. The build also sets the station name
in browser settings and the copied sample fixtures. See
[station identity](../docs/data.md#station-identity) for rename requirements.

## Third-party software

`canones/assets/vendor/echarts/` contains the unmodified Apache ECharts 6.1.0
common browser bundle with its upstream LICENSE and NOTICE. It is Apache-2.0
licensed and served locally. Original site code is covered by this repo's MIT
license. Update the pinned distribution and notices together.
[Apache ECharts 6.1.0 distribution](https://github.com/apache/echarts/tree/6.1.0/dist)

## Branding

The mountain favicon and weather identity were created for this project. The
footer links to Iceburg using its existing blue wordmark, preserved from the
original Iceburg website. Branding assets represent their respective owner.

## Synthetic samples

Run `bin/generate-sample` to recreate the fixed August 15, 2026 snapshot. It
contains complete 2024/2025 monsoon windows, an ongoing 2026 monsoon, leap-day and
daylight-saving boundaries, recent five-minute data, solar and garage histories, and deliberate
missing observations. Values are illustrative, not local climate estimates.
The sample generator uses only Python's standard library.

## Historical controls

Select references under **Chart sources** to compare them with station
observations, or hide station observations for a reference-only chart.
Selecting a reference that needs a different resolution opens 7d for hourly
observations or 30d for daily summaries. A source that lacks the selected metric
shows **No data**. A source with a gap across the visible range shows **No
readings**. Presets and chart links retain compatible selections. Map pins open
each station location.

Sample mode uses illustrative local observations alongside real reference
observations. See [reference data](../docs/reference-data.md) for source coverage
and refresh methods.
