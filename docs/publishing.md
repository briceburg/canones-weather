# Publishing and discovery

## Station health

[Station health](../.github/workflows/station-health.yml) runs on its own schedule
and during scheduled hourly reference refreshes. It uses the [dashboard freshness
limit](data.md#serving-and-freshness) for R2 and 15 minutes for both weather
networks. GitHub can delay or skip runs.

- `bin/check-station` checks the [public feed](data.md) and 24-hour coverage.
  Daily and manual runs add `--daily` for measurement warnings and
  `node bin/check-dashboard.mjs` for live charts and reference comparisons.
- `--wu` checks the [WU observation time](https://developer.weather.com/docs/openapi/pws-current-observations-2-0)
  and warns on failed quality control. Set Actions variable `WEATHER_WU_ID` and
  secret `WEATHER_WU_API_KEY` ([read key](https://support.weather.com/s/article/How-to-Get-a-Copy-of-Your-Personal-Weather-Station-PWS-Data)).
  Keep the upload key out of Actions.
- `--cwop` checks the latest [FindU](http://www.findu.com/cgi.html#wxxml) receipt
  over HTTP using only the public Actions variable `WEATHER_CWOP_ID`.
  Limit XML queries to one per station every five minutes.

## Weather networks

Both uploads default to off and run independently of dashboard publishing.
Complete [commissioning](station.md#commissioning) and configure one network
at a time in the private [`.env`](../.env.example) (mode `0600`).

- [Weather Underground](https://www.wunderground.com/member/devices) uses the
  device ID and station upload key. Set `WEATHER_WU_ENABLED=true`.
- [CWOP](https://madis.ncep.noaa.gov/cwop_signup.shtml) uses the assigned callsign
  and passcode `-1` for citizen stations. Set `WEATHER_CWOP_ENABLED=true`.

Set `WEATHER_WS90_VERIFIED=true`, reload the environment and
[deploy](../deploy/raspberry-pi/README.md#configure-and-deploy). Deployment checks
for a reporting WS90 alone on the primary sensor page and a piezo year counter.
Before changing sensors, disable both uploads and redeploy. Repeat commissioning
before re-enabling them. Keep WeeWX debug logging off.

### What gets sent

Both networks report every five minutes from the same archive events as the
dashboard. Only live intervals starting after collector startup with outdoor
temperature and humidity qualify. Brief outages can reduce sample counts.
Rain totals require continuous coverage. Uploads exclude recovered, indoor,
garage and reference readings.

| Network | Pressure | Wind | Peak gust |
| --- | --- | --- | --- |
| [WU](https://support.weather.com/s/article/PWS-Upload-Protocol) | Sea level | Latest fresh reading at interval end | 5 min |
| [CWOP](https://www.weather.gov/media/epz/mesonet/CWOP-OfficialGuide.pdf#page=19) | Altimeter setting | 2-minute mean speed and speed-weighted direction | 10 min |

CWOP omits wind statistics if the corresponding window has a polling gap
longer than 8.8 seconds. Compare received times and values with local records.
Once FindU shows consistent reports, reply to CWOP support and notify MADIS
support of other feeds. After activation, verify the station and quality flags
in [MADIS](https://madis.ncep.noaa.gov/madis_cwop.shtml).

## Web discovery

The station page exposes a schema.org Dataset with links to the local
observation feeds. Reference data retains separate attribution and coverage.
Validate the [Dataset markup](https://developers.google.com/search/docs/appearance/structured-data/dataset)
and check canonical URLs, robots files and sitemaps in Search Console.
