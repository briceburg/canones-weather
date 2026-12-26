"""Assemble static sites with the shared station metadata."""

import json
import os
import re
import shutil
from html import escape
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from canones_weather import station as metadata
from canones_weather.jsonio import load_snapshot
from canones_weather.reference import HOURLY_METRICS, STATIONS, USCRN_STATIONS

REFERENCE_GROUPS = {
    "Regional": (
        ("abiquiu", "Abiquiu Dam", "NM", "#66bfdc", (2, 4)),
        ("valles-caldera", "Valles Caldera", "NM", "#a8ca77", (8, 3)),
        ("santa-fe", "Santa Fe airport", "NM", "#8ca4ff", (14, 5)),
        ("albuquerque", "Albuquerque airport", "NM", "#c3a3f8", (9, 4, 2, 4)),
        ("gila-hot-springs", "Gila Hot Springs", "NM", "#b9d878", (2, 3, 2, 7)),
    ),
    "Coastal": (
        ("bodega", "Bodega Marine", "CA", "#5ad4b1", (7, 5)),
        ("soller", "Port de Sóller", "Mallorca", "#ed9bd1", (13, 4, 5, 4)),
        ("charleston", "Downtown Charleston", "SC", "#fc9089", (4, 5, 4, 8)),
    ),
    "Places of Excellence": (
        ("crozier", "Crozier", "VA", "#cad4e3", (17, 5, 2, 4, 2, 5)),
        ("milwaukee", "Milwaukee airport", "WI", "#a6dfeb", (11, 4, 3, 4, 3, 5)),
    ),
}


def map_url(latitude, longitude, zoom=14):
    return f"https://www.openstreetmap.org/?mlat={latitude}&mlon={longitude}#map={zoom}/{latitude}/{longitude}"


def source_option(key, name, color, *, place="", url=None, dashes=(), checked=False, metrics=None, hourly=()):
    swatch = color
    if dashes:
        stops = []
        offset = 0
        for index, length in enumerate(dashes):
            fill = "transparent" if index % 2 else color
            stops.append(f"{fill} {offset}px {offset + length}px")
            offset += length
        swatch = f"repeating-linear-gradient(90deg, {', '.join(stops)})"
    pattern = " ".join(map(str, dashes))
    name = escape(name)
    input_id = f"reference-{key}" if metrics else f"show-{key}-history"
    attributes = " checked" if checked else ""
    if metrics:
        attributes += f' data-control="{key}" data-metrics="{metrics}"'
    if hourly:
        attributes += f' data-hourly-metrics="{" ".join(hourly)}"'
    map_link = (
        f'<a class="source-map" href="{escape(url)}" aria-label="Map of {name} (opens in a new tab)" '
        'target="_blank" rel="noopener"><span class="map-pin" aria-hidden="true"></span></a>'
        if url
        else ""
    )
    open_button = f'<button type="button" class="source-open" id="{input_id}-open" hidden>↗</button>' if metrics else ""
    return (
        f'<span class="reference-option" data-color="{color}" data-pattern="{pattern}" '
        f'style="--source-color: {color}; --source-swatch: {swatch}">'
        f'<input id="{input_id}" type="checkbox"{attributes} />'
        '<span class="source-swatch" aria-hidden="true"></span>'
        f'<span class="source-location"><span class="source-title"><label for="{input_id}">{name}</label>'
        f'{map_link}</span><span class="source-place">{escape(place)}</span>'
        '<span class="source-state">'
        f'<span class="source-status" id="{input_id}-status" hidden></span>{open_button}'
        "</span></span></span>"
    )


def reference_groups():
    groups = []
    for title, options in REFERENCE_GROUPS.items():
        groups.append(f'<fieldset class="reference-group"><legend>{escape(title)}</legend><div class="reference-grid">')
        for key, name, place, color, dashes in options:
            reference = STATIONS[key]
            metrics = " ".join(("temperature", "rain", *reference.get("additional_metrics", ())))
            url = map_url(reference["latitude"], reference["longitude"])
            hourly = HOURLY_METRICS if key in USCRN_STATIONS else ()
            groups.append(
                source_option(key, name, color, place=place, url=url, dashes=dashes, metrics=metrics, hourly=hourly)
            )
        groups.append("</div></fieldset>")
    return "\n".join(groups)


def render_html(source, station, station_url):
    # JSON string contents need JSON escaping; HTML entities do not work in scripts.
    name_json = json.dumps(station["name"], ensure_ascii=False)[1:-1].replace("<", r"\u003c")
    values = {
        "name": escape(station["name"]),
        "name_json": name_json,
        "timezone": escape(station["timezone"]),
        "latitude": str(station["latitude"]),
        "longitude": str(station["longitude"]),
        "map_url": escape(station_url),
    }

    return re.sub(r"\{\{ station\.(\w+) \}\}", lambda match: values[match[1]], source)


def public_feed(feed, *, check_watermarks=True):
    headers = {"User-Agent": "Canones Weather", "Cache-Control": "no-cache", "Accept-Encoding": "gzip"}
    documents = {}
    for path in ("current.json", *metadata.HISTORY_FILES.values()):
        with urlopen(Request(urljoin(feed, path), headers=headers), timeout=10) as response:
            documents[path] = load_snapshot(response.read())
    metadata.validate_live_feed(documents, check_watermarks=check_watermarks)
    return documents


def check_pages_history(repo_root):
    if os.environ.get("CF_PAGES") != "1" or os.environ.get("CF_PAGES_BRANCH") != "main":
        return
    hostname = urlsplit(os.environ.get("CF_PAGES_URL", "")).hostname or ""
    if hostname != "canones-weather.pages.dev" and not hostname.endswith(".canones-weather.pages.dev"):
        return

    config = json.loads((repo_root / "site/shared/assets/site-config.json").read_text())
    feed = config["environments"]["prod"]["data"]
    try:
        # Public reads may span multiple uploads of the same live dataset.
        public_feed(feed, check_watermarks=False)
    except (OSError, ValueError, TypeError, KeyError) as error:
        url = getattr(error, "url", feed)
        raise SystemExit(f"Publish the station snapshots at {url} then retry the Pages build ({error}).") from error


def build_site(repo_root, output_root):
    station = metadata.load_station()
    station_url = map_url(station["latitude"], station["longitude"], zoom=15)
    for name in ("hub", "canones"):
        source = repo_root / "site" / name
        target = output_root / name
        if target.exists():
            shutil.rmtree(target)
        # Station-specific assets take precedence over shared assets.
        shutil.copytree(repo_root / "site/shared/assets", target / "assets")
        shutil.copytree(source, target, dirs_exist_ok=True)
        shutil.copyfile(repo_root / "site/shared/_headers", target / "_headers")
        config_path = target / "assets/site-config.json"
        config = json.loads(config_path.read_text())
        config["station"] = metadata.station_identity(station)
        config["stale_after_minutes"] = metadata.feed_stale_minutes(station)
        config["history"] = {
            "schema_version": metadata.SCHEMA_VERSION,
            "detail_fields": [field[0] for field in metadata.HISTORY_FIELDS],
            "summary_fields": [field[0] for field in metadata.SUMMARY_FIELDS],
            "interval_seconds": metadata.ARCHIVE_INTERVAL,
            "detail_days": metadata.HISTORY_RETENTION_DAYS,
            "hourly_days": metadata.HOURLY_HISTORY_DAYS,
        }
        page = target / "index.html"
        html = render_html(page.read_text(encoding="utf-8"), station, station_url)
        if name == "canones":
            local_sources = (
                source_option("station", station["name"], "#e4b17b", place="NM", url=station_url, checked=True),
                source_option("garage", "Garage", "#d79f68", dashes=(6, 3)),
            )
            html = html.replace("{{ local_sources }}", "\n".join(local_sources))
            html = html.replace("{{ reference_groups }}", reference_groups())
            feed = config["environments"]["prod"]["data"]
            downloads = [
                {
                    "@type": "DataDownload",
                    "name": label,
                    "encodingFormat": "application/json",
                    "contentUrl": urljoin(feed, path),
                }
                for path, label in (
                    ("current.json", "Current local observations"),
                    (metadata.HISTORY_FILES["recent"], "Five-minute local observations"),
                    (metadata.HISTORY_FILES["hourly"], "Hourly local summaries"),
                    (metadata.HISTORY_FILES["daily"], "Daily local summaries"),
                )
            ]
            html = html.replace("{{ observation_downloads }}", json.dumps(downloads).replace("<", r"\u003c"))
            html = html.replace("{{ daily_history_url }}", escape(urljoin(feed, metadata.HISTORY_FILES["daily"])))
            sample_path = target / "data/sample/current.json"
            sample = json.loads(sample_path.read_text())
            if any(sample["station"][key] != station[key] for key in ("id", "timezone")):
                raise ValueError("Regenerate sample fixtures after changing the station ID or time zone")
            config["sample_observed_at"] = sample["observed_at"]
            sample["station"]["name"] = station["name"]
            sample_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        page.write_text(html, encoding="utf-8")
        config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
