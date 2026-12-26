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

Follow the [data contract](data.md#retained-five-minute-observations) for detail
retention. Retry failed R2 writes and use conditional writes to merge or retire
detail. Preserve completed daily summaries indefinitely. They can include extrema
between archive records that a replacement Pi's partial day would lose.

The publisher stores history and detail as gzip-encoded JSON and reads both
plain and gzip objects. To disable compression during a rollback, keep gzip
read support in the publisher and Pages validator.

## What happens during an outage

| Outage | While it's down | When it returns |
| --- | --- | --- |
| Pi or WeeWX | The powered GW3000 keeps logging while it receives sensor data. The dashboard shows the last published observation and its age. | Resume collection, recover eligible SD samples, and publish them. A replacement uses R2 to preserve old history and find the gap before its first record. |
| GW3000 | WeeWX and the SD card have no new gateway observations. If only the card fails, WeeWX can still collect. | Resume collection and leave gaps for intervals with no surviving samples. |
| WAN | WeeWX and the SD card continue while the LAN works. Public feeds stop advancing. | Publish the buffered observations to R2. When weather-network uploads are enabled, they resume with live verified observations. |
| LAN or local DNS | WeeWX misses polls if it loses access to the gateway. A powered gateway with sensor reception keeps logging to SD. | Restore connectivity and let the same SD recovery job fill eligible gaps. |

## Find gaps before downloading SD logs

```mermaid
flowchart TD
    Timer["Recovery timer · every 15 minutes"] --> Scan{"Any gaps due for a retry?<br/>Check 90 days of five-minute intervals"}
    Prior["Replacement Pi reads R2 current.json<br/>Publisher saves recovery-boundary.json"] -.->|Start after the last public reading| Scan
    Scan -->|No| Done["Skip gateway requests"]
    Scan -->|Yes| Fetch["Pi downloads only the affected months"]
    SD["GW3000 logs to SD every five minutes<br/>YYYYMMA.csv and YYYYMMAllsensors_A.csv"] -->|Monthly CSVs| Fetch
    Fetch --> Match["Match sample times within two minutes<br/>Pair garage readings by original logging minute"]
    Match --> Fill["Insert gaps into SQLite and preserve live rows<br/>Next export and publish carry the recovered dates"]
```

Compare UTC interval ends over at most 25,920 slots, allowing time for the latest
collector write. For a replacement, exclude both the last durable R2 interval
and the first new local interval. A failed R2 read cannot establish a boundary.

After a successful scan finds no eligible rows and all gaps are at least an
hour old, the timer skips downloads for those same gaps until the next UTC day.
Changed gaps and failed downloads retry on the next run. `--dry-run` always
checks outstanding gaps without changing the retry schedule.

Recovery includes adjacent months near midnight, checks CSVs against cached
copies and requires local and epoch timestamps to agree. Keep WeeWX startup
catch-up disabled.

Live rows win even with missing fields. Preserve [SD provenance](station.md#gateway-sd-logging)
and leave ambiguous intervals empty. The [Pi preview](../deploy/raspberry-pi/README.md#recover-missing-observations)
reports `sd_rows_by_off_grid_minute` for primary logs in affected months.
Key `1` counts samples one minute past a five-minute boundary.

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
