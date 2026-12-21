/* Stint maths. No browser access. */
import { checkPlan, lapsPerTank } from "./plan.js";

const round = (v, dp) => Number(v.toFixed(dp));

/** One stint for one driver's pace (driver null = the car's own numbers). */
function stintFor(plan, driver, at, maxLaps) {
  const { tankL, reserveLaps } = plan.car;
  const lapS = driver?.lapTimeS ?? plan.car.lapTimeS;
  const fpl = driver?.fuelPerLapL ?? plan.car.fuelPerLapL;
  // A lap begun before time runs out gets finished.
  const left = Math.ceil((plan.raceMinutes * 60 - at.timeS) / lapS - 1e-9);
  const laps = Math.max(1, Math.min(maxLaps ?? Infinity, lapsPerTank(tankL, fpl, reserveLaps), left));
  return {
    n: at.n, driverId: driver?.id ?? null,
    startS: round(at.timeS, 3), endS: round(at.timeS + laps * lapS, 3),
    startLap: at.lap, endLap: at.lap + laps - 1, laps,
    fuelL: round(Math.min(tankL, (laps + reserveLaps) * fpl), 2),
    locked: false, note: "",
  };
}

const HOUR_MS = 3600000;

function clashes(plan, driver, stint) {
  const from = plan.startUtc + stint.startS * 1000, to = plan.startUtc + stint.endS * 1000;
  return (driver.unavailable ?? []).some(h => h * HOUR_MS < to && (h + 1) * HOUR_MS > from);
}

const limitOf = (plan, driver) => driver.maxInRow ?? plan.maxInRow;

/** Stints straight after stint n that are locked to this driver. */
function lockedAfter(plan, driver, n) {
  let count = 0;
  while (plan.locks[n + count + 1]?.driverId === driver.id) count += 1;
  return count;
}

/** Pick a driver for the next stint, or an open stint when nobody fits. */
function chooseStint(plan, at, log) {
  const free = plan.drivers
    .map(driver => ({ driver, log: log.get(driver.id), stint: stintFor(plan, driver, at) }))
    .filter(o => !clashes(plan, o.driver, o.stint) && o.log.run + 1 + lockedAfter(plan, o.driver, at.n) <= limitOf(plan, o.driver));
  const rest = o => at.timeS - o.log.lastEndS;
  const current = free.find(o => o.log.run > 0);
  const others = free.filter(o => o !== current);
  const rested = others.filter(o => rest(o) >= plan.minRestH * 3600);
  if (rested.length) return rested.reduce((a, b) => (b.log.driveS < a.log.driveS ? b : a)).stint;
  if (current) return current.stint;
  if (others.length) {
    const stint = others.reduce((a, b) => (rest(b) > rest(a) ? b : a)).stint;
    return { ...stint, note: "Short rest" };
  }
  return { ...stintFor(plan, null, at), note: "Needs a driver" };
}

function lockedStint(plan, at, lock) {
  const driver = plan.drivers.find(d => d.id === lock.driverId);
  const stint = { ...stintFor(plan, driver, at, lock.laps), locked: true };
  if (!driver) stint.note = "Needs a driver";
  else if (clashes(plan, driver, stint)) stint.note = "Marked unavailable";
  return stint;
}

/** plan.replan = {n, lap, timeS, kept}: stints already run, then where to carry on. */
export function buildStints(plan, from = plan.replan ?? { n: 1, lap: 1, timeS: 0 }) {
  const problems = checkPlan(plan);
  if (problems.length) return { stints: [], totalLaps: 0, problems };
  const log = new Map(plan.drivers.map(d => [d.id, { driveS: 0, lastEndS: -Infinity, run: 0 }]));
  const stints = [];
  const add = s => {
    stints.push(s);
    for (const [id, l] of log) {
      if (id !== s.driverId) { l.run = 0; continue; }
      l.run += 1; l.driveS += s.endS - s.startS; l.lastEndS = s.endS;
    }
  };
  (from.kept ?? []).forEach(add);
  const at = { n: from.n, lap: from.lap, timeS: from.timeS };
  // Judge by when the last stint ended: a flag that falls during the stop still leaves a lap to run.
  let ranTo = from.timeS;
  while (ranTo < plan.raceMinutes * 60) {
    const lock = plan.locks[at.n];
    const s = lock ? lockedStint(plan, at, lock) : chooseStint(plan, at, log);
    add(s);
    at.n += 1;
    at.lap = s.endLap + 1;
    at.timeS = s.endS + plan.car.pitLossS;
    ranTo = s.endS;
  }
  return { stints, totalLaps: stints.at(-1)?.endLap ?? from.lap - 1, problems };
}

/** Freeze the stints before `n`, ending the last one where the car really is. */
export function replanFrom(plan, stints, { n, lap, timeS }) {
  const kept = stints.filter(s => s.n < n).map(s => ({ ...s }));
  const last = kept.at(-1);
  if (last) {
    last.endLap = lap - 1;
    last.laps = lap - last.startLap;
    last.endS = Math.max(last.startS, timeS - plan.car.pitLossS);
  }
  return { n, lap, timeS, kept };
}

export function driverSummary(plan, stints) {
  const total = stints.reduce((t, s) => t + s.laps, 0);
  return plan.drivers.map(d => {
    const runs = [];
    for (const s of stints.filter(s => s.driverId === d.id)) {
      const last = runs.at(-1);
      if (last && last.endN === s.n - 1) { last.endN = s.n; last.endS = s.endS; last.count += 1; }
      else runs.push({ endN: s.n, startS: s.startS, endS: s.endS, count: 1 });
    }
    const mine = stints.filter(s => s.driverId === d.id);
    const laps = mine.reduce((t, s) => t + s.laps, 0);
    const rests = runs.slice(1).map((r, i) => r.startS - runs[i].endS);
    const shortestRestS = rests.length ? Math.min(...rests) : null;
    const most = Math.max(0, ...runs.map(r => r.count));
    const warnings = [];
    if (total && laps < total / plan.drivers.length / 4) warnings.push("Below iRacing's minimum drive share (a quarter of an equal share)");
    if (most > limitOf(plan, d)) warnings.push(`${most} stints in a row`);
    if (shortestRestS !== null && shortestRestS < plan.minRestH * 3600) warnings.push(`Rest under ${plan.minRestH} h`);
    if (mine.some(s => clashes(plan, d, s))) warnings.push("Drives in hours marked unavailable");
    return {
      driverId: d.id, laps,
      driveS: mine.reduce((t, s) => t + s.endS - s.startS, 0),
      longestRunS: Math.max(0, ...runs.map(r => r.endS - r.startS)),
      shortestRestS, warnings,
    };
  });
}

/** Why this re-plan point can't be right, or null. */
export function replanProblem(plan, stints, { n, lap, timeS }) {
  const before = stints.find(s => s.n === n - 1);
  if (!Number.isInteger(n) || !before) return `Next stint should be 2 to ${stints.length + 1}.`;
  if (!Number.isInteger(lap) || lap <= before.startLap) return `Stint ${n - 1} started on lap ${before.startLap}, so the next one starts on a later lap.`;
  if (!Number.isFinite(timeS) || timeS <= before.startS || timeS >= plan.raceMinutes * 60) return "Race time should be after the last stint started and before the finish.";
  return null;
}

/** The plan with its worked-out stints, for programs that can't work them out themselves. */
export function withStints(plan) {
  const stints = buildStints(plan).stints.map(({ n, driverId, startLap, endLap, startS, fuelL }) => ({ n, driverId, startLap, endLap, startS, fuelL }));
  return { ...plan, stints };
}
