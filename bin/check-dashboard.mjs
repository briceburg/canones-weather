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
  await wait(`window.echarts?.getInstanceByDom(document.querySelector("#chart"))?.getOption()?.series
    ?.some(series => series.data.some(point => Number.isFinite((point?.value ?? point)?.[1])))`);
  console.log("Fresh observation and live history rendered");
});
