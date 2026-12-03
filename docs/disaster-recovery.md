# Station outage recovery

```mermaid
flowchart TD
    Gateway["GW3000"] -->|Live readings| Pi["WeeWX on the Pi<br/>SQLite archive"]
    Pi -->|Export public fields| Publisher["Pi publisher"]
    subgraph R2["Public R2 · canones/"]
        Detail["history/detail/YYYY-MM-DD.json<br/>90 days of five-minute readings"]
        History["history/recent.json<br/>history/hourly.json<br/>history/daily.json · kept indefinitely"]
        Current["current.json<br/>Latest observation"]
    end
    Publisher -->|Merge by UTC date| Detail
    Publisher -->|Preserve earlier summaries| History
    Publisher -->|Write after history| Current
    History -->|Fetch the selected resolution| Browser["Dashboard"]
    Current --> Browser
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
R2 is unavailable. Apply changes to the affected dates without replacing
earlier dates or losing updates from a concurrent publish.

The browser keeps its current feeds: five-minute observations for the latest
24 hours, hourly summaries for short comparisons, and daily summaries for
multi-year charts. The 90-day files provide public recovery and diagnostic
detail without expanding browser downloads.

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
    Timer["Recovery timer · every 15 minutes"] --> Scan{"Any missing five-minute slots?<br/>Check 90 days of indexed SQLite timestamps"}
    Prior["On replacement: read R2 current.json<br/>Save recovery-boundary.json"] -.->|Check before the first local record| Scan
    Scan -->|No| Done["Skip gateway requests"]
    Scan -->|Yes| Files["Fetch only affected SD months<br/>YYYYMMA.csv and YYYYMMAllsensors_A.csv"]
    Files --> Match["Match timestamps within two minutes<br/>Pair garage samples by original logging minute"]
    Match --> Fill["Insert eligible gaps and keep live rows<br/>Next export publishes the recovered dates"]
```

Use the same automatic **90-day window** as R2 detail retention. Check only
closed five-minute intervals, with a margin for the collector's latest write.
Read timestamps through the SQLite archive index and compare them with the
expected UTC interval ends. A 90-day scan is bounded to 25,920 slots. For the
replacement gap, use the last durable R2 interval as the lower bound and the
first new local interval as the upper bound, both exclusive. Keep already
published intervals in the coverage check. A failed R2 read does not establish
a boundary.

If there are no missing intervals, skip gateway requests. Otherwise request
only the local-month CSVs that can match a gap, including the adjacent month
when a sample can align across midnight. Process and limit downloads by month.
Validate files against previously downloaded copies and retry failed months
independently. Log gaps found, rows recovered,
and failed files so a run with zero candidates can be distinguished from a
complete archive.

Live records take precedence, including records with individual fields missing.
Keep original SD timestamps and provenance. Leave ambiguous intervals empty.
Rain counters can support an outage total, but recovered five-minute rain stays
missing unless the amount for that interval is established.
