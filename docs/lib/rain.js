/* Tyre advice from the rain forecast. It never changes the stint table. */
import { buildStrategy } from "./strategy.js";

/** Rain spells {fromMin, toMin, chance 0-100, strength 0-1} as the engine's step blocks. */
function blocksOf(spells) {
  const force = s => s.chance * s.strength;
  const edges = [...new Set([0, ...spells.flatMap(s => [s.fromMin, s.toMin])])].sort((a, b) => a - b);
  return edges.map(t => {
    const on = spells.filter(s => s.fromMin <= t && t < s.toMin).sort((a, b) => force(b) - force(a))[0];
    return { t_min: t, precip_chance: on?.chance ?? 0, precip_intensity: on?.strength ?? 0 };
  });
}

export function rainAdvice(plan) {
  if (!plan.forecast.length) return null;
  const blocks = blocksOf(plan.forecast);
  const car = {
    race_minutes: plan.raceMinutes, dry_lap_s: plan.car.lapTimeS, pit_loss_s: plan.car.pitLossS,
    fuel_per_lap_dry_l: plan.car.fuelPerLapL, tank_l: plan.car.tankL,
  };
  const wet = buildStrategy(blocks, car), dry = buildStrategy([], car);
  return {
    startTire: wet.tire_windows[0].tire,
    changes: wet.tire_windows.slice(1).map(w => ({ atMin: w.start_min, tire: w.tire })),
    lapsLost: Math.max(0, Math.round(dry.fuel.total_laps - wet.fuel.total_laps)),
  };
}
