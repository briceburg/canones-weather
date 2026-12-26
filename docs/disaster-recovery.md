# Station outage recovery

```mermaid
flowchart TD
    WS90["WS90 · outdoor"] --> Gateway["GW3000"]
    Garage["WN31 · garage channel 1"] --> Gateway
    Gateway -->|WeeWX polls every five seconds| Pi["Pi · five-minute SQLite archive"]
    subgraph R2["Public R2 · canones/v2/"]
        History["1. Write history<br/>history/detail/YYYY-MM-DD.json · 90-day detail<br/>history/recent.json · history/hourly.json<br/>history/daily.json · kept indefinitely"]
        Current["2. Write current.json<br/>Latest observation"]
    end
    Pi -->|Publisher merges public history| History
    History -->|After history writes succeed| Current
    History -->|Selected chart feed| Browser["Dashboard"]
    Current -->|Current conditions| Browser
```

## Public history

The publisher uses conditional writes to merge and retire [detail files](data.md#retained-five-minute-observations).
Keep completed daily summaries indefinitely. A replacement Pi can lose earlier
extremes on its first day. During rollback, keep gzip support in both the
publisher and the Pages validator so they can read existing history.

## What happens during an outage

| Outage | What survives | Recovery |
| --- | --- | --- |
| Pi, WeeWX or LAN | A powered GW3000 with sensor reception keeps logging to SD. The dashboard shows the last reading and its age. | Restore collection and connectivity. SD recovery fills eligible gaps before the next export. |
| GW3000 | Neither WeeWX nor SD receives samples. If only the card fails, WeeWX keeps collecting. | Leave intervals without surviving samples empty. |
| WAN | WeeWX and SD keep collecting locally. | The publisher retries buffered history. Weather networks resume with verified live readings. |

## Find gaps before downloading SD logs

Every 15 minutes the Pi checks up to 90 days of closed five-minute UTC intervals
in SQLite. It skips the gateway when there are no gaps. On a replacement Pi,
the publisher saves `recovery-boundary.json` only after reading R2 `current.json`
successfully. Recovery includes the gap between that reading and the first local row.

If a successful scan finds no eligible rows and every gap is at least an hour old,
the Pi skips downloads for those same gaps until the next UTC day. Changed gaps
and failures retry on the next run. A [dry run](../deploy/raspberry-pi/README.md#recover-missing-observations)
checks gaps immediately without changing the schedule.

Recovery checks [SD logs](station.md#gateway-sd-logging) for affected months
(including adjacent months within two minutes of a boundary) against cached copies.
Local and epoch times must agree. Samples must fall within two minutes of an
interval end. Garage readings must share the original logging minute. Live rows
always win and ambiguous gaps stay empty. Keep WeeWX startup catch-up disabled.

In the preview, `sd_rows_by_off_grid_minute` counts primary samples by minute
offset from a five-minute boundary. Key `1` means one minute past the boundary.

## Replay a saved SD capture

Place the saved `get_sdmmc_info` response in `tmp/sd-capture/sd-info.json`
alongside the original CSVs. Replay opens the archive read-only, reads the files offline
and reports proposed rows, original timestamps, gaps and failed files.

```sh
uv run --locked --group station python -m canones_weather.recover \
  --replay tmp/weewx.sdb tmp/sd-capture
```

Use ISO 8601 times with offsets for both options.

- `--mask FIRST LAST` simulates an outage including both five-minute interval
  ends within the closed 90-day window.
- `--rain-window START END` bounds rainfall after START through END using the
  nearest gateway counter samples inside and outside the window at their original
  times and precision. Include the first live interval after the outage. The audit
  leaves recovered interval rain unassigned.
