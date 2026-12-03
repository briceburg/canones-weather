# Station outage recovery

```mermaid
flowchart TD
    WS90["WS90 · outdoor"] --> Gateway["GW3000"]
    Garage["WN31 · garage channel 1"] --> Gateway
    Gateway -->|WeeWX polls every 20 seconds| Pi["Pi · five-minute SQLite archive"]
    subgraph R2["Public R2 · canones/"]
        History["1. Write history<br/>history/detail/YYYY-MM-DD.json · 90-day detail<br/>history/recent.json · history/hourly.json<br/>history/daily.json · kept indefinitely"]
        Current["2. Write current.json<br/>Latest observation"]
    end
    Pi -->|Publisher merges public history| History
    History -->|After history writes succeed| Current
    History -->|Selected chart feed| Browser["Dashboard"]
    Current -->|Current conditions| Browser
```

## Public history

Use the existing public R2 bucket for **90 days of five-minute observations**
and **daily summaries without an expiry**. Store five-minute readings by date
using only the fields already published by the dashboard. Keep WeeWX's
completed daily summaries, which can include extrema from live polls between
archive records. A partial day from a replacement Pi must not overwrite a
complete daily summary.

WeeWX collects and buffers locally. The gateway SD card records independently.
A replacement Pi can start collecting on a blank disk. It reads the last
durable observation in R2 and uses its own first observation to close the gap
for SD recovery. Publishing must preserve the existing history and retry when
R2 is unavailable. Use conditional writes when merging or retiring dated detail. The
[data contract](data.md#retained-five-minute-observations) describes retention.

The browser keeps its current feeds: five-minute observations for the latest
24 hours, hourly summaries for short comparisons, and daily summaries for
multi-year charts. The 90-day files provide public recovery and diagnostic
detail without expanding browser downloads.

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
    Timer["Recovery timer · every 15 minutes"] --> Scan{"Missing closed five-minute slots?<br/>Check 90 days of indexed SQLite timestamps"}
    Prior["Replacement Pi reads R2 current.json<br/>Publisher saves recovery-boundary.json"] -.->|Start after the last public reading| Scan
    Scan -->|No| Done["Skip gateway requests"]
    Scan -->|Yes| Fetch["Pi downloads only the affected months"]
    SD["GW3000 logs to SD every five minutes<br/>YYYYMMA.csv and YYYYMMAllsensors_A.csv"] -->|Monthly CSVs| Fetch
    Fetch --> Match["Match sample times within two minutes<br/>Pair garage readings by original logging minute"]
    Match --> Fill["Insert gaps into SQLite and preserve live rows<br/>Next export and publish carry the recovered dates"]
```

Use the same automatic **90-day window** as R2 detail retention. Check only
closed five-minute intervals, with a margin for the collector's latest write.
Read timestamps through the SQLite archive index and compare them with the
expected UTC interval ends. A 90-day scan is bounded to 25,920 slots. For the
replacement gap, use the last durable R2 interval as the lower bound and the
first new local interval as the upper bound, both exclusive. This leaves the
previously published interval in place. A failed R2 read does not establish
a boundary.

If there are no missing intervals, skip gateway requests. Otherwise request
only the local-month CSVs that can match a gap, including the adjacent month
when a sample can align across midnight. Process and limit downloads by month.
Validate files against previously downloaded copies and retry failed months
independently. Require agreement between local and epoch timestamps. The
recovery timer handles catch-up, and WeeWX’s startup catch-up is disabled.

Live records take precedence, including records with individual fields missing.
Keep original SD timestamps and provenance. Leave ambiguous intervals empty.
Rain counters can support an outage total, but recovered five-minute rain stays
missing unless the amount for that interval is established.
