# Publishing and discovery

The dashboard and [public feeds](data.md) operate independently of weather
networks. The pilot submits to neither CWOP nor Weather Underground.

## Station health

[Station health](../.github/workflows/station-health.yml) runs `bin/check-station`
hourly. It retries once before failing on observations older than 15 minutes,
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
- **Weather Underground** provides a public station page. Compare its received
  values and timestamps with the local archive.

Record verified station IDs and links in [station notes](station.md).

## Web discovery

The station page exposes a schema.org Dataset with links to the local
observation feeds. Reference data retains separate attribution and coverage.
Validate the [Dataset markup](https://developers.google.com/search/docs/appearance/structured-data/dataset)
and check canonical URLs, robots files and sitemaps in Search Console.
