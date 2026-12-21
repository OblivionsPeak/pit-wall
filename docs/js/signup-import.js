/* Read-only prefill from the OpMo endurance signup page (public data, no login). */
const BASE = "https://firestore.googleapis.com/v1/projects/operation-motorsport-scoring/databases/(default)/documents/";

async function readAll(collection, fetchFn) {
  const docs = [];
  let token = "";
  try {
    do {
      const res = await fetchFn(`${BASE}${collection}?pageSize=300${token && `&pageToken=${encodeURIComponent(token)}`}`);
      if (!res.ok) throw new Error(String(res.status));
      const page = await res.json();
      docs.push(...(page.documents ?? []));
      token = page.nextPageToken ?? "";
    } while (token);
  } catch {
    throw new Error("Couldn't reach the signup page.");
  }
  return docs.map(d => ({ id: d.name.split("/").pop(), ...plain({ mapValue: d }) }));
}

/** Firestore's typed JSON to ordinary values. Whole numbers stay text. */
function plain(v) {
  if (v.mapValue) return Object.fromEntries(Object.entries(v.mapValue.fields ?? {}).map(([k, x]) => [k, plain(x)]));
  if (v.arrayValue) return (v.arrayValue.values ?? []).map(plain);
  return Object.values(v)[0];
}

// Signup dates cover the whole event weekend, so the length comes from the race name.
function minutesFromName(name) {
  const m = /(\d+(?:\.\d+)?)\s*-?\s*h(?:(?:ou)?rs?)?\b/i.exec(name ?? "");
  return m ? Math.round(Number(m[1]) * 60) : null;
}

export async function fetchSignupRaces(fetchFn = fetch) {
  return (await readAll("endurance_races", fetchFn)).map(r => ({
    id: r.id, name: r.format || r.track || "Race", track: r.track ?? "",
    startUtc: Date.parse(r.dateStart) || 0, raceMinutes: minutesFromName(r.format),
    cars: (r.cars ?? []).map((c, i) => ({ id: c.id, name: c.name || `Team ${c.number ?? c.label ?? i + 1}` })),
  }));
}

/** carId null = everyone signed up for the race. */
export async function fetchCarDrivers(raceId, carId, fetchFn = fetch) {
  return (await readAll("endurance_registrations", fetchFn))
    .filter(r => r.raceId === raceId && (carId === null || r.carId === carId))
    .map(r => ({ name: r.name || r.iracing || "Driver", custId: r.custId ?? null }));
}
