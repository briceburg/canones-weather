# Station disaster recovery

The Pi's WeeWX SQLite database is the complete station archive. Its five-minute
records summarize live polls, and it holds daily summaries and recovery
provenance. The GW3000 and the publisher have independent roles.

| Copy | Created by | What it protects |
| --- | --- | --- |
| GW3000 SD card | The gateway writes primary and auxiliary CSV samples every five minutes while powered and receiving sensor data. | A second recording path during a Pi, collector, or gateway-to-Pi network outage. The card holds gateway samples and rain counters. |
| Off-Pi SQLite backup | An operator runs `bin/pi backup` from another machine. SQLite makes a consistent copy of the running archive, then the command downloads it and checks its integrity. | Restoring the archive, daily summaries, and recovery provenance through the last backed-up record. |
| Off-site copy | An operator places a verified SQLite backup in private storage outside the property. | Loss of the Pi, gateway, or other equipment at the site. The repository has no scheduled off-site backup or retention job. |
| Public R2 snapshots | The Pi publisher uploads the latest exported JSON when the WAN is available. | Dashboard continuity with last-known observations. The snapshots contain rolling resolutions and summaries, so they cannot restore the complete archive. |

## Identify the outage

| Failure | Expected behavior | Recovery |
| --- | --- | --- |
| WeeWX stops or the Pi loses power | The gateway can continue logging independently. The public timestamps stop advancing. | Restart the Pi or collector, confirm new archive records appear, and check SD recovery's candidates and failed files. |
| Pi disk fails or the Pi is lost | The gateway can continue logging. The prior SQLite archive is available through the latest surviving backup. | Restore a verified private backup to the replacement collector. Resume collection, then use the SD files for eligible gaps since the backup. |
| LAN or local DNS fails | WeeWX can miss polls if it loses its path to the gateway. A powered gateway with sensor reception can continue writing the SD card. | Restore connectivity and gateway name resolution. Check the raw SD timestamps and collector logs before judging coverage. |
| WAN fails and LAN remains available | WeeWX and SD logging continue. R2 publishing stalls, and the dashboard ages its last public snapshot. | Check the local archive and exports first. When the connection returns, the publisher sends current snapshots. |
| GW3000 loses power, storage, or sensor reception | With the gateway down, neither collector nor card has new samples. If only the card fails, the Pi can still collect live. If only a sensor drops out, both can have missing readings for that sensor. | Restore the failed component and verify each affected field. Record gaps where no valid sample survived. |
| Site-wide power or equipment loss | Collection stops on both paths when both devices are down. | Restore the latest surviving archive backup. Use any surviving card files for overlap and leave unsupported gaps visible. |

## Restore and verify

1. Keep an untouched private backup. Test restoration into a separate SQLite
   database with `PRAGMA integrity_check`. Check the latest timestamp, archive
   row count, and recovery provenance tables if present.
2. Before replacing a database, stop the weather collector and its recovery
   timer. Preserve the existing database and any SQLite sidecars together.
   Restore the verified copy to the archive path configured in WeeWX, with the
   pilot service account's ownership and access. The radio-pad service can
   continue running throughout.
3. Resume the collector and confirm that a new record and a consistent set of
   exports appear. Confirm the dataset ID matches the archive before restarting
   scheduled recovery and verify the public observation timestamp after
   publishing resumes.
4. Save the SD inventory and CSVs covering the outage, then
   [replay on an archive copy](../deploy/raspberry-pi/README.md#replay-a-saved-sd-capture).
   Automatic recovery scans the last 31 days of the pilot archive and only
   fills absent intervals between existing records. It preserves live rows,
   including rows with individual fields missing. A prolonged outage can extend
   beyond the automatic recovery window.

SD samples can restore outdoor temperature, humidity, wind, gust, wind
direction, solar radiation, and UV when present. A uniquely paired auxiliary
sample can also restore garage temperature and humidity. A failed auxiliary file
can leave the garage fields empty while primary recovery continues. A gateway
sample does not reconstruct WeeWX's original polling aggregates. Rain counters
can establish a total across a window, but recovered rows currently leave rain
missing. Use the replay command's rain-window audit to compare counter bounds
with an uninterrupted archive, including the first surviving live interval
after the gap.
