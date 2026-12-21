import test from "node:test";
import assert from "node:assert/strict";
import { newPlan } from "../../docs/lib/plan.js";
import { buildStints, driverSummary, replanFrom, replanProblem } from "../../docs/lib/stints.js";

const START = Date.UTC(2027, 0, 23, 18);
const H0 = START / 3600000;
const make = (ids, over = {}) => ({
  ...newPlan(), raceMinutes: 1440, startUtc: START,
  car: { lapTimeS: 105, fuelPerLapL: 2.8, tankL: 100, pitLossS: 45, reserveLaps: 1 },
  drivers: [...ids].map(id => ({ id, name: id.toUpperCase(), unavailable: [] })), ...over,
});
const hours = (a, b) => Array.from({ length: b - a }, (_, i) => H0 + a + i);
const block = (plan, id, list) => { plan.drivers.find(d => d.id === id).unavailable = list; return plan; };
const order = plan => buildStints(plan).stints.map(s => s.driverId ?? "-").join("");
const longestRun = o => Math.max(...o.match(/([a-z])\1*/g).map(r => r.length));

test("two drivers fall into doubles to get rest", () => assert.ok(order(make("ab")).startsWith("abbaabbaa")));

test("four drivers share evenly", () => {
  const o = order(make("abcd"));
  for (const id of "abcd") assert.equal(o.split(id).length - 1, 6);
});

test("unavailable hours are never used", () => {
  const plan = block(make("abcd"), "b", hours(5, 14));
  const mine = buildStints(plan).stints.filter(s => s.driverId === "b");
  assert.ok(mine.length > 0);
  for (const s of mine) assert.ok(s.endS <= 5 * 3600 || s.startS >= 14 * 3600, `stint ${s.n}`);
});

// Only "a" is free for the first three stints.
const oneFree = over => block(make("ab", over), "b", hours(0, 3));
test("limit 3 allows a triple", () => assert.ok(order(oneFree({ maxInRow: 3 })).startsWith("aaab")));
test("limit 2 leaves the third stint open and says so", () => {
  const { stints } = buildStints(oneFree({ maxInRow: 2 }));
  assert.equal(stints[2].driverId, null);
  assert.equal(stints[2].note, "Needs a driver");
});
test("one driver may have a higher limit than the team", () => {
  const plan = oneFree({ maxInRow: 2 });
  plan.drivers[0].maxInRow = 3;
  assert.ok(order(plan).startsWith("aaab"));
});
test("nobody goes over the limit by themselves", () => assert.ok(longestRun(order(make("abc"))) <= 2));

const locked = make("abcd", { locks: { 5: { driverId: "c" }, 6: { driverId: "c" }, 7: { driverId: "c" } } });
test("a hand-locked triple is kept at limit 2", () => {
  const { stints } = buildStints(locked);
  assert.deepEqual(stints.slice(4, 7).map(s => [s.driverId, s.locked]), [["c", true], ["c", true], ["c", true]]);
});
test("removing a locked driver opens the stint", () => {
  const plan = { ...locked, drivers: locked.drivers.filter(d => d.id !== "c") };
  assert.equal(buildStints(plan).stints[4].driverId, null);
  assert.equal(buildStints(plan).stints[4].note, "Needs a driver");
});
test("a lock can shorten a stint but never overfill the tank", () => {
  const laps = n => buildStints(make("ab", { locks: { 1: { driverId: "a", laps: n } } })).stints[0].laps;
  assert.equal(laps(10), 10);
  assert.equal(laps(500), 34);
});
test("a lock in unavailable hours is kept with a note", () => {
  const plan = block(make("ab", { locks: { 1: { driverId: "a" } } }), "a", hours(0, 2));
  const s = buildStints(plan).stints[0];
  assert.equal(s.driverId, "a");
  assert.equal(s.note, "Marked unavailable");
});

test("no drivers yet still gives the fuel plan", () => {
  const { stints } = buildStints(make(""));
  assert.equal(stints.length, 24);
  assert.ok(stints.every(s => s.driverId === null));
});

test("each driver's own pace sets their stint", () => {
  const plan = make("ab");
  plan.drivers[1].fuelPerLapL = 4;
  const { stints } = buildStints(plan);
  assert.equal(stints[0].laps, 34);
  assert.equal(stints[1].laps, 24);
});

test("summary adds up time, runs and rest", () => {
  const plan = make("ab", { raceMinutes: 240 });
  const { stints } = buildStints(plan);           // a b b a
  assert.equal(stints.map(s => s.driverId).join(""), "abba");
  const [a, b] = driverSummary(plan, stints);
  assert.equal(b.driveS, 2 * 34 * 105);
  assert.equal(b.longestRunS, 2 * 34 * 105 + 45);
  assert.equal(b.shortestRestS, null);
  assert.equal(a.shortestRestS, stints[3].startS - stints[0].endS);
});
test("low share is warned", () => {
  const plan = block(make("abcd"), "d", hours(1, 25));
  const { stints } = buildStints(plan);
  assert.match(driverSummary(plan, stints)[3].warnings.join(), /drive share/);
});
test("a hand-made triple is warned, not blocked", () => {
  const c = driverSummary(locked, buildStints(locked).stints)[2];
  assert.match(c.warnings.join(), /3 stints in a row/);
});

test("re-planning keeps what already happened and carries on from it", () => {
  const plan = make("abcd");
  const before = buildStints(plan).stints;
  plan.replan = replanFrom(plan, before, { n: 4, lap: 95, timeS: 12000 });
  const { stints } = buildStints(plan);
  assert.deepEqual(stints.slice(0, 2), before.slice(0, 2));
  assert.equal(stints[2].endLap, 94);
  assert.deepEqual([stints[3].n, stints[3].startLap, stints[3].startS, stints[3].driverId], [4, 95, 12000, "d"]);
});
test("an impossible re-plan is refused in plain words", () => {
  const plan = make("abcd"), { stints } = buildStints(plan);
  const at = (n, lap, timeS) => replanProblem(plan, stints, { n, lap, timeS });
  assert.equal(at(4, 95, 12000), null);
  assert.match(at(1, 1, 0), /stint/i);
  assert.match(at(99, 95, 12000), /stint/i);
  assert.match(at(4, 60, 12000), /lap/i);
  assert.match(at(4, 95, 7000), /time/i);
  assert.match(at(4, 95, 90000), /time/i);
  assert.match(at(4, null, 12000), /lap/i);
});
test("automatic choice never turns a locked double into a triple", () => {
  for (const ids of ["ab", "abc", "abcd"]) for (const id of ids) for (let n = 2; n < 20; n++) {
    const plan = make(ids, { locks: { [n]: { driverId: id }, [n + 1]: { driverId: id } } });
    assert.ok(longestRun(order(plan)) <= 2, `${ids} ${id} locked ${n}: ${order(plan)}`);
  }
});
test("unreadable own numbers are named, not ignored", () => {
  for (const [key, word] of [["lapTimeS", /own lap time/i], ["fuelPerLapL", /own fuel/i], ["maxInRow", /in a row/i]]) {
    const plan = make("ab");
    plan.drivers[1][key] = -1;
    const { stints, problems } = buildStints(plan);
    assert.equal(stints.length, 0);
    assert.match(problems[0].message, word);
    assert.match(problems[0].message, /B/);
  }
});
