# Raspberry Pi collector

The Ansible deployment runs WeeWX 5.6.0 with a pinned Ecowitt HTTP driver, isolated
from radio-pad. The service polls every five seconds, archives every five minutes,
and exports local dashboard JSON after each archive record.

## Configure and deploy

With Ansible installed, set these values in the ignored `.env`:

- `WEATHER_PI_SSH`: the administrator's SSH target, in `user@host` form.
- `WEATHER_GATEWAY_URL`: the gateway HTTP origin. The pinned driver uses HTTP.

Prefer local DNS names for the gateway origin and SSH target. After router or
DHCP changes, verify DNS and gateway access from the Pi, then redeploy with the
updated local configuration. Correct reservations and DNS do not update an old
numeric address already installed in the collector configuration.

From repository root:

```sh
set -a
source .env
set +a
bin/pi preflight
bin/pi deploy
bin/pi status
```

Preflight reads host facts and gateway data. Deployment needs passwordless sudo
and an installed `/usr/local/bin/uv`. It creates the `canones-weather` service
account, syncs the locked `station` dependency group, and enables
`canones-weather-pilot.service`. It checks that radio-pad's service state, main
PID, and activation time are unchanged.

After editing [station metadata](../../src/canones_weather/station.json),
rebuild the sites and run `bin/pi deploy`. See [station requirements](../../docs/station.md)
for sensor verification. WeeWX adds `barometer_height_m` to ground elevation
for pressure calculations. `anemometer_height_m` records wind exposure separately.

| Path | Contents |
| --- | --- |
| `/opt/canones-weather` | Root-owned application, virtualenv, and pinned driver |
| `/var/lib/canones-weather/pilot/weewx.conf` | Collector configuration |
| `/var/lib/canones-weather/pilot/archive/weewx.sdb` | Archive and daily summaries |
| `/var/lib/canones-weather/pilot/public/` | `current.json` and `history/{recent,hourly,daily}.json` |

The [garage WN31](../../docs/station.md#sensor-mapping) maps to `extraTemp1`.
[Network uploads](../../docs/publishing.md#weather-networks) use live intervals
after commissioning and exclude historical observations.

The [driver](https://github.com/weewx-contrib/weewx-ecowitt_local_http) is pinned
by commit and SHA-256. Rain uses the WS90 piezo year-counter delta, and solar
radiation maps to the gateway's light field. The driver normalizes that field
to lux. The collector reverses the 126.7 conversion to restore W/m².

## Recover missing observations

`bin/pi deploy` enables the fifteen-minute recovery timer by default. To deploy with
scheduled recovery disabled, pass
`-e '{"weather_sd_recovery": false}'` to `bin/pi deploy`. The collector runs
independently of the timer.

To preview recovery on the Pi, run:

```sh
sudo -u canones-weather /opt/canones-weather/.venv/bin/python \
  -m canones_weather.recover /var/lib/canones-weather/pilot/weewx.conf --dry-run
```

The preview saves validated CSVs in the private `recovery/` directory and prints
a JSON summary even with no candidates. Check timer insertions and download
failures with `journalctl -u canones-weather-recover.service`. See the
[recovery runbook](../../docs/disaster-recovery.md#replay-a-saved-sd-capture)
for timing diagnostics and offline replay.

## Preview a station snapshot

```sh
bin/build-site
bin/pi snapshot
python3 -m http.server 8000 --directory dist
```

Open `http://localhost:8000/canones/`. The preview uses a local copy of the
Pi’s observations. Repeat `bin/pi snapshot` to refresh or run `bin/build-site`
to restore the sample preview.

## SSH authentication

The commands use your SSH agent or an existing shared connection. To authenticate
with a password in your own terminal and share a connection for 30 minutes:

```sh
mkdir -p tmp
ssh -F /dev/null -M -S "$PWD/tmp/pi-ssh.sock" \
  -o UserKnownHostsFile="$PWD/tmp/ssh_known_hosts" \
  -o PubkeyAuthentication=no -o ControlPersist=30m -fN "$WEATHER_PI_SSH"
```

`bin/pi` reuses this socket. Host keys are pinned in ignored `tmp/ssh_known_hosts`.
Close the connection with:

```sh
ssh -F /dev/null -S "$PWD/tmp/pi-ssh.sock" -O exit "$WEATHER_PI_SSH"
```

## Stop collection

```sh
ssh -F /dev/null -S "$PWD/tmp/pi-ssh.sock" "$WEATHER_PI_SSH" \
  sudo systemctl disable --now canones-weather-pilot canones-weather-recover.timer
```

Stopping the collector preserves its SQLite archive. To provision a replacement
Pi, see [outage recovery](../../docs/disaster-recovery.md).

## Publish to R2

Set `publish_interval_minutes` in [station.json](../../src/canones_weather/station.json)
to 5, 10, 15, 20, 30 or 60. At 15 minutes each update normally adds three
five-minute observations to history. The dashboard flags data older than 25 minutes.
Gateway polling, local archiving, WU and CWOP keep their own schedules.
For an interval-only change, rebuild the sites and run `bin/pi publish` to
update the timer without restarting the collector.

Create an R2 Object Read & Write credential restricted to `canones-weather`.
Save these settings in `tmp/r2-publisher.env` with mode `0600`; `tmp/` is
ignored by Git:

```sh
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
```

Save the OpenTofu destination output to the separate, non-secret settings file
and deploy the publisher:

```sh
tofu -chdir=opentofu/environments/prod output -json publisher > tmp/publisher.json
bin/pi deploy
bin/pi publish
```

`bin/pi deploy` updates the unit for an already installed publisher. The
production station site build checks that the public feed has all three history
files for the current dataset. If the build is held, verify the Pi has published
the new layout and retry the station deployment in Pages.

The isolated publisher receives root-only credentials from
`/etc/canones-weather/r2.env`. Keep the infrastructure token on the deployment host.
The publisher writes station snapshots under `canones/v2/`. It rejects samples
and mismatched generations and keeps verified and unverified archives separate.
Clearing receipts in `/var/lib/canones-weather-publisher/` forces an R2 recheck.
Compare [feed watermarks](../../docs/data.md#serving-and-freshness) with the
latest archive record and collector logs.

Inspect publishing with `systemctl status canones-weather-publish.timer` and
`journalctl -u canones-weather-publish.service` on the Pi. Stop public updates with
`sudo systemctl disable --now canones-weather-publish.timer`; local collection
continues independently.
