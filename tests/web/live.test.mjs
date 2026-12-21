import test from "node:test";
import assert from "node:assert/strict";
import { liveState, replanPoint, boxAdvice, samePerson, fmtClock } from "../../docs/lib/live.js";

const record = { state: "driving", session: "Race", driver: "Ann", lap: 47, boxLap: 58, toEnd: false, stintN: 2, stintLap: 35, stintS: 3615.4, at: 1_000_000 };
const row = { n: 2, startLap: 35, endLap: 55 };

test("data ages from live to old to none", () => {
  const kind = s => liveState(record, 1_000_000 + s * 1000).kind;
  assert.deepEqual([0, 9, 11, 59, 61].map(kind), ["live", "live", "old", "old", "none"]);
  assert.equal(liveState(null, 5).kind, "none");
  assert.equal(liveState({ ...record, state: "out" }, 1_002_000).kind, "out");
  assert.equal(liveState({ ...record, state: "out" }, 1_099_000).kind, "none");
  assert.equal(liveState(record, 999_000).ageS, 0);
});

test("the re-plan starts where this stint really did", () => {
  assert.deepEqual(replanPoint(record), { n: 2, lap: 35, timeS: 3615 });
  for (const bad of [{ stintN: 1 }, { session: "Practice" }, { stintS: null }]) assert.equal(replanPoint({ ...record, ...bad }), null);
  assert.equal(replanPoint(null), null);
});

test("box on the earlier of fuel and plan", () => {
  const lap = (r, s = row, more = true) => boxAdvice({ ...record, ...r }, s, more);
  assert.deepEqual(lap({}), { lap: 55, why: "plan" });
  assert.deepEqual(lap({ boxLap: 52 }), { lap: 52, why: "fuel" });
  assert.deepEqual(lap({ lap: 56 }), { lap: 58, why: "fuel" });                          // the planned lap has gone by
  assert.deepEqual(lap({ boxLap: null }), { lap: 55, why: "plan" });
  assert.deepEqual(lap({ boxLap: null, toEnd: true }, row, false), { lap: null, why: "finish" });
  assert.deepEqual(lap({ boxLap: 50 }, row, false), { lap: 50, why: "fuel" });            // last stint, but short on fuel
  assert.deepEqual(lap({ boxLap: 58 }, row, false), { lap: 58, why: "fuel" });
  assert.deepEqual(lap({ boxLap: null }, null), { lap: null, why: "unknown" });
  assert.deepEqual(lap({ boxLap: null, toEnd: true }), { lap: 55, why: "driver" });       // fuel lasts, only the plan wants a stop
  assert.deepEqual(lap({ session: "Practice" }), { lap: 58, why: "fuel" });
});

test("sim names match plan names", () => {
  assert.ok(samePerson("Ben Example2", "ben"));
  assert.ok(samePerson("Ann  Example", "Ann Example"));
  assert.ok(!samePerson("Ann Example", "Ben"));
  assert.ok(!samePerson("Ann", ""));
});

test("race clock", () => {
  assert.equal(fmtClock(51730), "14:22:10");
  assert.equal(fmtClock(59), "0:00:59");
  assert.equal(fmtClock(null), "");
});
