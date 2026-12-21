/* Lap time and clock helpers. No browser access. */
const HOUR_MS = 3600000;

export function parseLap(text) {
  const m = /^\s*(?:(\d{1,2}):)?(\d+(?:\.\d+)?)\s*$/.exec(text ?? "");
  if (!m) return null;
  const secs = Number(m[2]);
  if (m[1] === undefined) return secs;
  return secs < 60 ? Number((Number(m[1]) * 60 + secs).toFixed(3)) : null;
}

export function fmtLap(s) {
  if (s == null) return "";
  const tenths = Math.round(s * 10);
  return `${Math.floor(tenths / 600)}:${((tenths % 600) / 10).toFixed(1).padStart(4, "0")}`;
}

export function fmtDuration(s) {
  const min = Math.round(s / 60);
  return `${Math.floor(min / 60)}h ${String(min % 60).padStart(2, "0")}m`;
}

/** "Sat 23:30" in the given zone, or the viewer's own. */
export function fmtLocal(utcMs, timeZone) {
  const parts = new Intl.DateTimeFormat("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone }).formatToParts(utcMs);
  const get = type => parts.find(p => p.type === type).value;
  return `${get("weekday")} ${get("hour")}:${get("minute")}`;
}

/** Every UTC epoch hour the race touches. */
export function raceHours(startUtc, raceMinutes) {
  const first = Math.floor(startUtc / HOUR_MS);
  const end = Math.ceil((startUtc + raceMinutes * 60000) / HOUR_MS);
  return Array.from({ length: Math.max(0, end - first) }, (_, i) => first + i);
}
