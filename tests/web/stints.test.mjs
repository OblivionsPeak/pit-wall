import test from "node:test";
import assert from "node:assert/strict";
import { newPlan, checkPlan, lapsPerTank } from "../../docs/lib/plan.js";
import { buildStints, withStints } from "../../docs/lib/stints.js";

const base = (over = {}, car = {}) => ({
  ...newPlan(), raceMinutes: 120, startUtc: Date.UTC(2027, 0, 23, 18),
  car: { lapTimeS: 100, fuelPerLapL: 3, tankL: 60, pitLossS: 50, reserveLaps: 1, ...car },
  drivers: [{ id: "a", name: "A", unavailable: [] }], maxInRow: 99, ...over,
});

test("2 h race counts pit time", () => {
  const { stints, totalLaps, problems } = buildStints(base());
  assert.deepEqual(problems, []);
  assert.deepEqual(stints.map(s => [s.startS, s.laps, s.fuelL]),
    [[0, 19, 60], [1950, 19, 60], [3900, 19, 60], [5850, 14, 45]]);
  assert.equal(totalLaps, 71);
});

test("24 h race", () => {
  const { stints, totalLaps } = buildStints(base({ raceMinutes: 1440 }, { lapTimeS: 105, fuelPerLapL: 2.8, tankL: 100, pitLossS: 45 }));
  assert.equal(stints.length, 24);
  assert.equal(stints[23].startS, 83145);
  assert.equal(totalLaps, 813);
});

test("starting mid-race continues numbering", () => {
  const { stints } = buildStints(base(), { n: 3, lap: 39, timeS: 3900 });
  assert.deepEqual([stints[0].n, stints[0].startLap, stints.at(-1).endLap], [3, 39, 71]);
});

test("exact divisions do not lose a lap to rounding", () => {
  assert.equal(lapsPerTank(3.3, 1.1, 1), 2);
  assert.equal(lapsPerTank(100, 2.8, 1), 34);
});

for (const [field, value] of [["fuelPerLapL", 0], ["lapTimeS", null], ["tankL", 5], ["pitLossS", -1], ["lapTimeS", NaN], ["reserveLaps", -1]])
  test(`bad ${field} (${value}) is named and builds nothing`, () => {
    const r = buildStints(base({}, { [field]: value }));
    assert.equal(r.stints.length, 0);
    assert.equal(r.problems[0].field, field);
    assert.ok(r.problems[0].message.length > 5);
  });

for (const raceMinutes of [0, null, 1e9])
  test(`race length ${raceMinutes} is refused, never hangs`, () => {
    assert.equal(buildStints(base({ raceMinutes })).problems[0].field, "raceMinutes");
  });

test("a driver whose own fuel use cannot finish a lap is named", () => {
  const p = base();
  p.drivers[0].fuelPerLapL = 50;
  const [problem] = checkPlan(p);
  assert.equal(problem.field, "drivers");
  assert.match(problem.message, /A/);
});

test("the flag always falls after the last lap, for any pace", () => {
  for (let lapTimeS = 60; lapTimeS < 160; lapTimeS += 0.5) {
    const { stints } = buildStints(base({ raceMinutes: 360 }, { lapTimeS, pitLossS: 45 }));
    assert.ok(stints.at(-1).endS >= 21600, `lap ${lapTimeS} ends at ${stints.at(-1).endS}`);
  }
});

test("stints are saved with the plan for the car app to read", () => {
  const plan = base(), saved = withStints(plan);
  assert.equal(saved.stints.length, 4);
  assert.deepEqual(saved.stints[0], { n: 1, driverId: "a", startLap: 1, endLap: 19, startS: 0, fuelL: 60 });
  assert.equal(plan.stints, undefined);
  assert.deepEqual(withStints(base({}, { tankL: null })).stints, []);
});
