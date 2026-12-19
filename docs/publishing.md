# Publishing and discovery

The dashboard and [public feeds](data.md) operate independently of weather
networks. Both upload services are disabled by default.

## Station health

[Station health](../.github/workflows/station-health.yml) runs `bin/check-station`
on an hourly schedule. When no scheduled check has succeeded in 90 minutes,
the hourly reference workflow runs the same read-only station check independently.
Both schedules depend on GitHub. For independent monitoring, run
`bin/check-station` on an external scheduler and alert on a nonzero exit.

The check retries once before failing on observations older than 15 minutes,
inconsistent feeds, missing primary readings or timestamp gaps in the past day.
Daily and manual runs add `--daily` for measurement warnings and run
`node bin/check-dashboard.mjs` in Chrome. The browser checks fresh local readings,
then selects Valles Caldera and Santa Fe airport. It checks coverage dates and
visible readings for each selected station in the 7-day and 30-day views.
Warnings flag readings for review without modifying them. A passing check does
not verify sensor placement, calibration or provenance for network uploads.

## Weather networks

Complete [station commissioning](station.md#commissioning) first. The owner
registers each station using its coordinates, elevation and sensor exposure.
Submit only verified local outdoor observations and supported derived values.

- **[CWOP](https://www.weather.gov/fgz/cwop)** contributes observations to
  NOAA/NWS. Follow the [activation steps](https://madis.ncep.noaa.gov/cwop_signup.shtml),
  disclose other distribution routes if requested, then check station lookup,
  received observations and quality flags in [MADIS](https://madis.ncep.noaa.gov/madis_cwop.shtml).
  CWOP participation does not enroll a station in GHCN-Daily.
- **[Weather Underground](https://www.wunderground.com/member/devices)** issues
  a device ID and station key. Keep the account password out of WeeWX.

### Enable one network at a time

Keep the [network settings](../.env.example) in the ignored `.env` (mode `0600`).
Set `WEATHER_WU_ID` and `WEATHER_WU_KEY` or `WEATHER_CWOP_ID` and
`WEATHER_CWOP_PASSCODE` (default `-1` for citizen stations). Registration alone
does not enable uploads.

After verifying WS90 mapping, sensor loss, units and rain, set
`WEATHER_WS90_VERIFIED=true` and either `WEATHER_WU_ENABLED=true` or
`WEATHER_CWOP_ENABLED=true`. Reload the environment and
[deploy](../deploy/raspberry-pi/README.md#configure-and-deploy). Deployment
requires a reporting WS90 alone on the primary sensor page and a piezo year
counter. This is a deployment check. Disable both and redeploy before changing
sensors, then repeat commissioning. Keep WeeWX debug logging off.

WeeWX sends only new, complete software intervals after startup. The mixed
public archive remains unverified. Neither service replays it or uses it to
fill precipitation gaps. Rain totals resume as contiguous live intervals
cover the hour, local day or trailing 24 hours. WU uses five-minute records
and calculated sea-level pressure. CWOP uses ten-minute posting and the
altimeter setting. Both exclude garage, indoor and reference observations.

Compare UTC times, pressure, temperature, wind and rain against the received
reports before recording IDs and links in [station notes](station.md).
To stop a feed, set its enable switch to `false` and redeploy.

## Web discovery

The station page exposes a schema.org Dataset with links to the local
observation feeds. Reference data retains separate attribution and coverage.
Validate the [Dataset markup](https://developers.google.com/search/docs/appearance/structured-data/dataset)
and check canonical URLs, robots files and sitemaps in Search Console.
