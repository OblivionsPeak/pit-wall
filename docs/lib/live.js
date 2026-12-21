/* What the live car data means. No browser access. */
const OLD_S = 10, GONE_S = 60;

/** How far to trust a record. `nowMs` is the server's clock, never this PC's. */
export function liveState(record, nowMs) {
  if (!record) return { kind: "none", ageS: null };
  const ageS = Math.max(0, (nowMs - record.at) / 1000);
  if (ageS > GONE_S) return { kind: "none", ageS };
  if (record.state === "out") return { kind: "out", ageS };
  return { kind: ageS > OLD_S ? "old" : "live", ageS };
}

/** Where this stint really started, for re-planning, or null when there's nothing to re-plan from. */
export function replanPoint(record) {
  if (!record || record.session !== "Race" || !(record.stintN > 1) || record.stintS == null) return null;
  return { n: record.stintN, lap: record.stintLap, timeS: Math.floor(record.stintS) };
}

/** The lap to box at the end of. `row` is the planned stint, `more` whether another follows it. */
export function boxAdvice(record, row, more) {
  const planned = more && row && record.session === "Race" && row.endLap >= record.lap ? row.endLap : null;
  if (planned != null && record.toEnd) return { lap: planned, why: "driver" };
  if (planned != null && (record.boxLap == null || planned <= record.boxLap)) return { lap: planned, why: "plan" };
  if (record.boxLap != null) return { lap: record.boxLap, why: "fuel" };
  return { lap: null, why: record.toEnd ? "finish" : "unknown" };
}

const words = name => new Set(name.toLowerCase().split(/\s+/).map(w => w.replace(/^\d+|\d+$/g, "")).filter(Boolean));
/** iRacing says "Ben Example2"; the plan may just say "Ben". */
export function samePerson(simName, planName) {
  const a = words(simName), b = words(planName);
  const inside = (x, y) => [...x].every(w => y.has(w));
  return a.size > 0 && b.size > 0 && (inside(a, b) || inside(b, a));
}

/** 51730 -> "14:22:10" */
export function fmtClock(s) {
  if (s == null) return "";
  const t = Math.floor(s), two = v => String(v).padStart(2, "0");
  return `${Math.floor(t / 3600)}:${two(Math.floor(t / 60) % 60)}:${two(t % 60)}`;
}
