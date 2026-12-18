# Publishing and discovery

The public dashboard and JSON expose local station data independently of weather
networks. Historical controls have separate provenance and are never submitted
as local observations. Imported data cannot extend the station's observation
record or qualify its pilot measurements as verified.

## Scientific and operational discovery

[CWOP](https://www.weather.gov/fgz/cwop) is the primary route for contributing an
automated personal station to NOAA/NWS. Register a station identifier, report
accurate coordinates/elevation and sensor exposure, and complete the
[activation steps](https://madis.ncep.noaa.gov/cwop_signup.shtml). Registration is
free. Verify observations and quality-control results in
[MADIS](https://madis.ncep.noaa.gov/madis_cwop.shtml), and check station lookup/map
visibility after activation. Sending packets alone does not prove ingestion.

CWOP/MADIS distribution is separate from GHCN-Daily, the climate archive used for
Abiquiu Dam. CWOP membership does not promise a GHCN station identifier, permanent
GHCN archiving, use by every downstream service, or appearance in web searches.

Wunderground provides another public personal-station directory and observation
page. Use the same verified outdoor fields and station metadata. Keep the CWOP
and Wunderground identifiers and public station URLs in the station documentation
once assigned. Validate each service's received observations before describing
it as operational. The current pilot does not submit to either service.

Notify the MADIS support team about other distribution routes if requested in its
registration guidance, to help identify duplicate station reports. Registration
or contacting operators is an owner action; this repository does not enroll a
station automatically.

## Web discovery

The station page describes the location and its downloadable observations. Its
schema.org Dataset metadata identifies the local observation dataset and links
to the current/history JSON. Historical controls are linked and labeled
separately, with attribution and coverage. Canonical URLs, sitemaps, and public
robots files expose the production pages to crawlers.

[Dataset structured data](https://developers.google.com/search/docs/appearance/structured-data/dataset)
can help Google Dataset Search discover a dataset, but does not guarantee
indexing or rankings. After deployment, verify the canonical page and sitemap in
Search Console and validate the Dataset markup. Keep data licensing, source
metadata, station identifiers, and distribution links explicit as they evolve.

## Commissioning gate

Follow [station commissioning](station.md#commissioning) before network uploads:
verify WS90 field provenance, placement, altitude/pressure calculations, units,
and timestamps; preserve pilot history separately; start the verified dataset.
Then activate CWOP and Wunderground, inspect received fields, and add their public
station links. Never publish garage or indoor temperatures as outdoor weather.

### Configure the Pi

Register Secco Spring using the coordinates, ground elevation and exposure in
[station metadata](station.md). Use the [Weather Underground device page](https://www.wunderground.com/member/devices)
to obtain a station ID and station key. Use the CWOP registration above for
the assigned identifier. In the ignored, mode-0600 `.env`, use the keys from
[.env.example](../.env.example).

- Set `WEATHER_WU_ID` and `WEATHER_WU_KEY` to the assigned ID and station key.
  Keep the account password out of WeeWX.
- Set `WEATHER_CWOP_ID` and leave `WEATHER_CWOP_PASSCODE=-1` for a standard
  citizen station. Use the appropriate passcode for a registered amateur call.
- Leave both enable switches false during commissioning. Follow the
  [Pi deployment instructions](../deploy/raspberry-pi/README.md#configure-and-deploy)
  to install the calculations and inspect the archive before transmitting.

Compare several complete five-minute records with concurrent gateway polls.
Check the Pi clock, UTC interval end, outdoor °C and humidity, channel 1,
wind speed and peak gust in m/s, direction, solar W/m², UV and piezo rain in mm.
Verify loss of the WS90 cannot substitute another sensor. Compare absolute
pressure in hPa with station pressure and check the pressure sensor elevation
and calibration. WeeWX derives WU sea-level pressure (`barometer`) and CWOP
altimeter setting (`altimeter`) separately. Compare each with like quantities
at nearby stations. Never send raw station pressure as sea-level pressure.

After commissioning, set `WEATHER_WS90_VERIFIED=true` as an operator attestation
and enable either `WEATHER_WU_ENABLED=true` or `WEATHER_CWOP_ENABLED=true`
independently. Reload the exported environment and run `bin/pi deploy`.
To stop either feed set its switch to false and redeploy. Disable both before
changing sensor registrations. Deployment checks for a reporting WS90 alone
on the primary sensor page and a piezo feed. This check runs at deployment,
so repeat field verification after any gateway changes. A second primary-page
sensor such as a WH40 requires reviewing this check and the rain mapping.
Keep WeeWX debug logging off because request URLs may contain credentials.

The [WeeWX upload services](https://www.weewx.com/docs/5.3/reference/weewx-options/stdrestful/)
consume fresh software archive events directly, independently of R2. WU uses
five-minute records and CWOP defaults to ten-minute posts. Both skip the
startup interval and send only selected outdoor and derived fields. Rain
windows rebuild from contiguous live intervals after restarts or missing
records. Incomplete totals stay absent, including the daily total until
coverage starts at local midnight. Neither service replays SQLite history.

Use `bin/pi status` to check posting, then match UTC times and converted
values with the WU station page and CWOP packets. Complete MADIS activation,
inspect QC flags over multiple reporting cycles, and investigate persistent
bias before recording public links in the station document.
