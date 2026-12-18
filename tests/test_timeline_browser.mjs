import assert from "node:assert/strict";
import {spawn, spawnSync} from "node:child_process";
import {once} from "node:events";
import {mkdtemp, readFile, rm} from "node:fs/promises";
import {createServer} from "node:http";
import {tmpdir} from "node:os";
import {extname, join} from "node:path";
import test from "node:test";
import {setTimeout as delay} from "node:timers/promises";
import { DAY, HOUR } from "../site/canones/assets/timeline.js";

const browser = ["chromium", "chromium-browser", "google-chrome"]
  .find((command) => spawnSync(command, ["--version"], {stdio: "ignore"}).status === 0);

async function waitFor(read, ready) {
  for (let attempt = 0; attempt < 100; attempt++) {
    const value = await read();
    if (ready(value)) return value;
    await delay(50);
  }
  assert.fail("Timed out waiting for the chart or browser");
}

function devtools(socket) {
  const pending = new Map();
  let id = 0;
  socket.addEventListener("message", ({data}) => {
    const {id, result, error} = JSON.parse(data);
    const request = pending.get(id);
    if (!request) return;
    pending.delete(id);
    if (error) request.reject(new Error(error.message));
    else request.resolve(result);
  });
  return (method, params) => new Promise((resolve, reject) => {
    pending.set(++id, {resolve, reject});
    socket.send(JSON.stringify({id, method, params}));
  });
}

const root = new URL("../dist/canones/", import.meta.url);
const read = (name) => readFile(new URL(name, root));
const MINUTE = HOUR / 60;
const dates = [Date.UTC(2025, 10, 10, 7), Date.UTC(2025, 10, 15, 7)];

async function buildFeeds() {
  const cadences = ["recent", "hourly", "daily"];
  const sample = Object.fromEntries(await Promise.all(cadences.map(async (cadence) => [
    cadence, JSON.parse(await read(`data/sample/history/${cadence}.json`)),
  ])));
  const anchor = Date.parse(sample.recent.through);
  const current = JSON.parse(await read("data/sample/current.json"));
  const config = JSON.parse(await read("assets/site-config.json"));
  const deployment = {phase: "pilot", dataset_id: "browser-test", notice: "Pilot test observations"};
  const dailyRows = sample.daily.rows;
  const reference = {
    schema_version: 1, kind: "reference",
    source: {id: "bodega", name: "Bodega Marine test data", type: "observed", elevation_m: 19.2},
    start_date: "2020-01-01", end_date: new Date(anchor + 7 * DAY).toISOString(),
    daily: [dailyRows.length, 0].flatMap((days) => dailyRows.map((row) => ({
      ...row, at: new Date(Date.parse(row.at) - days * DAY).toISOString(),
    }))),
  };
  reference.daily.push({...reference.daily.at(-1), at: reference.end_date});
  const fixture = {
    "/assets/site-config.json": config,
    "/feed/current.json": {...current, kind: "live", deployment},
    "/references/bodega.json": reference,
    "/references/valles-caldera.json": {
      ...reference, source: {...reference.source, id: "valles-caldera"},
    },
    "/references/charleston.json": {
      ...reference, source: {...reference.source, id: "charleston"}, daily: dailyRows.slice(-30),
    },
  };
  for (const cadence of cadences)
    fixture[`/feed/history/${cadence}.json`] = {...sample[cadence], kind: "live", deployment};
  for (const row of sample.recent.rows) {
    const at = new Date(Date.parse(row.at) - DAY).toISOString();
    const date = at.slice(0, 10);
    const file = fixture[`/feed/history/detail/${date}.json`] ??= {
      schema_version: 1, kind: "live", station_id: current.station.id, date,
      deployment: {...deployment, dataset_id: "previous-collector"}, rows: [],
    };
    file.rows.push({...row, at});
  }
  for (const [key, offset] of [["bodega", -DAY], ["valles-caldera", 0]]) {
    const through = new Date(anchor + offset).toISOString();
    fixture[`/references/hourly/${key}.json`] = {
      schema_version: 1, kind: "reference", through,
      source: {...reference.source, id: key},
      hourly: sample.hourly.rows.filter(({at}) => Date.parse(at) + HOUR <= anchor).map((row) => ({
        ...row, at: new Date(Date.parse(row.at) + offset).toISOString(),
      })),
    };
  }
  return {anchor, deployment, fixture, config};
}

function createSite(fixture) {
  const mime = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json"};
  const requests = new Set();
  const historyRequests = () => [...requests].filter((path) => path.startsWith("/feed/history/"));
  const server = createServer(async (req, res) => {
    const path = new URL(req.url, "http://localhost").pathname;
    const file = path === "/" ? "/index.html" : path;
    requests.add(file);
    res.setHeader("Content-Type", mime[extname(file)] ?? "application/octet-stream");
    if (fixture[file] === null) {
      res.writeHead(503).end();
      return;
    }
    try {
      res.end(fixture[file] ? JSON.stringify(fixture[file]) : await read(file.slice(1)));
    } catch {
      res.writeHead(404).end();
    }
  });
  return {server, requests, historyRequests};
}

async function withBrowser(run) {
  const profile = await mkdtemp(join(tmpdir(), "canones-timeline-"));
  let chrome;
  let socket;
  try {
    chrome = spawn(browser, [
      "--headless", "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--no-first-run",
      "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--window-size=1280,1000", "about:blank",
    ], {stdio: "ignore"});
    const port = await waitFor(
      () => readFile(join(profile, "DevToolsActivePort"), "utf8").then((data) => data.split("\n")[0], () => null),
      Boolean,
    );
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const page = targets.find(({type}) => type === "page");
    socket = new WebSocket(page.webSocketDebuggerUrl);
    await Promise.race([
      once(socket, "open"),
      once(socket, "error").then(() => assert.fail("Could not connect to Chromium")),
    ]);
    await run(devtools(socket));
  } finally {
    socket?.close();
    if (chrome && chrome.exitCode === null && chrome.signalCode === null) {
      const exited = once(chrome, "exit");
      chrome.kill();
      await exited;
    }
    await rm(profile, {recursive: true, force: true, maxRetries: 3});
  }
}

async function openTimeline(call, origin, now) {
  async function evaluate(expression) {
    const {result, exceptionDetails} = await call("Runtime.evaluate", {expression, returnByValue: true});
    assert(!exceptionDetails, exceptionDetails?.exception?.description);
    return result.value;
  }
  await call("Page.enable");
  await call("Emulation.setDeviceMetricsOverride", {width: 1280, height: 560, deviceScaleFactor: 1, mobile: false});
  await call("Emulation.setEmulatedMedia", {features: [{name: "prefers-reduced-motion", value: "reduce"}]});
  await call("Page.addScriptToEvaluateOnNewDocument", {source: `
    window.previewNow = ${now};
    Date.now = () => window.previewNow;
    const schedule = window.setInterval;
    window.setInterval = (callback, period) => period === 300000
      ? (window.refreshFeed = callback) : schedule(callback, period);
    window.chartInstance = () => window.echarts?.getInstanceByDom(document.getElementById("chart"));
    window.chartTooltip = (label) => {
      const {xAxis, series, tooltip} = window.chartInstance().getOption();
      const dataIndex = label ? xAxis[0].data.indexOf(label) : series[0].data.length - 1;
      const entries = series.map(({name, data}) => ({
        value: data[dataIndex]?.value ?? data[dataIndex], dataIndex, seriesName: name, marker: "",
      }));
      return tooltip[0].formatter(entries);
    };
    Object.defineProperty(navigator, "clipboard", {value: {
      writeText: async (link) => { window.copiedChartLink = link; },
    }});
  `});
  await call("Page.navigate", {url: origin});
  const view = () => evaluate(`(() => {
    const chart = window.chartInstance?.();
    const grid = chart?.getModel()?.getComponent("grid", 0)?.coordinateSystem?.getRect();
    if (!grid) return null;
    const box = chart.getDom().getBoundingClientRect();
    const at = (x) => Math.round(chart.convertFromPixel({xAxisIndex: 0}, x));
    const left = Math.round(box.x + grid.x + .24 * grid.width);
    const right = Math.round(box.x + grid.x + .69 * grid.width);
    return {
      bounds: [at(grid.x), at(grid.x + grid.width)],
      domainEnd: chart.getOption().xAxis[0].max,
      resolution: document.getElementById("history-resolution").textContent,
      target: [at(left - box.x), at(right - box.x)],
      x: [left, right],
      y: Math.round(box.y + grid.y + grid.height / 2),
      msPerPixel: (at(grid.x + grid.width) - at(grid.x)) / grid.width,
      handles: [...document.querySelectorAll('#chart svg path[fill="#759b85"]')]
        .map((element) => element.getBoundingClientRect().toJSON()).sort((a,b) => a.x - b.x),
      series: chart.getOption().series.map(({name}) => name),
    };
  })()`);
  async function click(...selectors) {
    for (const selector of selectors) await evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
  }
  async function setDates([from, to]) {
    await click("#timeline-dates summary");
    await waitFor(() => evaluate('document.getElementById("timeline-from").value'), Boolean);
    await evaluate(`
      document.getElementById("timeline-from").valueAsNumber = ${from};
      document.getElementById("timeline-to").valueAsNumber = ${to};
      document.getElementById("timeline-dates-form").requestSubmit();
    `);
  }
  const drag = async (start, end, y) => {
    await call("Input.dispatchMouseEvent", {type: "mouseMoved", x: start, y});
    await call("Input.dispatchMouseEvent", {type: "mousePressed", x: start, y, button: "left", buttons: 1, clickCount: 1});
    for (const fraction of [.25, .5, .75, 1]) {
      await call("Input.dispatchMouseEvent", {type: "mouseMoved", x: start + fraction * (end - start), y, buttons: 1});
    }
    await call("Input.dispatchMouseEvent", {type: "mouseReleased", x: end, y, button: "left", clickCount: 1});
  };
  const address = () => evaluate("location.href");
  const centerChart = () => evaluate('document.getElementById("chart").scrollIntoView({block: "center", behavior: "instant"})');
  const refresh = (elapsed) => evaluate(`window.previewNow += ${elapsed}; window.refreshFeed();`);
  const waitForStart = (from) => waitFor(address, (url) => Date.parse(new URL(url).searchParams.get("from")) === from);
  const waitForSeries = (prefix, resolution) => waitFor(view, (v) =>
    v?.series.some((name) => name.startsWith(prefix)) && (!resolution || v.resolution === resolution));
  return {call, evaluate, view, click, setDates, drag, address, centerChart, refresh, waitForStart, waitForSeries};
}

async function checkLazyLoad({ evaluate, centerChart, view, address }, {requests, historyRequests}, now) {
  await waitFor(() => evaluate('document.getElementById("temperature")?.textContent'), (text) => text && text !== "—");
  assert.deepEqual(historyRequests(), []);
  assert(![...requests].some((path) => path.includes("/vendor/echarts/")));
  await centerChart();
  const initial = await waitFor(view, (v) => v?.series.length);
  const historyLength = await evaluate("window.history.length");
  assert.equal(new URL(await address()).search, "");
  assert.deepEqual(initial.bounds, [now - DAY, now]);
  assert.equal(initial.resolution, "Five-minute observations");
  assert.deepEqual(initial.series, ["Secco Spring · temperature"]);
  assert.deepEqual(historyRequests(), ["/feed/history/recent.json"]);
  return historyLength;
}

async function checkSourceSelection({ click, view, address, evaluate, setDates, waitForStart, waitForSeries }) {
  async function selectCharleston() {
    await click('[data-control="charleston"]');
    await waitForSeries("Downtown Charleston", "Daily summaries");
  }
  await click("#show-garage-history");
  await waitFor(view, (v) => v?.series.includes("Garage · temperature"));
  await click("#show-station-history");
  await waitFor(view, (v) => v?.series.join() === "Garage · temperature");
  assert.equal(new URL(await address()).searchParams.get("garage"), "1");
  await click('[data-period="seasons"]');
  await waitForSeries("Garage · avg high");
  assert(await evaluate('window.chartInstance().getOption().xAxis[0].data.includes("Spring 2026")'));
  await click('[data-period="day"]');
  await click("#show-station-history", "#show-garage-history");
  assert(await evaluate('document.getElementById("reference-charleston-status").hidden'));
  await selectCharleston();
  assert.equal(new URL(await address()).searchParams.get("period"), "month");
  await click("#show-station-history", '[data-period="day"]');
  await waitForSeries("Secco Spring", "Five-minute observations");
  assert(!await evaluate('document.getElementById("reference-charleston").checked'));
  assert(!new URL(await address()).searchParams.has("source"));
  await click('[data-control="bodega"]');
  await waitForSeries("Bodega", "Hourly summaries");
  await selectCharleston();
  await click('[data-period="week"]');
  assert.deepEqual(new URL(await address()).searchParams.getAll("source"), ["bodega"]);
  assert(!await evaluate('document.getElementById("reference-charleston").checked'));
  await selectCharleston();
  await setDates(dates);
  await waitForStart(dates[0]);
  assert.equal(await evaluate('document.getElementById("reference-charleston-status").textContent'), "No readings");
  assert(await evaluate('document.getElementById("reference-bodega-status").hidden'));
  await click('[data-control="charleston"]', '[data-control="bodega"]', '[data-period="day"]');
}

async function checkHistoryResolution({ evaluate, setDates, view, click }, {anchor, historyRequests}, now) {
  assert.match(await evaluate(`(() => {
    const {xAxis, series} = window.chartInstance().getOption();
    return xAxis[0].axisLabel.formatter(series[0].data.at(-1)[0]);
  })()`), /Sat/);
  assert.match(await evaluate("window.chartTooltip()"), /Five minutes ending Sat, Aug 15/);
  const olderDay = [anchor - 2 * DAY, anchor - DAY];
  await setDates(olderDay);
  const pannedDay = await waitFor(view, (v) => v?.resolution === "Five-minute observations" &&
    v.bounds[0] === olderDay[0] && v.series.includes("Secco Spring · temperature"));
  assert.deepEqual(pannedDay.bounds, olderDay);
  assert.equal(historyRequests().filter((path) => path.includes("/detail/")).length, 2);
  await click('[data-period="week"]');
  const week = await view();
  assert.deepEqual(week.bounds, [now - 7 * DAY, now]);
  assert.equal(week.resolution, "Hourly summaries");
  await click('[data-period="month"]');
  const daily = await waitFor(view, (v) => v?.resolution === "Daily summaries" && v.bounds[0] === now - 30 * DAY);
  assert.deepEqual(daily.bounds, [now - 30 * DAY, now]);
  assert.equal(daily.resolution, "Daily summaries");
}

async function checkPointerSelection({ click, waitForSeries, centerChart, view, drag, address }, now) {
  await click('[data-control="bodega"]');
  await waitForSeries("Bodega");
  await centerChart();

  for (let cycle = 0; cycle < 3; cycle++) {
    await click('[data-period="year"]');
    const preset = await view();
    const [left, right] = preset.handles;
    const midpoint = Math.round((left.x + right.x + right.width) / 2);
    await drag(midpoint, midpoint - 180 - 50 * cycle, Math.round(left.y + left.height / 2));
    const panned = await waitFor(view, (v) => v?.bounds[1] < now - DAY);
    assert(Math.abs(panned.bounds[1] - panned.bounds[0] - 365 * DAY) <= 1);
    await drag(...(cycle % 2 ? panned.x.toReversed() : panned.x), panned.y);
    const selected = await view();
    for (let i = 0; i < 2; i++) {
      assert(Math.abs(selected.bounds[i] - panned.target[i]) <= panned.msPerPixel,
        `Cycle ${cycle + 1}, expected ${panned.target}, got ${selected.bounds}`);
    }
    const synced = await waitFor(address, (url) => Math.abs(Date.parse(new URL(url).searchParams.get("from")) - selected.bounds[0]) <= 1);
    assert(Math.abs(Date.parse(new URL(synced).searchParams.get("to")) - selected.bounds[1]) <= 1);
    await click('[data-metric="rain"]');
    assert.deepEqual((await view()).bounds, selected.bounds);
    await click('[data-metric="temperature"]');
  }

  await click('[data-period="year"]');
  for (const [index, offset] of [[0, 32], [1, -32]]) {
    const before = await view();
    const handle = before.handles[index];
    const x = Math.round(handle.x + handle.width / 2);
    await drag(x, x + offset, Math.round(handle.y + handle.height / 2));
    const after = await view();
    assert(Math.abs(after.bounds[1 - index] - before.bounds[1 - index]) <= 1);
    assert(Math.sign(after.bounds[index] - before.bounds[index]) === Math.sign(offset));
  }
}

async function checkFixedDates({ setDates, view, waitForStart, address, refresh, click, evaluate }, now) {
  await setDates(dates);
  assert.deepEqual((await view()).bounds, dates);
  await waitForStart(dates[0]);
  const beforeRefresh = await address();
  await refresh(HOUR);
  const refreshed = await waitFor(view, (v) => v?.domainEnd === now + HOUR);
  assert.deepEqual(refreshed.bounds, dates);
  assert.equal(await address(), beforeRefresh);

  await click("#show-station-history", '[data-metric="solar"]');
  assert.equal(await view(), null);
  assert.equal(await evaluate('document.getElementById("reference-bodega-open").title'), "Open 7d for Bodega Marine");
  assert(!new URL(await address()).searchParams.has("source"));
  await click('[data-metric="temperature"]');
  assert.deepEqual((await view()).bounds, dates);
  await click("#show-station-history");
}

async function checkReferenceRefresh({ click, view, evaluate, refresh, waitForSeries }, fixture, now) {
  await click('[data-period="week"]');
  assert.deepEqual((await view()).bounds, [now + HOUR - 7 * DAY, now + HOUR]);
  await click('[data-control="valles-caldera"]');
  const hourly = await waitFor(view, (v) =>
    v?.series.some((name) => name.startsWith("Bodega")) && v.series.some((name) => name.startsWith("Valles Caldera")));
  assert.deepEqual(hourly.bounds, [now + HOUR - 7 * DAY, now + HOUR]);
  assert(!await evaluate('document.querySelector("[data-control=santa-fe]").disabled'));
  assert.match(await evaluate('document.getElementById("control-note").textContent'), /Bodega Marine .*delayed/);
  fixture["/references/hourly/valles-caldera.json"] = {};
  await refresh(15 * MINUTE);
  await waitFor(() => evaluate('document.getElementById("control-note").textContent'),
    (text) => /Valles Caldera .*refresh failed/.test(text));
  assert((await view()).series.some((name) => name.startsWith("Valles Caldera")));
  await click('[data-period="month"]');
  await waitForSeries("Valles Caldera");
}

async function checkSeasonalCoverage({ click, view, evaluate }) {
  await click('[data-metric="rain"]');
  assert((await view()).series.every((name) => name.endsWith(" · precipitation")));
  await click('[data-period="seasons"]');
  const seasonTooltip = label => evaluate(`window.chartTooltip(${JSON.stringify(label)})`);
  const partial = await seasonTooltip("Summer 2026");
  assert.match(partial, /Secco Spring · total precipitation:/);
  assert.match(partial, /Bodega Marine · total precipitation:/);
  assert.match(partial, /class="tooltip-coverage is-partial">82% data coverage/);
  assert.match(await seasonTooltip("Spring 2026"), /class="tooltip-coverage">100% data coverage/);
  await click('[data-metric="pressure"]', '[data-pressure="station"]');
  const inches = (await seasonTooltip("Spring 2026")).match(/station pressure: ([0-9.]+) inHg/);
  assert(inches, "Expected station pressure in inHg");
  await click('[data-units="metric"]');
  const hpa = (await seasonTooltip("Spring 2026")).match(/station pressure: ([0-9.]+) hPa/);
  assert(hpa, "Expected station pressure in hPa");
  assert(hpa[1] > 750 && hpa[1] < 810, `Expected unadjusted station pressure, got ${hpa[1]} hPa`);
  // Allow for rounding to 0.01 inHg and 0.1 hPa.
  assert(Math.abs(hpa[1] - inches[1] * 33.864) < 0.25, `${inches[1]} inHg disagrees with ${hpa[1]} hPa`);
  await click('[data-units="us"]', '[data-metric="temperature"]');
  const temperatures = await seasonTooltip("Summer 2026");
  assert.match(temperatures, /Secco Spring · avg high:/);
  assert.match(temperatures, /Bodega Marine · avg low:/);
  const readings = [...temperatures.matchAll(/: (-?\d+(?:\.\d+)?) °F/g)].map((match) => Number(match[1]));
  assert(readings.length >= 4);
  assert.deepEqual(readings, readings.toSorted((a, b) => b - a));
}

async function checkArchiveChange({ click, refresh, view, waitForSeries }, {deployment, fixture}) {
  await click('[data-period="month"]');
  const nextDeployment = {...deployment, dataset_id: "browser-test-next-archive"};
  fixture["/feed/current.json"].deployment = nextDeployment;
  await refresh(5 * MINUTE);
  await waitFor(view, (v) => v?.series.some((name) => name.startsWith("Bodega Marine")) &&
    !v.series.some((name) => name.startsWith("Secco Spring")));
  fixture["/feed/history/daily.json"].deployment = nextDeployment;
  await refresh(5 * MINUTE);
  await waitForSeries("Secco Spring");
}

async function checkSampleMode({ click, view, evaluate, waitForSeries }, {anchor, fixture}) {
  await click('[data-period="day"]', '[data-mode="sample"]');
  const sampleView = await waitFor(view, (v) => v?.domainEnd === anchor);
  assert.deepEqual(sampleView.bounds, [anchor - DAY, anchor]);
  assert.equal(sampleView.resolution, "Five-minute observations");
  await click('[data-period="month"]', '[data-control="bodega"]', '[data-control="valles-caldera"]');
  await waitFor(view, (v) => v?.series.some((name) => name.startsWith("Sample station") && name.endsWith("high")) &&
    v.series.some((name) => name.startsWith("Bodega Marine")));
  assert.match(await evaluate('document.getElementById("control-note").textContent'),
    /Bodega Marine · through Aug 14, 2026/);
  fixture["/data/sample/current.json"] = null;
  await click('[data-mode="live"]', '[data-mode="sample"]');
  await waitFor(() => evaluate('document.getElementById("notice-text").textContent'),
    (text) => text === "Sample current observations could not be loaded.");
  const sampleWithoutCurrent = await waitForSeries("Sample station");
  assert.deepEqual(sampleWithoutCurrent.bounds, [anchor - 30 * DAY, anchor]);
}

async function checkSharedLinkOnMobile({ click, setDates, evaluate, address, call, view, centerChart }, historyLength) {
  await click('[data-metric="rain"]', '[data-units="metric"]', "#show-station-history");
  await setDates(dates);
  await click("#copy-chart-link");
  const link = await waitFor(() => evaluate("window.copiedChartLink"), Boolean);
  assert.equal(new URL(link).hash, "#history");
  assert.equal(link, await address());
  assert.equal(await evaluate("window.history.length"), historyLength);
  await call("Emulation.setDeviceMetricsOverride", {width: 320, height: 900, deviceScaleFactor: 1, mobile: true});
  await call("Emulation.setTouchEmulationEnabled", {enabled: true});
  await call("Page.navigate", {url: "about:blank"});
  await call("Page.navigate", {url: link});
  const shared = await waitFor(view, (v) => v?.series.some((name) => name === "Bodega Marine · precipitation"));
  assert.deepEqual(shared.bounds, dates);
  assert(!shared.series.some((name) => name.startsWith("Sample station")));
  assert(await evaluate('document.querySelector(\'[data-units="metric"][aria-pressed="true"]\') !== null'));
  await centerChart();
  const {x, y} = await view();
  await call("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [{x: x[1], y}]});
  await call("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
  const tooltip = await waitFor(() => evaluate(`(() => {
    const tip = document.querySelector('#chart > div[style*="white-space"]');
    if (!tip?.innerText.includes("Bodega Marine")) return null;
    const {left, right} = tip.getBoundingClientRect();
    return {left, right, width: document.documentElement.clientWidth};
  })()`), Boolean);
  assert(tooltip.left >= 0 && tooltip.right <= tooltip.width);
}

test("timeline loading, source selection, pointer ranges, refresh and mobile sharing", {
  skip: browser ? false : "Chromium or Chrome is required for the pointer regression",
  timeout: 25000,
}, async () => {
  const feeds = await buildFeeds();
  const site = createSite(feeds.fixture);
  const {server} = site;
  const {config, anchor, fixture} = feeds;
  const now = anchor + HOUR;
  try {
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const origin = `http://127.0.0.1:${server.address().port}`;
    config.environments.prod = {
      ...config.environments.prod, station: origin, data: "/feed/", reference_feed: origin + "/references/",
    };
    await withBrowser(async (call) => {
      // Keep one session so selections and feed changes carry across scenarios.
      const chart = await openTimeline(call, origin, now);
      const historyLength = await checkLazyLoad(chart, site, now);
      await checkSourceSelection(chart);
      await checkHistoryResolution(chart, {anchor, historyRequests: site.historyRequests}, now);
      await checkPointerSelection(chart, now);
      await checkFixedDates(chart, now);
      await checkReferenceRefresh(chart, fixture, now);
      await checkSeasonalCoverage(chart);
      await checkArchiveChange(chart, feeds);
      await checkSampleMode(chart, feeds);
      await checkSharedLinkOnMobile(chart, historyLength);
    });
  } finally {
    server.close();
  }
});
