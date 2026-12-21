/* Plan shape, defaults and checks. No browser access. */

export const SCHEMA = "opmo-pitwall/plan@1";
export const MAX_RACE_MINUTES = 48 * 60;

export function newPlan() {
  return {
    schema: SCHEMA, rev: 1, name: "", track: "", carName: "", archived: false,
    startUtc: 0, raceMinutes: 1440, units: "L",
    car: { lapTimeS: null, fuelPerLapL: null, tankL: null, pitLossS: null, reserveLaps: 1 },
    maxInRow: 2, minRestH: 2,
    drivers: [], locks: {}, forecast: [], replan: null,
  };
}

/** Full laps one tank covers while keeping the reserve. */
export function lapsPerTank(tankL, fuelPerLapL, reserveLaps) {
  return Math.floor(tankL / fuelPerLapL - reserveLaps + 1e-9);
}

const between = (v, lo, hi) => Number.isFinite(v) && v >= lo && v <= hi;

/** Everything that stops stints being worked out. Empty list = fine. */
export function checkPlan(plan) {
  const c = plan.car, out = [];
  const need = (ok, field, message) => { if (!ok) out.push({ field, message }); };
  need(between(plan.raceMinutes, 1, MAX_RACE_MINUTES), "raceMinutes", "Race length should be between 1 minute and 48 hours.");
  need(between(plan.startUtc, 1, 8e15), "startUtc", "Pick the race start.");
  need(between(c.lapTimeS, 20, 1800), "lapTimeS", "Lap time should look like 1:45.0.");
  need(between(c.fuelPerLapL, 0.05, 100), "fuelPerLapL", "Fuel per lap needs a number above zero.");
  need(between(c.tankL, 1, 1000), "tankL", "Tank size needs a number above zero.");
  need(between(c.pitLossS, 0, 3600), "pitLossS", "Pit time should be 0 seconds or more.");
  need(between(c.reserveLaps, 0, 20), "reserveLaps", "Spare laps of fuel (in More settings) should be 0 to 20.");
  need(between(plan.maxInRow, 1, 99), "maxInRow", "Most stints in a row (in More settings) should be 1 or more.");
  need(between(plan.minRestH, 0, 48), "minRestH", "Rest to aim for (in More settings) should be 0 hours or more.");
  if (out.length) return out;
  need(lapsPerTank(c.tankL, c.fuelPerLapL, c.reserveLaps) >= 1, "tankL", "The tank is too small for one lap plus the reserve.");
  for (const d of plan.drivers) {
    const who = d.name || "the unnamed driver";
    need(d.lapTimeS == null || between(d.lapTimeS, 20, 1800), "drivers", `Own lap time for ${who} should look like 1:45.0, or be empty.`);
    need(d.fuelPerLapL == null || (between(d.fuelPerLapL, 0.05, 100) && lapsPerTank(c.tankL, d.fuelPerLapL, c.reserveLaps) >= 1),
      "drivers", `Own fuel per lap for ${who} needs a number the tank can cover, or be empty.`);
    need(d.maxInRow == null || between(d.maxInRow, 1, 99), "drivers", `Most in a row for ${who} should be 1 or more, or be empty.`);
  }
  return out;
}
