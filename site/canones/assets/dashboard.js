import { settings } from "./common.js";
import { seasonalRows } from "./seasons.js";
import { DAY, HOUR, HOURLY_PRESET_DAYS, calendarDayOffset, historyCadence, shiftWindow, timeDomain, timelineWindow, utcDates, windowFromPercent } from "./timeline.js";

const $ = (id) => document.getElementById(id);
const stationFormat = (options) => new Intl.DateTimeFormat("en-US", {timeZone: settings.station.timezone, ...options});
const dateParts = {month: "short", day: "numeric", year: "numeric"};
const timeParts = {hour: "numeric", minute: "2-digit", timeZoneName: "short"};
const dateFormat = stationFormat(dateParts);
const timeFormat = stationFormat({...dateParts, ...timeParts});
const hourFormat = stationFormat({weekday: "short", hour: "numeric"});
const recentTickFormat = stationFormat({weekday: "short", hour: "numeric", minute: "2-digit"});
const weekdayFormat = stationFormat({weekday: "short"});
const clockFormat = stationFormat({...timeParts, hour12: true, second: "2-digit"});
function renderClock() {
  const now = new Date();
  $("station-clock").dateTime = now.toISOString();
  $("station-clock").textContent = clockFormat.formatToParts(now)
    .map(({type, value}) => type === "dayPeriod" ? value.toLowerCase() : value)
    .join("");
}
renderClock();
setInterval(renderClock, 1000);
let chart;
let chartRequested = false;
const chartUpdate = {replaceMerge: ["title", "grid", "legend", "tooltip", "xAxis", "yAxis", "dataZoom", "series"]};
function chartSource(input) {
  const {color, pattern} = input.closest(".reference-option").dataset;
  return {
    input,
    name: input.labels[0].textContent,
    color,
    pattern: pattern ? pattern.split(" ").map(Number) : "solid",
    status: $(`${input.id}-status`),
  };
}
const stationSource = chartSource($("show-station-history"));
const garageSource = chartSource($("show-garage-history"));
const {input: stationInput} = stationSource;
const {input: garageInput} = garageSource;
const garageActive = () => state.showGarage && state.metric === "temperature";
const localHistoryActive = () => state.showStation || garageActive();
const references = [...document.querySelectorAll("[data-control]")].map((input) => ({
  ...chartSource(input),
  key: input.dataset.control,
  daily: input.dataset.metrics.split(" "),
  hourly: input.dataset.hourlyMetrics?.split(" ") ?? [],
  open: $(`${input.id}-open`),
  selected: false,
  feeds: {},
}));
const referenceRefresh = {daily: HOUR, hourly: HOUR / 4};
const referencePeriods = {week: "7d", month: "30d"};
const hourlyDelay = 3 * HOUR;
const periodDays = { day: 1, week: HOURLY_PRESET_DAYS, month: 30, year: 365, all: Infinity };
const seasonalPeriods = ["seasons", "monsoon"];
const minute = HOUR / 60;
const archiveStep = 5 * minute;
const detailRetention = 90 * DAY;
const detailFields = ["temperature_c", "humidity_pct", "wind_speed_m_s", "wind_gust_m_s", "rain_mm", "solar_w_m2"];
const summaryFields = [...detailFields, "temperature_min_c", "temperature_max_c"];
const garageFields = ["garage_temperature_c", "garage_temperature_min_c", "garage_temperature_max_c"];
const seasonCache = new WeakMap();
const clippedRows = new WeakMap();
const state = {
  mode: settings.default_mode,
  metric: "temperature",
  pressure: "sea",
  period: "day",
  units: "us",
  history: {},
  detail: new Map(),
  viewport: null,
  showStation: true,
  showGarage: false,
};
let currentFeed = {};
function stationFeed() {
  const path = state.mode === "sample" ? "./data/sample/" : settings.feed;
  return path && new URL(path, location.href);
}
function historyEnd() {
  return state.mode === "sample" ? Date.parse(settings.sample_observed_at) : Date.now();
}
function archiveThrough() {
  return Math.max(currentFeed.data?.observedAt ?? -Infinity, state.history.recent?.data?.throughTime ?? -Infinity);
}
function detailStart(through = archiveThrough()) {
  if (state.mode !== "live" || !numeric(through)) return Infinity;
  const recordStart = parseTimestamp(currentFeed.data?.record_started_at);
  return Math.max(Math.floor((through - detailRetention) / DAY) * DAY,
    numeric(recordStart) ? recordStart : state.history.recent?.data?.recordStartedAt ?? -Infinity);
}
function chartCadence(end = historyEnd()) {
  const recentThrough = archiveThrough();
  if (state.period === "day" && !state.viewport && recentThrough === -Infinity) return "recent";
  const start = detailStart(recentThrough);
  const cadence = historyCadence(periodDays[state.period], state.viewport, end, recentThrough, start);
  const hourlyStart = Math.floor(recentThrough / HOUR) * HOUR - 30 * DAY;
  return cadence === "hourly" && state.period === "day" && numeric(start) && state.viewport?.to <= hourlyStart
    ? "daily" : cadence;
}
function supportsMetric(source, cadence) {
  return source[cadence]?.includes(state.metric) ?? false;
}
function referencePreset(source) {
  if (supportsMetric(source, "hourly")) return "week";
  return supportsMetric(source, "daily") ? "month" : null;
}
function availability({loaded, failed, visible}) {
  if (loaded && !visible) return "No readings";
  return !loaded && failed ? "Unavailable" : "";
}
function sourceStatus({input, status, open}, message) {
  const description = message ? status.id : open && !open.hidden ? open.id : null;
  if (status.textContent === message && input.getAttribute("aria-describedby") === description) return;
  status.textContent = message;
  status.hidden = !message;
  status.title = message === "No readings" ? "No readings in this window" : "";
  if (description) input.setAttribute("aria-describedby", description);
  else input.removeAttribute("aria-describedby");
}
let timelineDomain = null;
let renderWindow;
function rememberViewport(event) {
  if (!timelineDomain) return;
  const zoom = event.batch?.[0] ?? event;
  if (timelineDomain.seasonal) {
    const {start, end} = numeric(zoom.start) ? zoom : chart.getOption().dataZoom[0];
    state.viewport = {start, end};
    renderPeriodSelection();
    renderWindow();
    scheduleViewportLink();
    return;
  }
  // Plot selection and date entry supply timestamps. The slider and wheel supply percentages.
  const view = numeric(zoom.startValue) && numeric(zoom.endValue)
    ? {from: zoom.startValue, to: zoom.endValue}
    : windowFromPercent(timelineDomain, zoom);
  if (!(view.from < view.to)) return;
  const previous = timelineDomain.cadence === "detail" ? utcDates(state.viewport).join() : null;
  state.viewport = timelineWindow(timelineDomain, periodDays[state.period], view);
  scheduleViewportLink();
  const cadence = chartCadence(timelineDomain.end);
  if (cadence !== timelineDomain.cadence ||
      (cadence === "detail" && previous !== utcDates(state.viewport).join())) {
    renderChart();
  } else {
    renderPeriodSelection();
    renderWindow(state.viewport);
  }
}
function currentWindow() {
  return timelineWindow(timelineDomain, periodDays[state.period], state.viewport);
}
function zoomValues({from, to}) {
  return {startValue: from, endValue: to};
}
function zoomTo(view) {
  chart.dispatchAction({type: "dataZoom", ...zoomValues(view)});
}
function moveWindow(direction) {
  const view = currentWindow();
  const span = view.to - view.from;
  const offset = timelineDomain.cadence === "daily"
    ? calendarDayOffset(view.from, direction * Math.max(1, Math.round(span / DAY)), settings.station.timezone)
    : direction * span;
  const next = shiftWindow(timelineDomain, view, offset);
  if (next.from !== view.from) zoomTo(next);
}
$("timeline-earlier").addEventListener("click", () => moveWindow(-1));
$("timeline-later").addEventListener("click", () => moveWindow(1));
$("timeline-dates").addEventListener("toggle", (event) => {
  if (!event.target.open || !timelineDomain || timelineDomain.seasonal) return;
  const {from, to} = currentWindow();
  // A datetime-local field has no timezone. The labels define its values as UTC.
  $("timeline-from").valueAsNumber = Math.floor(from / minute) * minute;
  $("timeline-to").valueAsNumber = Math.ceil(to / minute) * minute;
  $("timeline-dates-error").textContent = "";
});
$("timeline-dates-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!timelineDomain || timelineDomain.seasonal) return;
  const from = $("timeline-from").valueAsNumber;
  const to = $("timeline-to").valueAsNumber;
  const error = $("timeline-dates-error");
  if (!(from < to)) {
    error.textContent = "Choose an end time after the start time.";
    return;
  }
  if (from >= timelineDomain.end || to <= timelineDomain.start) {
    error.textContent = "Choose dates that overlap the chart timeline.";
    return;
  }
  error.textContent = from <= timelineDomain.start - minute || to >= timelineDomain.end + minute
    ? "Range limited to the chart timeline." : "";
  zoomTo({from, to});
});

const numeric = (value) => typeof value === "number" && Number.isFinite(value);
const rounded = (value, decimals = 1) =>
  numeric(value) ? value.toFixed(decimals) : "—";
const parseTimestamp = (value) =>
  typeof value === "string" && /(?:Z|[+-]\d\d:\d\d)$/.test(value) ? Date.parse(value) : NaN;
const temp = (value) =>
  numeric(value) ? (state.units === "us" ? (value * 9) / 5 + 32 : value) : null;
const speed = (value) =>
  numeric(value) ? value * (state.units === "us" ? 2.236936 : 1) : null;
const rain = (value) =>
  numeric(value) ? value / (state.units === "us" ? 25.4 : 1) : null;
const pressure = (hpa) =>
  numeric(hpa) ? hpa / (state.units === "us" ? 33.8638866667 : 1) : null;
const pressureTypes = {
  sea: {label: "Sea-level pressure", field: "sea_level_pressure_hpa"},
  station: {label: "Station pressure", field: "station_pressure_hpa"},
  altimeter: {label: "Altimeter setting", field: "altimeter_hpa"},
};
const optionalFields = [...garageFields, ...Object.values(pressureTypes).map(({field}) => field)];
const units = () => ({
  pressure: state.units === "us" ? "inHg" : "hPa",
  temperature: state.units === "us" ? "°F" : "°C",
  wind: state.units === "us" ? "mph" : "m/s",
  rain: state.units === "us" ? "in" : "mm",
  humidity: "%",
  solar: "W/m²",
});

const metrics = {
  temperature: {label: "Temperature", field: "temperature_c", convert: temp},
  get pressure() { return {...pressureTypes[state.pressure], convert: pressure}; },
  humidity: {label: "Relative humidity", field: "humidity_pct"},
  wind: {label: "Average wind speed", field: "wind_speed_m_s", convert: speed},
  rain: {label: "Precipitation", field: "rain_mm", convert: rain},
  solar: {label: "Solar irradiance", field: "solar_w_m2"},
};
const partialBarStyle = {
  decal: {symbol: "rect", dashArrayX: [1, 0], dashArrayY: [2, 3], rotation: Math.PI / 4, color: "rgba(0, 0, 0, .55)"},
};

function validEnvelope(data) {
  if (data.schema_version !== 1 || data.kind !== state.mode)
    throw new Error("The feed does not match the selected data source.");
}
function parseRows(rows, through, validate) {
  let previous = -Infinity;
  return rows.map((row) => {
    const at = parseTimestamp(row.at);
    if (!numeric(at) || at <= previous || at > through) throw new Error("Invalid feed timestamps");
    previous = at;
    validate(row, at);
    return {...row, at};
  });
}
function validCurrent(data) {
  validEnvelope(data);
  const observedAt = parseTimestamp(data.observed_at);
  if (
    data.station?.id !== settings.station.id ||
    !numeric(observedAt) ||
    !data.outdoor ||
    (state.mode === "live" && !data.deployment?.dataset_id) ||
    typeof data.outdoor.verified !== "boolean" ||
    typeof data.outdoor.source !== "string"
  )
    throw new Error("The observation feed is incomplete.");
  for (const field of [
    "temperature_c",
    "humidity_pct",
    "wind_speed_m_s",
    "wind_gust_m_s",
    "wind_direction_deg",
    "rain_today_mm",
    "solar_w_m2",
    "uv_index",
  ]) {
    if (data.outdoor[field] !== null && !numeric(data.outdoor[field]))
      throw new Error("An observation contains an invalid value.");
  }
  return {...data, observedAt};
}
function validHistory(data, cadence) {
  validEnvelope(data);
  const throughTime = parseTimestamp(data.through);
  const recordStartedAt = parseTimestamp(data.record_started_at);
  if (
    data.station_id !== settings.station.id ||
    data.cadence !== cadence ||
    !numeric(throughTime) ||
    !numeric(recordStartedAt) ||
    !Array.isArray(data.rows) ||
    (state.mode === "live" && !data.deployment?.dataset_id)
  )
    throw new Error("The history feed is incomplete.");
  const rows = parseRows(data.rows, throughTime, (row, at) => {
    if (cadence !== "recent" && at >= throughTime) throw new Error("History includes an unfinished interval.");
    validateHistoryFields(row, cadence !== "recent");
  });
  const history = {...data, throughTime, recordStartedAt, rows};
  if (!matchesCurrentDataset(history)) throw new Error("Current observations use a different history dataset.");
  return history;
}
function validateHistoryFields(row, summary) {
  for (const field of summary ? summaryFields : detailFields)
    if (row[field] !== null && !numeric(row[field])) throw new Error("History contains an invalid value.");
  for (const field of optionalFields)
    if (row[field] != null && !numeric(row[field])) throw new Error("History contains an invalid value.");
}
function archivePhase() {
  return (currentFeed.data ?? state.history.recent?.data)?.deployment?.phase;
}
function validDetail(data, date) {
  if (data.expired === true) return {rows: []};
  validEnvelope(data);
  const phase = archivePhase();
  if (data.station_id !== settings.station.id || data.date !== date || !Array.isArray(data.rows) ||
      !phase || !data.deployment?.dataset_id || data.deployment.phase !== phase)
    throw new Error("Archive detail does not match the station or date.");
  const start = Date.parse(date);
  return {...data, rows: parseRows(data.rows, start + DAY - 1, (row, at) => {
    if (at < start) throw new Error("An observation is outside its archive date.");
    validateHistoryFields(row, false);
  })};
}
function validReference(data, key, cadence) {
  const hourly = cadence === "hourly";
  const through = hourly ? parseTimestamp(data.through) : Infinity;
  if (data.schema_version !== 1 || data.kind !== "reference" || data.source?.id !== key ||
      data.source.type !== "observed" || typeof data.source.name !== "string" ||
      !numeric(data.source.elevation_m) || !Array.isArray(data[cadence]) || !data[cadence].length ||
      (hourly ? !numeric(through) :
        !Number.isFinite(Date.parse(data.start_date)) || !Number.isFinite(Date.parse(data.end_date))))
    throw new Error("Invalid reference metadata");
  const rows = parseRows(data[cadence], hourly ? through - HOUR : through, (row, at) => {
    if (hourly && at % HOUR !== 0) throw new Error("Invalid reference hour");
    for (const field of ["temperature_min_c", "temperature_max_c", "rain_mm"])
      if (row[field] !== null && !numeric(row[field])) throw new Error("Invalid reference value");
    for (const field of ["humidity_pct", "wind_speed_m_s", "solar_w_m2"])
      if (row[field] != null && (!numeric(row[field]) || row[field] < 0))
        throw new Error("Invalid reference value");
    if (numeric(row.rain_mm) && row.rain_mm < 0 || numeric(row.temperature_min_c) &&
        numeric(row.temperature_max_c) && row.temperature_min_c > row.temperature_max_c || row.humidity_pct > 100)
      throw new Error("Invalid reference range");
  });
  return {...data, [cadence]: rows};
}
function matchesCurrentDataset(history) {
  const currentDataset = currentFeed.data?.deployment?.dataset_id;
  return !currentDataset || history.deployment?.dataset_id === currentDataset;
}
async function refreshFeed(entry, url, validate, {maxAge = -Infinity, retryFailed = false} = {}) {
  const now = Date.now();
  if (entry.loading || (now - entry.checkedAt < maxAge && !(retryFailed && entry.failed))) return false;
  const {data, failed} = entry;
  entry.loading = true;
  entry.checkedAt = now;
  try {
    const response = await fetch(url, {signal: AbortSignal.timeout(15000), cache: "no-cache"});
    if (!response.ok) throw new Error(`Feed returned HTTP ${response.status}.`);
    const etag = response.headers.get("etag");
    if (!etag || etag !== entry.etag) {
      entry.data = validate(await response.json());
      entry.etag = etag;
    }
    entry.failed = false;
  } catch {
    entry.failed = true;
  } finally {
    entry.loading = false;
  }
  return !data || data !== entry.data || failed !== entry.failed;
}
function notice(text, error = false) {
  $("notice-text").textContent = text;
  $("notice").classList.toggle("error", error);
}
function selected(group, value) {
  for (const button of document.querySelectorAll(`[data-${group}]`))
    button.setAttribute("aria-pressed", String(button.dataset[group] === value));
}
function renderPeriodSelection() {
  const custom = state.viewport !== null;
  selected("period", custom ? null : state.period);
  $("custom-period").hidden = !custom;
  $("custom-period").title = numeric(state.viewport?.from)
    ? `${timeFormat.format(new Date(state.viewport.from))} – ${timeFormat.format(new Date(state.viewport.to))}`
    : "Custom history window";
}
function resetViewport() {
  state.viewport = null;
  $("timeline-dates").open = false;
}
function resetPresetSources() {
  const cadence = chartCadence();
  const chosen = references.filter((source) => source.selected);
  for (const source of chosen) source.selected = supportsMetric(source, cadence);
  if (chosen.length && !chosen.some((source) => source.selected))
    state.showStation = stationInput.checked = true;
}
function restoreChartLink() {
  const query = new URLSearchParams(location.search);
  const options = {
    period: [...Object.keys(periodDays), ...seasonalPeriods], metric: Object.keys(metrics), pressure: Object.keys(pressureTypes),
    units: ["us", "metric"], mode: ["live", "sample"],
  };
  for (const [key, values] of Object.entries(options)) {
    const value = query.get(key);
    if (values.includes(value)) state[key] = value;
    selected(key, state[key]);
  }
  const sources = new Set(query.getAll("source"));
  for (const source of references) source.selected = sources.has(source.key);
  state.showStation = stationInput.checked = query.get("station") !== "0";
  state.showGarage = garageInput.checked = query.get("garage") === "1";
  if (seasonalPeriods.includes(state.period)) {
    const [start, end] = (query.get("zoom") ?? "").split(",").map(Number);
    if (start >= 0 && start < end && end <= 100) state.viewport = {start, end};
  } else {
    const from = parseTimestamp(query.get("from")), to = parseTimestamp(query.get("to"));
    if (from < to && from < historyEnd()) state.viewport = {from, to};
  }
}
function chartLink() {
  const {period, metric, units, mode, showStation, viewport} = state;
  const query = new URLSearchParams({period, metric, units, mode});
  const cadence = chartCadence();
  for (const source of references)
    if (source.selected && supportsMetric(source, cadence)) query.append("source", source.key);
  if (metric === "pressure") query.set("pressure", state.pressure);
  if (!showStation) query.set("station", "0");
  if (state.showGarage) query.set("garage", "1");
  if (numeric(viewport?.from) && numeric(viewport?.to)) {
    query.set("from", new Date(viewport.from).toISOString());
    query.set("to", new Date(viewport.to).toISOString());
  } else if (numeric(viewport?.start) && numeric(viewport?.end))
    query.set("zoom", `${viewport.start.toFixed(4)},${viewport.end.toFixed(4)}`);
  const url = new URL(location.href);
  url.search = query;
  url.hash = "history";
  return url;
}
let chartPointer = null;
let viewportLinkPending = false;
let viewportLinkTimer;
function syncChartLink() {
  clearTimeout(viewportLinkTimer);
  viewportLinkPending = false;
  const url = chartLink();
  if (url.href !== location.href) window.history.replaceState(window.history.state, "", url);
  return url;
}
function scheduleViewportLink() {
  viewportLinkPending = true;
  clearTimeout(viewportLinkTimer);
  if (chartPointer === null) viewportLinkTimer = setTimeout(syncChartLink, 150);
}
$("chart").addEventListener("pointerdown", ({pointerId}) => {
  chartPointer = pointerId;
  clearTimeout(viewportLinkTimer);
});
for (const event of ["pointerup", "pointercancel"]) window.addEventListener(event, ({pointerId}) => {
  if (pointerId !== chartPointer) return;
  chartPointer = null;
  if (viewportLinkPending) scheduleViewportLink();
});
let copyFeedbackTimer;
$("copy-chart-link").addEventListener("click", async () => {
  const url = syncChartLink();
  const status = $("chart-link-status");
  clearTimeout(copyFeedbackTimer);
  try {
    await navigator.clipboard.writeText(url.href);
    status.textContent = "Link copied.";
  } catch {
    status.textContent = "Link is in the address bar.";
  }
  copyFeedbackTimer = setTimeout(() => { status.textContent = ""; }, 2500);
});
function renderCurrent() {
  const data = currentFeed.data;
  const observation = data?.outdoor ?? {};
  $("pilot-notice").hidden =
    state.mode === "sample" ||
    (data?.deployment?.phase === "production" && observation.verified);
  if (data?.deployment?.notice)
    $("pilot-notice-text").textContent = data.deployment.notice;

  const unverified = data?.kind === "live" && !observation.verified;
  $("temperature-label").textContent = unverified
    ? "Primary temperature · unverified"
    : "Outdoor temperature";
  $("humidity-label").textContent = unverified
    ? "Primary humidity · unverified"
    : "Outdoor relative humidity";
  const u = units();
  $("temperature").textContent = rounded(temp(observation.temperature_c));
  $("humidity").textContent = rounded(observation.humidity_pct, 0);
  $("wind").textContent = rounded(speed(observation.wind_speed_m_s));
  $("rain").textContent = rounded(
    rain(observation.rain_today_mm),
    state.units === "us" ? 2 : 1,
  );
  const readings = data?.pressure;
  const sea = numeric(readings?.sea_level_pressure_hpa);
  const digits = state.units === "us" ? 2 : 1;
  $("pressure-label").textContent = sea ? "Sea-level pressure · calculated" : "Station pressure";
  $("pressure").textContent = rounded(pressure(sea ? readings.sea_level_pressure_hpa : readings?.station_pressure_hpa), digits);
  const change = readings?.station_change_3h_hpa;
  const trend = Math.abs(change) < 0.5 ? "Steady" : change > 0 ? "Rising" : "Falling";
  $("pressure-trend").textContent = numeric(change)
    ? `${trend} · Station ${change > 0 ? "+" : ""}${rounded(pressure(change), digits)} ${u.pressure} in 3 h`
    : "Station change over 3 hours unavailable";
  $("solar").textContent = rounded(observation.solar_w_m2, 0);
  const direction = numeric(observation.wind_direction_deg)
    ? ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][
        Math.round(observation.wind_direction_deg / 45) % 8
      ]
    : "—";
  $("gust").textContent =
    `Gust ${rounded(speed(observation.wind_gust_m_s))} ${u.wind} · ${direction}`;
  $("uv").textContent = `UV index ${rounded(observation.uv_index)}`;
  for (const label of document.querySelectorAll("[data-unit]"))
    label.textContent = ` ${u[label.dataset.unit]}`;
  $("observed-at").textContent = data
    ? `${data.kind === "sample" ? "Sample observation" : "Observed"} · ${timeFormat.format(data.observedAt)}`
    : currentFeed.loading
      ? "Connecting to the selected feed…"
      : "No observation available.";
  $("provenance").textContent =
    data?.kind === "sample"
      ? "Sample values only. Live sensor mapping is unverified."
      : data
        ? `${observation.source} · ${observation.verified ? "Sensor mapping verified." : "Sensor mapping unverified."}`
        : "Sensor provenance is unavailable.";
  renderStatus();
}
function renderStatus() {
  const status = $("status");
  status.className = "tag";
  if (state.mode === "sample") {
    status.classList.add("sample");
    status.textContent = "Sample data";
    return;
  }
  if (!currentFeed.data) {
    status.classList.add("error");
    status.textContent = currentFeed.loading ? "Connecting" : "Unavailable";
    return;
  }
  const age = (Date.now() - currentFeed.data.observedAt) / 60000;
  const stale = age > settings.stale_after_minutes;
  const clockError = age < -5;
  status.classList.add(stale || clockError ? "stale" : "fresh");
  status.textContent = clockError
    ? "Check timestamp"
    : stale
      ? "Last known data"
      : "Recent observation";
  if (clockError)
    notice(
      "The observation time is in the future. Check the station clock before using these readings.",
      true,
    );
  else if (stale)
    notice(
      "These are last-known readings. The station has not reported a recent observation.",
      true,
    );
}
function rowsThrough(rows, cutoff) {
  if (!rows?.length) return [];
  if (rows.at(-1).at <= cutoff) return rows;
  const previous = clippedRows.get(rows);
  // A moving cutoff reuses the same rows until it crosses a reading.
  if (previous && (previous.at(-1)?.at ?? -Infinity) <= cutoff && rows[previous.length].at > cutoff)
    return previous;
  const clipped = rows.filter((row) => row.at <= cutoff);
  clippedRows.set(rows, clipped);
  return clipped;
}
function groupedRows(rows, seasonal) {
  if (!seasonal || !rows.length) return rows;
  let summaries = seasonCache.get(rows);
  if (!summaries) {
    summaries = {};
    seasonCache.set(rows, summaries);
  }
  return summaries[state.period] ??= seasonalRows(rows, state.period === "monsoon", settings.station.timezone);
}
function datedHistory(end) {
  const feeds = utcDates(state.viewport).map((date) => state.detail.get(date)).filter(Boolean);
  const rows = rowsThrough(feeds.flatMap(({data}) => data?.rows ?? []), Math.min(end, archiveThrough()));
  // A null point breaks the line across an absent archive interval.
  return {
    rows: rows.flatMap((row, index) => {
      const previous = rows[index - 1];
      return previous && row.at - previous.at > archiveStep ? [{at: previous.at + archiveStep}, row] : [row];
    }),
    loaded: feeds.some(({data}) => data),
    loading: feeds.some(({loading, data}) => loading && !data),
    failed: feeds.some(({failed}) => failed),
  };
}
function chartReferences(cadence, end, seasonal, hasReferenceValue) {
  const activeSources = [];
  let hasReferenceOptions = false;
  for (const source of references) {
    const {input, open} = source;
    const preset = referencePreset(source);
    const eligible = supportsMetric(source, cadence);
    hasReferenceOptions ||= Boolean(preset);
    input.disabled = !preset && !source.selected;
    input.checked = source.selected;
    input.labels[0].title = preset && !eligible && !source.selected ? `Opens the ${referencePeriods[preset]} view` : "";
    open.hidden = !preset || eligible || !source.selected;
    if (!open.hidden) {
      open.title = `Open ${referencePeriods[preset]} for ${source.name}`;
      open.setAttribute("aria-label", open.title);
    }
    sourceStatus(source, preset ? "" : "No data");
    if (eligible && source.selected) {
      activeSources.push(source);
      loadReference(source, cadence);
    }
  }
  const showReferences = activeSources.length > 0;
  // A reference hour must be complete at the live or sample cutoff.
  const hourly = cadence === "hourly";
  const referenceInterval = hourly ? HOUR : 0;
  const selectedReferences = activeSources.map((source) => {
    const {data, failed, loading} = source.feeds[cadence];
    const rows = rowsThrough(data?.[cadence], end - referenceInterval);
    return {source, rows, last: rows.findLast(hasReferenceValue), loaded: Boolean(data), failed, loading};
  });
  const comparisons = selectedReferences.flatMap(({source, rows, last}) =>
    last ? [{source, rows: groupedRows(rows, seasonal)}] : []);
  const controlNote = !hasReferenceOptions ? "No references report this measurement."
    : !showReferences ? "Choose a station to compare."
    : selectedReferences.map(({source: {name}, last, loaded, failed, loading}) => {
      if (!loaded) return loading ? `Loading ${name}…` : `${name} could not be loaded. Reselect to retry.`;
      const coverageEnd = last && last.at + referenceInterval;
      const lag = last && hourly && state.mode === "live" && end - coverageEnd > hourlyDelay;
      const coverage = last ? `through ${(hourly ? timeFormat : dateFormat).format(coverageEnd)}`
        : state.mode === "sample" ? "no values for this measurement before the sample ends"
        : "no values for this measurement";
      return [name, coverage, lag ? "delayed" : "", failed ? "refresh failed" : ""].filter(Boolean).join(" · ");
    }).join(" | ");
  return {selectedReferences, comparisons, controlNote, showReferences, hasReferenceOptions};
}

function renderChart() {
  if (!chartRequested) return;
  const end = historyEnd();
  const cadence = chartCadence(end);
  const detail = cadence === "detail";
  loadHistory(cadence);
  if (!chart) return;
  renderPeriodSelection();
  const seasonal = seasonalPeriods.includes(state.period);
  $("monsoon-source").hidden = state.period !== "monsoon";
  const days = periodDays[state.period];
  const daily = !seasonal && cadence === "daily";
  const recent = cadence === "recent" || detail;
  const historyFeed = localHistoryActive() && state.history[cadence];
  const loadedHistory = historyFeed?.data;
  const history = loadedHistory && matchesCurrentDataset(loadedHistory) ? loadedHistory : null;
  const resolution = seasonal ? (state.period === "monsoon" ? "Monsoon" : "Seasonal")
    : daily ? "Daily" : recent ? "Five-minute" : "Hourly";
  const dated = detail && localHistoryActive() ? datedHistory(end) : null;
  let rows = dated?.rows ?? groupedRows(rowsThrough(history?.rows, end), seasonal);
  const localFeed = dated ?? historyFeed;
  const localLoaded = dated?.loaded ?? Boolean(history);
  const {label, field, convert = (value) => numeric(value) ? value : null} = metrics[state.metric];
  const stationName = state.mode === "sample" ? "Sample station" : stationSource.name;
  $("pressure-options").hidden = state.metric !== "pressure";
  garageInput.disabled = state.metric !== "temperature";
  $("history-resolution").textContent = recent ? "Five-minute observations" : `${resolution} summaries`;
  const measurementFields = state.metric === "temperature" && !recent ? [
    ["temperature_max_c", seasonal ? "avg high" : "high"],
    ["temperature_min_c", seasonal ? "avg low" : "low"],
  ] : [[field, seasonal && state.metric === "rain" ? "total precipitation" : label.toLowerCase()]];
  const hasReferenceValue = (row) => measurementFields.some(([key]) => numeric(row[key]));
  const {selectedReferences, comparisons, controlNote, showReferences, hasReferenceOptions} =
    chartReferences(cadence, end, seasonal, hasReferenceValue);
  if (seasonal && comparisons.length) {
    const periods = new Map([...rows, ...comparisons.flatMap((item) => item.rows)].map((row) => [row.start, row]));
    const templates = [...periods.values()].sort((a, b) => a.start - b.start);
    const align = (data) => {
      const byStart = new Map(data.map((row) => [row.start, row]));
      return templates.map((row) => byStart.get(row.start) ??
        {label: row.label, start: row.start, expectedDays: row.expectedDays, coverage: {}});
    };
    rows = align(rows);
    for (const item of comparisons) item.rows = align(item.rows);
  }
  // Each validated series is ordered; only its endpoints are needed for coverage.
  const endpoints = [rows, ...comparisons.map((item) => item.rows)]
    .flatMap((data) => data.length ? [data[0], data.at(-1)] : [])
    .sort((a, b) => seasonal ? a.start - b.start : a.at - b.at);
  const range = !endpoints.length ? "No history available" : seasonal
    ? `${endpoints[0].label} – ${endpoints.at(-1).label}`
    : `Available ${dateFormat.format(endpoints[0].at)} – ${dateFormat.format(endpoints.at(-1).at)}`;
  const stationStatus = dated?.loading ? "Loading station history…"
    : localFeed?.failed ? (localLoaded ? "Some station history is unavailable" : "Station history unavailable")
    : recent && history && currentFeed.data && history.throughTime !== currentFeed.data.observedAt
      ? "Station history and current observations updated at different times" : "";
  $("history-range").textContent = [range, stationStatus].filter(Boolean).join(" · ");
  const referenceHasData = comparisons.some((item) => item.rows.some(hasReferenceValue));
  const stationFields = state.metric === "wind" ? [...measurementFields, ["wind_gust_m_s", "peak gust"]] : measurementFields;
  const plottedFields = state.showStation ? stationFields.filter(([key]) => rows.some((row) => numeric(row[key]))) : [];
  const garageFields = garageActive() ? measurementFields.map(([key, suffix]) => [`garage_${key}`, suffix])
    .filter(([key]) => rows.some((row) => numeric(row[key]))) : [];
  const stationHasData = plottedFields.length > 0;
  const localHasData = stationHasData || garageFields.length > 0;
  function describeCoverage(view) {
    const [first, last] = seasonal && state.viewport
      ? [state.viewport.start, state.viewport.end].map((percent) => Math.round(percent * (rows.length - 1) / 100))
      : [0, rows.length - 1];
    const inWindow = seasonal ? (_, index) => index >= first && index <= last
      : (row) => !view || (row.at >= view.from && row.at <= view.to);
    const visibleLocal = (fields) => rows.some((row, index) => inWindow(row, index) && fields.some(([key]) => numeric(row[key])));
    const visibleReferences = new Set(comparisons.filter(({rows}) =>
      rows.some((row, index) => inWindow(row, index) && hasReferenceValue(row))).map(({source}) => source));
    for (const {source, loaded, failed} of selectedReferences) {
      sourceStatus(source, availability({loaded, failed, visible: visibleReferences.has(source)}));
    }
    const garageInWindow = visibleLocal(garageFields);
    const visible = [visibleLocal(plottedFields) && stationName, garageInWindow && garageSource.name,
      visibleReferences.size > 0 && "Reference history"].filter(Boolean);
    const subtitle = `${visible.join(" + ") || "No readings in this window"} · Mountain Time`;
    const garageMessage = garageActive() && !localFeed?.loading
      ? availability({loaded: localLoaded, failed: localFeed?.failed, visible: garageInWindow})
      : "";
    sourceStatus(garageSource, garageMessage);
    if ($("history-subtitle").textContent !== subtitle) $("history-subtitle").textContent = subtitle;
    if ($("control-note").textContent !== controlNote) $("control-note").textContent = controlNote;
    return visible.length > 0;
  }
  const description = $("chart-description");
  const showTimeline = detail && localHistoryActive();
  $("timeline-controls").hidden = seasonal || (!showTimeline && !localHasData && !referenceHasData);
  if (!showTimeline && !localHasData && !referenceHasData) {
    describeCoverage();
    const loading = historyFeed?.loading || selectedReferences.some((reference) => reference.loading);
    const selectionPrompt = hasReferenceOptions
      ? "Choose observations or\nreference history to display." : `Show ${stationName} to display history.`;
    const emptyMessage = !localHistoryActive() && !showReferences ? selectionPrompt
      : loading ? "Loading history…"
      : `No ${label.toLowerCase()} observations in this period.`;
    timelineDomain = null;
    chart.setOption({
      title: {
        text: emptyMessage,
        left: "center",
        top: "center",
        textStyle: { color: "#a1b0ab", fontSize: 14, fontWeight: "normal" },
      },
    }, chartUpdate);
    $("chart").setAttribute("aria-label", emptyMessage.replace("\n", " "));
    description.hidden = true;
    return;
  }
  const unit = units()[state.metric];
  const seriesMeta = new Map();
  const makeSeries = (name, key, {color, pattern}, dataRows = rows) => {
    seriesMeta.set(name, {rows: dataRows, key});
    const line = state.metric !== "rain";
    const low = key.endsWith("temperature_min_c");
    const gust = key === "wind_gust_m_s";
    const secondary = low || gust;
    const marker = low ? "emptyCircle" : "circle";
    const opacity = secondary ? .72 : 1;
    let hasIsolatedPoints = false;
    const data = dataRows.map((row, index) => {
      const value = [seasonal ? index : row.at, convert(row[key])];
      if (!line && seasonal && numeric(value[1]) && row.coverage[key] < row.expectedDays)
        return {value, itemStyle: partialBarStyle};
      if (line && !seasonal && numeric(value[1]) &&
          !numeric(dataRows[index - 1]?.[key]) && !numeric(dataRows[index + 1]?.[key])) {
        hasIsolatedPoints = true;
        return {value, symbol: marker};
      }
      return value;
    });
    return {
      name,
      type: line ? "line" : "bar",
      showSymbol: seasonal || hasIsolatedPoints,
      symbol: seasonal ? marker : "none",
      symbolSize: 4,
      connectNulls: false,
      data,
      itemStyle: {color, opacity},
      lineStyle: {color, opacity, width: secondary ? 1.5 : 2.25, type: gust ? [4, 3] : pattern},
      emphasis: { focus: "series" },
    };
  };
  // Color and dash pattern identify the source. Stroke weight and markers distinguish highs and lows.
  const series = plottedFields.map(([key, suffix]) => makeSeries(`${stationName} · ${suffix}`, key, stationSource));
  for (const [key, suffix] of garageFields) series.push(makeSeries(`${garageSource.name} · ${suffix}`, key, garageSource));
  for (const {source, rows} of comparisons) {
    for (const [key, suffix] of measurementFields) {
      if (!rows.some((row) => numeric(row[key]))) continue;
      series.push(makeSeries(`${source.name} · ${suffix}`, key, source, rows));
    }
  }
  if (comparisons.length && stationHasData && !seasonal && numeric(history?.recordStartedAt)) {
    series[0].markLine = {
      symbol: "none", lineStyle: {color: stationSource.color, type: "dashed"},
      data: [{xAxis: history.recordStartedAt, name: state.mode === "sample" ? "Sample station begins" : history.deployment?.phase === "production" && currentFeed.data?.outdoor.verified ? "Verified WS90 begins" : "Local pilot begins"}],
      label: {formatter: "{b}", color: stationSource.color, position: "insideEndTop"},
    };
  }
  // The sample chart has only the recent and summary snapshots.
  const oldestHourly = cadence === "recent" && history && !numeric(detailStart()) ? Math.max(
    Math.floor((history.recordStartedAt - 1) / HOUR) * HOUR,
    Math.floor(history.throughTime / HOUR) * HOUR - 30 * DAY,
  ) : Infinity;
  const oldestDetail = state.period === "day" ? detailStart() : Infinity;
  const first = Math.min(endpoints[0]?.at ?? Infinity, oldestHourly, oldestDetail, state.viewport?.from ?? Infinity);
  timelineDomain = seasonal ? {seasonal: true} : {...timeDomain(first, end, days), cadence};
  const view = seasonal ? null : currentWindow();
  const zoom = seasonal ? state.viewport ?? {start: 0, end: 100} : {...zoomValues(view), minValueSpan: 1};
  renderWindow = seasonal ? describeCoverage : (view) => {
    const readings = describeCoverage(view);
    const format = daily ? dateFormat : timeFormat;
    const dates = format.formatRange(new Date(view.from), new Date(view.to));
    const summary = `Showing ${dates}${readings ? "" : " · No readings in this window"}`;
    if ($("timeline-window").textContent !== summary) $("timeline-window").textContent = summary;
    $("timeline-earlier").disabled = view.from <= timelineDomain.start;
    $("timeline-later").disabled = view.to >= timelineDomain.end;
  };
  if (seasonal) describeCoverage();
  else renderWindow(view);
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const seasonLabel = (row) => {
    if (comparisons.length) return row.label;
    const days = plottedFields.map(([key]) => row.coverage[key] ?? 0);
    const status = days.every((count) => count === 0) ? "\n(no data)"
      : days.some((count) => count < row.expectedDays) ? "\n(partial)" : "";
    return row.label + status;
  };
  chart.setOption(
    {
      backgroundColor: "transparent",
      animation: !reducedMotion,
      textStyle: {
        fontFamily: "system-ui, sans-serif",
        color: "#a1b0ab",
        fontSize: 11,
      },
      aria: { enabled: true },
      grid: { left: 10, right: 16, top: 34, bottom: seasonal ? 70 : 52, containLabel: true },
      legend: {
        left: 50, // Leave room for the y-axis unit.
        type: "scroll",
        itemWidth: 31,
        pageTextStyle: {color: "#a1b0ab"},
        show: series.length > 1,
        top: 0,
        right: 0,
        textStyle: { color: "#a1b0ab", fontSize: 10 },
      },
      tooltip: {
        trigger: "axis",
        confine: true,
        extraCssText: "max-width:100%;white-space:normal",
        backgroundColor: "#22302e",
        borderColor: "#43534a",
        textStyle: { color: "#e8ebe4" },
        formatter: (entries) => {
          const date = new Date(entries[0].value[0]);
          const title = seasonal ? rows[entries[0].value[0]].label
            : daily ? `${weekdayFormat.format(date)}, ${dateFormat.format(date)}`
            : recent ? `Five minutes ending ${weekdayFormat.format(date)}, ${timeFormat.format(date)}`
            : `${weekdayFormat.format(date)}, ${timeFormat.formatRange(date, new Date(date.getTime() + HOUR))}`;
          const ordered = [...entries].sort((a, b) => {
            const aValue = a.value[1], bValue = b.value[1];
            return numeric(aValue) && numeric(bValue) ? bValue - aValue
              : Number(numeric(bValue)) - Number(numeric(aValue));
          });
          return `${title}<br>` + ordered.map((entry) => {
            const meta = seriesMeta.get(entry.seriesName);
            const row = meta.rows[entry.dataIndex];
            const value = state.metric === "rain" && row?.precipitation_trace ? "Trace" : numeric(entry.value[1])
              ? entry.value[1].toFixed(["rain", "pressure"].includes(state.metric) && state.units === "us" ? 2 : 1) + " " + unit : "Missing";
            const name = window.echarts.format.encodeHTML(entry.seriesName);
            const reading = `${entry.marker}${name}: ${value}`;
            if (seasonal) {
              const days = row.coverage[meta.key] ?? 0;
              const percent = Math.round(100 * days / row.expectedDays);
              const partial = days < row.expectedDays ? " is-partial" : "";
              return `${reading} <span class="tooltip-coverage${partial}">${percent}% data coverage</span>`;
            }
            return reading + (row?.field_sources?.[meta.key] === "rcc-acis" ? " · RCC-ACIS supplemental report" : "");
          }).join("<br>");
        },
        axisPointer: { type: state.metric === "rain" ? "shadow" : "line" },
      },
      xAxis: {
        type: seasonal ? "category" : "time",
        min: seasonal ? undefined : timelineDomain.start,
        max: seasonal ? undefined : end,
        ...(seasonal ? { data: rows.map(seasonLabel) } : {}),
        axisLine: { lineStyle: { color: "#35433e" } },
        axisTick: { show: false },
        splitLine: { show: false },
        axisLabel: {
          hideOverlap: true,
          color: "#a1b0ab",
          formatter: (value) => seasonal ? value.replace(" ", "\n") : daily
            ? dateFormat.format(value).replace(", ", "\n") : (recent ? recentTickFormat : hourFormat).format(value),
        },
      },
      yAxis: {
        type: "value",
        scale: ["temperature", "pressure"].includes(state.metric),
        min: ["rain", "wind", "humidity", "solar"].includes(state.metric)
          ? 0
          : undefined,
        max: state.metric === "humidity" ? 100 : undefined,
        name: unit,
        nameTextStyle: { color: "#a1b0ab" },
        splitLine: { lineStyle: { color: "#283632", type: "dashed" } },
        axisLabel: { color: "#a1b0ab" },
      },
      dataZoom: [
        {
          type: "inside",
          zoomOnMouseWheel: "ctrl",
          moveOnMouseMove: false,
          moveOnMouseWheel: false,
          preventDefaultMouseMove: false,
          ...zoom,
        },
        {
          type: "slider",
          ...zoom,
          // Commit the slider range on release so a pan cannot keep changing
          // the plot while the next selection is in progress.
          realtime: false,
          throttle: 0,
          brushSelect: seasonal,
          showDetail: seasonal,
          // ECharts bases the preview on series extents, which can end before the live axis.
          showDataShadow: seasonal ? "auto" : false,
          bottom: 4,
          height: 24,
          borderColor: "#35433e",
          backgroundColor: "#172422",
          fillerColor: "#a1c6ac32",
          handleStyle: { color: "#759b85" },
          textStyle: { color: "#a1b0ab" },
          dataBackground: {
            lineStyle: { color: "#759b85" },
            areaStyle: { color: "#30463c" },
          },
        },
      ],
      series,
    },
    chartUpdate,
  );
  const notes = [];
  if (seasonal && state.metric === "temperature") notes.push("Highs and lows are averages of the reported daily highs and lows.");
  if (seasonal && state.metric === "rain") notes.push("Striped bars show precipitation totals for periods with incomplete data coverage.");
  if (seasonal) notes.push("Data coverage counts days with a reported value, including zero, out of the full period.");
  if (state.metric === "rain" && referenceHasData)
    notes.push("Reference precipitation can include melted snow.");
  if (state.metric === "pressure") notes.push(state.mode === "sample" ? "Synthetic pressure readings."
    : "The GW3000 measures station pressure. WeeWX calculates sea-level pressure and the altimeter setting.");
  if (state.metric === "solar") notes.push("Solar averages include nighttime readings.");
  description.textContent = notes.join(" ");
  description.hidden = !notes.length;
  const sources = [stationHasData && stationName, garageFields.length && garageSource.name,
    referenceHasData && "selected references"].filter(Boolean).join(", ");
  const measurement = state.metric === "temperature" && !recent
    ? seasonal ? "average daily temperature highs and lows" : "temperature highs and lows"
    : label.toLowerCase();
  $("chart").setAttribute("aria-label", sources ? `${resolution} ${measurement} chart for ${sources}`
    : `${resolution} ${measurement} chart. No readings in this window.`);
}
function loadMode() {
  const source = stationFeed();
  currentFeed = {};
  state.history = {};
  state.detail.clear();
  $("json-link").hidden = !source;
  selected("mode", state.mode);
  if (!source) {
    notice("Live observations are unavailable on this preview address. Sample mode is available.", true);
  } else {
    $("json-link").href = new URL("current.json", source);
    notice(state.mode === "sample"
      ? "Station readings and history are illustrative samples. Selected controls use real, attributed reference data."
      : "Connecting to the station feed…");
    loadCurrent();
  }
  renderCurrent();
  renderChart();
}
async function loadCurrent() {
  const entry = currentFeed;
  const source = stationFeed();
  if (!source || entry.loading) return;
  const previous = entry.data;
  const previousPhase = archivePhase();
  await refreshFeed(entry, new URL("current.json", source), validCurrent);
  if (entry !== currentFeed) return;
  if (previous && !matchesCurrentDataset(previous)) state.history = {};
  if (previousPhase !== archivePhase()) state.detail.clear();
  for (const [cadence, cached] of Object.entries(state.history))
    if (cached.data && !matchesCurrentDataset(cached.data)) delete state.history[cadence];
  if (entry.failed) {
    notice(state.mode === "sample" ? "Sample current observations could not be loaded."
      : entry.data ? "The latest refresh failed. Showing the last observation with its original timestamp."
        : "The live observation feed is unavailable. Please try again later.", true);
  } else if (state.mode === "live") {
    notice(entry.data.outdoor.verified
      ? "Station observations · timestamps and sensor provenance are included in the public JSON feed."
      : "Outdoor sensor mapping is pending verification.");
  }
  renderCurrent();
  renderChart();
}
async function loadHistory(cadence) {
  const source = stationFeed();
  if (!source || !localHistoryActive()) return;
  if (cadence === "detail") {
    for (const date of utcDates(state.viewport)) loadDetail(source, date);
    return;
  }
  const entry = state.history[cadence] ??= {};
  const maxAge = state.mode === "sample" ? Infinity : archiveStep;
  const changed = await refreshFeed(entry, new URL(`history/${cadence}.json`, source), (data) => validHistory(data, cadence), {maxAge});
  if (changed && entry === state.history[cadence] && cadence === chartCadence() && localHistoryActive()) renderChart();
}
async function loadDetail(source, date) {
  if (!state.detail.has(date)) state.detail.set(date, {});
  const entry = state.detail.get(date);
  const changed = await refreshFeed(entry, new URL(`history/detail/${date}.json`, source),
    (data) => validDetail(data, date), {maxAge: archiveStep});
  if (changed && entry === state.detail.get(date) && localHistoryActive() &&
      chartCadence() === "detail" && utcDates(state.viewport).includes(date)) renderChart();
}
for (const group of ["metric", "pressure", "period", "units", "mode"]) {
  for (const button of document.querySelectorAll(`[data-${group}]`))
    button.addEventListener("click", () => {
      state[group] = button.dataset[group];
      if (group === "period" || group === "mode") resetViewport();
      if (group === "period" && state.period === "monsoon") {
        state.metric = "rain";
        selected("metric", state.metric);
      }
      if (group === "period") resetPresetSources();
      if (group === "mode") loadMode();
      else {
        selected(group, state[group]);
        if (group === "units") renderCurrent();
        renderChart();
      }
      syncChartLink();
    });
}
async function loadReference(source, cadence, options = {maxAge: Infinity}) {
  const entry = source.feeds[cadence] ??= {};
  const {key} = source;
  const path = cadence === "hourly" ? `hourly/${key}.json` : `${key}.json`;
  const changed = await refreshFeed(entry, new URL(path, settings.reference_feed), (data) => validReference(data, key, cadence), options);
  if (changed && source.selected && cadence === chartCadence() && supportsMetric(source, cadence)) renderChart();
}
for (const [input, key] of [[stationInput, "showStation"], [garageInput, "showGarage"]]) {
  input.addEventListener("change", () => {
    state[key] = input.checked;
    if (seasonalPeriods.includes(state.period)) state.viewport = null;
    renderChart();
    syncChartLink();
  });
}
function openReference(source) {
  const preset = referencePreset(source);
  if (preset && !supportsMetric(source, chartCadence())) {
    state.period = preset;
    resetViewport();
  }
  const cadence = chartCadence();
  if (supportsMetric(source, cadence))
    loadReference(source, cadence, {maxAge: referenceRefresh[cadence], retryFailed: true});
  renderChart();
  syncChartLink();
}
for (const source of references) {
  const {input, open} = source;
  input.addEventListener("change", () => {
    if (seasonalPeriods.includes(state.period)) state.viewport = null;
    source.selected = input.checked;
    if (source.selected) return openReference(source);
    renderChart();
    syncChartLink();
  });
  open.addEventListener("click", () => {
    input.focus({preventScroll: true});
    openReference(source);
  });
}
async function activateChart() {
  if (chartRequested) return;
  chartRequested = true;
  renderChart();
  try {
    if (!window.echarts) {
      await new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = new URL("./vendor/echarts/echarts.common.min.js", import.meta.url);
        script.onload = resolve;
        script.onerror = () => {
          script.remove();
          reject(new Error("Could not load ECharts"));
        };
        document.head.append(script);
      });
    }
    const plot = $("chart");
    chart = window.echarts.init(plot, null, {renderer: "svg"});
    // Replacing the toolbox leaves its brush listening, so one drag can zoom several times.
    chart.setOption({toolbox: {itemSize: 0, itemGap: 0, showTitle: false, feature: {dataZoom: {yAxisIndex: "none"}}}});
    // Keep drag-to-select for a mouse and let touch use the native axis tooltip.
    let selectingRange = false;
    plot.addEventListener("pointerdown", ({pointerType}) => {
      const selectRange = pointerType === "mouse";
      if (selectRange === selectingRange) return;
      selectingRange = selectRange;
      chart.dispatchAction({type: "takeGlobalCursor", key: "dataZoomSelect", dataZoomSelectActive: selectRange});
    }, {capture: true});
    chart.on("datazoom", rememberViewport);
    new ResizeObserver(() => chart.resize()).observe($("chart"));
    chartObserver.disconnect();
    renderChart();
  } catch {
    chartRequested = false;
    $("history-range").textContent = "Chart unavailable. Select History to retry.";
  }
}
const chartObserver = new IntersectionObserver(([entry]) => {
  if (entry.isIntersecting) activateChart();
}, {rootMargin: "160px"});
chartObserver.observe($("chart"));
$("history").addEventListener("focusin", activateChart);
document.querySelector('a[href="#history"]').addEventListener("click", activateChart);
setInterval(renderStatus, 60000);
setInterval(() => {
  if (state.mode === "live") loadCurrent();
  if (!chartRequested) return;
  const cadence = chartCadence();
  if (state.mode === "live") loadHistory(cadence);
  const maxAge = referenceRefresh[cadence];
  if (!maxAge) return;
  for (const source of references)
    if (source.selected && supportsMetric(source, cadence))
      loadReference(source, cadence, {maxAge});
}, 300000);
restoreChartLink();
loadMode();
if (location.hash === "#history") activateChart();
