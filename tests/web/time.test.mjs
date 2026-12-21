import test from "node:test";
import assert from "node:assert/strict";
import { parseLap, fmtLap, fmtDuration, fmtLocal, raceHours } from "../../docs/lib/time.js";

test("lap times are read the way people type them", () => {
  assert.equal(parseLap("1:45.3"), 105.3);
  assert.equal(parseLap("105.3"), 105.3);
  assert.equal(parseLap(" 2:05 "), 125);
  for (const bad of ["1:75", "abc", "", "-5", "1:2:3"]) assert.equal(parseLap(bad), null, bad);
});
test("lap times are shown without 60 in the seconds", () => {
  assert.equal(fmtLap(59.96), "1:00.0");
  assert.equal(fmtLap(105.3), "1:45.3");
  assert.equal(fmtLap(null), "");
});
test("durations", () => {
  assert.equal(fmtDuration(7500), "2h 05m");
  assert.equal(fmtDuration(3599), "1h 00m");
});
test("race hours include part hours", () => {
  const h = raceHours(Date.UTC(2027, 0, 23, 18, 30), 1440);
  assert.equal(h.length, 25);
  assert.equal(h[0], Date.UTC(2027, 0, 23, 18) / 3600000);
  assert.equal(raceHours(Date.UTC(2027, 0, 23, 18), 120).length, 2);
});
test("local times follow a clock change", () => {
  const t = Date.UTC(2027, 2, 14, 6, 30);
  assert.equal(fmtLocal(t, "America/New_York"), "Sun 01:30");
  assert.equal(fmtLocal(t + 3600000, "America/New_York"), "Sun 03:30");
  assert.equal(fmtLocal(Date.UTC(2027, 0, 24, 0, 0), "UTC"), "Sun 00:00");
});
