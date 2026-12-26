# Raspberry Pi collector

The Ansible deployment runs WeeWX 5.6.0 with a pinned Ecowitt HTTP driver, isolated
from radio-pad. The service polls every five seconds, archives every five minutes,
and exports local dashboard JSON after each archive record.

## Configure and deploy

Install Ansible and set `WEATHER_PI_SSH` (`user@host`) and `WEATHER_GATEWAY_URL`
(HTTP origin) in the private `.env`. Prefer local DNS names. Run the following
commands from the repository root.

```sh
set -a
source .env
set +a
bin/pi preflight
bin/pi deploy
bin/pi status
```

Preflight checks the host and gateway. Deployment requires passwordless sudo and
`/usr/local/bin/uv`. It syncs the locked `station` environment, enables
`canones-weather-pilot.service` and verifies radio-pad's state and process are unchanged.

Redeploy after gateway address changes. For edits to [station.json](../../src/canones_weather/station.json),
rebuild the sites and run `bin/pi deploy` unless [only the publishing interval](#publish-to-r2) changed.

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

`bin/pi deploy` enables [SD recovery](../../docs/disaster-recovery.md#find-gaps-before-downloading-sd-logs)
every 15 minutes. Pass `-e '{"weather_sd_recovery": false}'` to disable the timer.
Preview recovery on the Pi without inserting rows.

```sh
sudo -u canones-weather /opt/canones-weather/.venv/bin/python \
  -m canones_weather.recover /var/lib/canones-weather/pilot/weewx.conf --dry-run
```

The preview caches validated CSVs under `recovery/` and prints a JSON summary.
Check insertions and failures with `journalctl -u canones-weather-recover.service`.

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
to 5, 10, 15, 20, 30 or 60. For interval-only changes, rebuild the sites and run
`bin/pi publish`. The collector and weather-network schedules stay unchanged.

For initial setup, save an R2 Object Read & Write key restricted to `canones-weather`
in `tmp/r2-publisher.env` (mode `0600`). Keep the infrastructure token off the Pi.

```sh
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
```

Export the non-secret destination and install the collector and publisher.

```sh
tofu -chdir=opentofu/environments/prod output -json publisher > tmp/publisher.json
bin/pi deploy
bin/pi publish
```

The publisher reads root-only credentials from `/etc/canones-weather/r2.env` and
writes to `canones/v2/`. Clearing receipts in `/var/lib/canones-weather-publisher/`
forces an R2 recheck. If Pages blocks a build, check the [feed watermarks](../../docs/data.md#serving-and-freshness)
and `journalctl -u canones-weather-publish.service`.

Check the schedule with `systemctl status canones-weather-publish.timer`.
To stop R2 updates while collection continues, run
`sudo systemctl disable --now canones-weather-publish.timer`.
