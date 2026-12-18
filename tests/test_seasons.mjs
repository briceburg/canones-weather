import assert from "node:assert/strict";
import test from "node:test";
import { seasonalRows as summarize } from "../site/canones/assets/seasons.js";

const seasonalRows = (daily, monsoon = false) => summarize(daily, monsoon, "America/Denver");

const day = (at, temperature_c, rain_mm) => ({ at, temperature_c, rain_mm });

test("seasonal measurements count zeroes and skip missing days per field", () => {
  const days = [15, 16, 17].map(date => ({at: `2025-06-${date}T06:00:00Z`}));
  // Field, daily observations, expected summary.
  const cases = [
    ["temperature_c", [0, 10, null], 5],
    ["temperature_min_c", [-4, 2, 5], 1],
    ["temperature_max_c", [10, null, 14], 12],
    ["garage_temperature_min_c", [null, 8, 10], 9],
    ["garage_temperature_max_c", [14, 18, 16], 16],
    ["station_pressure_hpa", [780, null, 784], 782],
    ["sea_level_pressure_hpa", [1010, 1014, null], 1012],
    ["altimeter_hpa", [null, 1012, 1018], 1015],
    ["humidity_pct", [30, 60, 45], 45],
    ["solar_w_m2", [0, null, 200], 100],
    ["wind_speed_m_s", [2, 4, 0], 2],
    ["wind_gust_m_s", [10, 5, null], 10],
    ["rain_mm", [0, 2, 3], 5],
  ];
  for (const [field, values] of cases)
    values.forEach((value, i) => { days[i][field] = value; });
  const [season] = seasonalRows(days);
  for (const [field, values, expected] of cases) {
    assert.equal(season[field], expected, field);
    assert.equal(season.coverage[field], values.filter(value => value !== null).length, field);
  }
});

test("winter crosses years, includes leap day, and preserves missing seasons", () => {
  const [winter] = seasonalRows([
    day("2023-12-31T07:00:00Z", 10, 0),
    day("2024-01-01T07:00:00Z", 20, null),
    day("2024-02-29T07:00:00Z", null, 2),
  ]);
  assert.equal(winter.label, "Winter 2023–24");
  assert.equal(winter.expectedDays, 91);
  assert.equal(winter.coverage.rain_mm, 2);
  const gaps = seasonalRows([
    day("2024-03-01T07:00:00Z", 0, null),
    day("2024-09-01T06:00:00Z", 0, null),
  ]);
  assert.equal(gaps.length, 3);
  assert.equal(gaps[1].temperature_c, null);
  assert.equal(gaps[1].rain_mm, null);
});

test("monsoon includes June 15 and September 30 in station time only", () => {
  const monsoon = seasonalRows([
    day("2025-06-15T05:00:00Z", 1, 100), // June 14 in Denver.
    day("2025-06-15T06:00:00Z", 1, 2),
    day("2025-09-30T06:00:00Z", 1, 3),
    day("2025-10-01T06:00:00Z", 1, 100),
  ], true)[0];
  assert.equal(monsoon.rain_mm, 5);
  assert.equal(monsoon.expectedDays, 108);
  assert.equal(monsoon.coverage.rain_mm, 2);
});
