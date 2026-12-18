# Raspberry Pi pilot

The Ansible deployment runs WeeWX 5.5.2 with a pinned Ecowitt HTTP driver, isolated
from radio-pad. The service polls every 20 seconds, archives every five minutes,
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
| `/var/lib/canones-weather/pilot/archive/weewx.sdb` | Pilot archive and daily summaries |
| `/var/lib/canones-weather/pilot/public/` | `current.json` and `history/{recent,hourly,daily}.json` |

Keep pilot history separate from verified production. Earlier outdoor readings
may include garage WN32 temperature and humidity. The driver maps the WN31 on
channel 1 to `extraTemp1`. Keep [network uploads](../../docs/publishing.md#weather-networks)
disabled until commissioning is complete.

The [driver](https://github.com/weewx-contrib/weewx-ecowitt_local_http) is pinned
by commit and SHA-256. Rain uses the WS90 piezo year-counter delta, and solar
radiation maps to the gateway's light field. The driver normalizes that field
to lux. The collector reverses the 126.7 conversion to restore W/m².

## Recover missing pilot observations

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

## Inspect the pilot in the local dashboard

```sh
bin/build-site
bin/pi snapshot
python3 -m http.server 8000 --directory dist
```

Open `http://localhost:8000/canones/`. Snapshot copies the Pi's JSON into the ignored
build output and selects it as the local feed. It retains the observation's time
and unverified source. Repeat `bin/pi snapshot` to refresh; this is a snapshot,
not a continuous connection. `bin/build-site` restores the sample preview.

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
The service rejects samples, mismatched datasets and unverified production data.
Clearing receipts in `/var/lib/canones-weather-publisher/` forces an R2 recheck.
Compare [feed watermarks](../../docs/data.md#serving-and-freshness) with the
latest archive record and collector logs.

Inspect publishing with `systemctl status canones-weather-publish.timer` and
`journalctl -u canones-weather-publish.service` on the Pi. Stop public updates with
`sudo systemctl disable --now canones-weather-publish.timer`; local collection
continues independently.
