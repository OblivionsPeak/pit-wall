import test from "node:test";
import assert from "node:assert/strict";
import { fetchSignupRaces, fetchCarDrivers } from "../../docs/js/signup-import.js";

// Same shape as the signup app's public data; every name here is made up.
const str = stringValue => ({ stringValue }), int = n => ({ integerValue: String(n) });
const race = (id, track, format, cars) => ({
  name: `projects/x/databases/(default)/documents/endurance_races/${id}`,
  fields: {
    track: str(track), format: str(format),
    dateStart: { timestampValue: "2027-06-19T12:00:00Z" }, dateEnd: { timestampValue: "2027-06-21T05:00:00Z" },
    cars: { arrayValue: cars.length ? { values: cars.map(fields => ({ mapValue: { fields } })) } : {} },
  },
});
const reg = (raceId, carId, name) => ({ name: "x/r", fields: { raceId: str(raceId), carId: carId ? str(carId) : { nullValue: null }, name: str(name), custId: int(7) } });
const pages = {
  endurance_races: [
    { documents: [race("r1", "Watkins Glen", "6hrs of the Glen", [{ id: str("c1"), name: str("Team Red"), number: int(1) }, { id: str("c2"), number: int(2) }])], nextPageToken: "more" },
    { documents: [race("r2", "Suzuka", "Suzuka 1000km", [])] },
  ],
  endurance_registrations: [{ documents: [reg("r1", "c1", "Ann Example"), reg("r1", null, "Ben Example"), reg("r2", null, "Cat Example")] }],
};
const fakeFetch = async url => {
  const u = new URL(url), list = pages[u.pathname.split("/").pop()];
  return { ok: true, json: async () => list[u.searchParams.get("pageToken") ? 1 : 0] };
};

test("races map across pages, length from the name", async () => {
  const races = await fetchSignupRaces(fakeFetch);
  assert.deepEqual(races[0], {
    id: "r1", name: "6hrs of the Glen", track: "Watkins Glen", startUtc: Date.UTC(2027, 5, 19, 12), raceMinutes: 360,
    cars: [{ id: "c1", name: "Team Red" }, { id: "c2", name: "Team 2" }],
  });
  assert.equal(races[1].raceMinutes, null);
  assert.deepEqual(races[1].cars, []);
});
test("drivers come from one car, or everyone when no car is given", async () => {
  assert.deepEqual(await fetchCarDrivers("r1", "c1", fakeFetch), [{ name: "Ann Example", custId: "7" }]);
  assert.equal((await fetchCarDrivers("r1", null, fakeFetch)).length, 2);
});
test("an error reads plainly", async () => {
  await assert.rejects(fetchSignupRaces(async () => ({ ok: false, status: 500 })), /Couldn't reach the signup page/);
  await assert.rejects(fetchSignupRaces(async () => { throw new TypeError("x"); }), /Couldn't reach the signup page/);
});
