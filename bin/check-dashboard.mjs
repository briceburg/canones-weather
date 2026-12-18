import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {browser, waitFor, withBrowser} from "../tests/browser.mjs";

const config = JSON.parse(await readFile(new URL("../site/shared/assets/site-config.json", import.meta.url)));
assert(browser, "Chrome or Chromium is required");
await withBrowser(async (call, evaluate) => {
  await call("Page.navigate", {url: config.environments.prod.station});
  const wait = expression => waitFor(() => evaluate(expression), Boolean, 400);
  await wait('document.querySelector("#status.fresh") && /[0-9]/.test(document.querySelector("#temperature").textContent)');
  await evaluate('document.querySelector("#chart").scrollIntoView()');
  const chart = (axis, unit) => wait(`(() => {
    const option = window.echarts?.getInstanceByDom(document.querySelector("#chart"))?.getOption();
    return option?.yAxis?.[0]?.name === "${unit}" && option.xAxis[0].type === "${axis}"
      && option.series.some(s => s.data.some(point => Number.isFinite((point?.value ?? point)?.[1])));
  })()`);
  await chart("time", "°F");
  console.log("Live temperature history rendered in °F");
  await evaluate('document.querySelector("[data-units=metric]").click()');
  await evaluate('document.querySelector("[data-period=seasons]").click()');
  await chart("category", "°C");
  console.log("Seasonal temperatures rendered in °C");
});
