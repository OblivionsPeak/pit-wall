import test from "node:test";
import assert from "node:assert/strict";
import { newPlan } from "../../docs/lib/plan.js";
import { rainAdvice } from "../../docs/lib/rain.js";

const plan = forecast => ({ ...newPlan(), raceMinutes: 360, forecast, car: { lapTimeS: 105, fuelPerLapL: 2.8, tankL: 100, pitLossS: 45, reserveLaps: 1 } });
const spell = (fromMin, toMin, chance, strength) => ({ fromMin, toMin, chance, strength });

test("no forecast, no advice", () => assert.equal(rainAdvice(plan([])), null));
test("rain from hour 2 to 4 leaves the start dry", () => {
  const r = rainAdvice(plan([spell(120, 240, 100, 0.9)]));
  assert.equal(r.startTire, "slick");
  assert.equal(r.changes[0].tire, "wet");
  assert.ok(r.changes[0].atMin >= 120 && r.changes[0].atMin < 150, String(r.changes[0].atMin));
  assert.equal(r.changes[1].tire, "slick");
  assert.ok(r.changes[1].atMin > 240);
  assert.ok(r.lapsLost > 0);
});
test("a 0% chance needs no change and costs nothing", () => {
  assert.deepEqual(rainAdvice(plan([spell(0, 360, 0, 0.9)])), { startTire: "slick", changes: [], lapsLost: 0 });
});
test("where spells overlap the heavier one counts", () => {
  const heavy = rainAdvice(plan([spell(60, 180, 100, 0.9)]));
  assert.deepEqual(rainAdvice(plan([spell(60, 180, 10, 0.3), spell(60, 180, 100, 0.9)])), heavy);
});
