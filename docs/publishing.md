# Publishing and discovery

The dashboard and [public feeds](data.md) operate independently of weather
networks. Both upload services are disabled by default.

## Station health

[Station health](../.github/workflows/station-health.yml) and hourly reference
refreshes schedule these checks. GitHub can delay or skip runs. For independent
monitoring, run them externally and alert on a nonzero exit. Checks fail after
15 minutes without a fresh observation or receipt.

- `bin/check-station` checks public feed consistency, primary readings and 24-hour
  coverage. Daily and manual runs add `--daily` for measurement warnings and
  `node bin/check-dashboard.mjs` for live charts and reference comparisons.
- `bin/check-station --wu` checks [WU receipt](https://developer.weather.com/docs/openapi/pws-current-observations-2-0)
  and warns on a quality flag. Set the Actions variable `WEATHER_WU_ID` to enable it
  and store the [read API key](https://support.weather.com/s/article/How-to-Get-a-Copy-of-Your-Personal-Weather-Station-PWS-Data)
  as the secret `WEATHER_WU_API_KEY`. Keep the upload key out of Actions.
- `bin/check-station --cwop` checks the latest UTC receipt at [FindU](http://www.findu.com/cgi.html#wxxml).
  Set the Actions variable `WEATHER_CWOP_ID` to the public callsign. FindU limits
  XML queries to one per station every five minutes, so this check skips retries.
  Verify MADIS activation and quality flags separately.

## Weather networks

Complete [station commissioning](station.md#commissioning) first. The owner
registers each station using its coordinates, elevation and sensor exposure.
Submit only verified local outdoor observations and supported derived values.

- **[CWOP](https://www.weather.gov/fgz/cwop)** contributes observations to
  NOAA/NWS. Follow the [activation steps](https://madis.ncep.noaa.gov/cwop_signup.shtml),
  notify MADIS support of other distribution routes, then check station lookup,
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

Both services receive the same five-minute archive events as the dashboard.
Only live intervals starting after service startup qualify. An
interval can contain fewer samples after a brief outage. Missing outdoor
temperature or humidity blocks the report. Rain totals require contiguous
live intervals for each reporting window. Neither service fills gaps from
the public archive or sends indoor, garage or reference readings.

- [Weather Underground](https://support.weather.com/s/article/PWS-Upload-Protocol)
  receives sea-level pressure and the five-minute peak gust. Instantaneous wind
  uses the latest gateway reading at or before the interval end, if fresh.
- [CWOP](https://www.weather.gov/media/epz/mesonet/CWOP-OfficialGuide.pdf#page=19)
  posts every five minutes using the altimeter setting, two-minute mean speed,
  speed-weighted direction and ten-minute maximum reported gust. A polling gap
  longer than the WS90 reporting interval invalidates the affected wind window.

Compare UTC times, pressure, temperature, wind and rain against the received
reports before recording IDs and links in [station notes](station.md).
To stop a feed, set its enable switch to `false` and redeploy.

## Web discovery

The station page exposes a schema.org Dataset with links to the local
observation feeds. Reference data retains separate attribution and coverage.
Validate the [Dataset markup](https://developers.google.com/search/docs/appearance/structured-data/dataset)
and check canonical URLs, robots files and sitemaps in Search Console.
