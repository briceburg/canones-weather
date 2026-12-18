import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {browser, waitFor, withBrowser} from "../tests/browser.mjs";

const config = JSON.parse(await readFile(new URL("../site/shared/assets/site-config.json", import.meta.url)));
assert(browser, "Chrome or Chromium is required");
await withBrowser(async (call, evaluate) => {
  await call("Page.navigate", {url: config.environments.prod.station});
  const wait = expression => waitFor(() => evaluate(expression), Boolean, 400);
  await wait('document.querySelector("#status.fresh") && /[0-9]/.test(document.querySelector("#temperature").textContent)');
  await evaluate('document.querySelector("#chart").scrollIntoView({behavior: "instant"})');
  const selected = ["show-station-history"];
  const history = period => wait(`(() => {
    const option = window.echarts?.getInstanceByDom(document.querySelector("#chart"))?.getOption();
    if (!option?.dataZoom?.length || !document.querySelector('[data-period="${period}"][aria-pressed=true]')) return false;
    const note = document.querySelector("#control-note").innerText;
    const {startValue, endValue} = option.dataZoom[0];
    return ${JSON.stringify(selected)}.every(id => {
      const input = document.getElementById(id);
      const name = input.labels[0].innerText;
      if (!input.checked || (input.dataset.control && !note.includes(name + " · through "))) return false;
      return option.series.some(series => series.name.startsWith(name + " · ") && series.data.some(point => {
        const [at, value] = point.value ?? point;
        return startValue <= at && at <= endValue && Number.isFinite(value);
      }));
    });
  })()`);
  await history("day");
  console.log("Fresh observation and live history rendered");
  for (const [id, period] of [["reference-valles-caldera", "week"], ["reference-santa-fe", "month"]]) {
    console.log(`Selecting ${id} for the ${period} comparison`);
    const point = await evaluate(`(() => {
      const label = document.getElementById("${id}").labels[0];
      label.scrollIntoView({block: "center", behavior: "instant"});
      const {x, y, width, height} = label.getBoundingClientRect();
      return {x: x + width / 2, y: y + height / 2};
    })()`);
    for (const type of ["mousePressed", "mouseReleased"])
      await call("Input.dispatchMouseEvent", {type, ...point, button: "left", clickCount: 1});
    assert(await evaluate(`document.getElementById("${id}").checked`), `Click missed ${id}`);
    selected.push(id);
    try {
      await history(period);
    } finally {
      console.log(await evaluate('document.querySelector("#control-note").innerText'));
    }
  }
});
