import test from "node:test";
import assert from "node:assert/strict";
import { makeStore, StaleRevisionError } from "../../docs/js/store.js";
import { newPlan } from "../../docs/lib/plan.js";

const memory = (start = {}) => {
  const m = new Map(Object.entries(start));
  return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), keys: () => [...m.keys()] };
};
const named = name => ({ ...newPlan(), name });
const once = watch => new Promise(done => { const stop = watch(v => { done(v); queueMicrotask(() => stop()); }); });

test("a created plan can be read back", async () => {
  const s = makeStore(null, memory());
  const id = await s.createPlan(named("Daytona"));
  assert.equal(s.mode, "device");
  assert.equal((await once(cb => s.watchPlan(id, cb))).name, "Daytona");
  assert.deepEqual((await once(cb => s.watchPlans(cb))).map(p => p.id), [id]);
});
test("the second of two clashing saves is refused with the newer plan", async () => {
  const s = makeStore(null, memory());
  const id = await s.createPlan(named("a"));
  assert.equal(await s.savePlan(id, named("b"), 1), 2);
  await assert.rejects(s.savePlan(id, named("c"), 1), e => e instanceof StaleRevisionError && e.current.name === "b" && e.current.rev === 2);
});
test("watchers hear about a save", async () => {
  const s = makeStore(null, memory());
  const id = await s.createPlan(named("a"));
  const seen = [];
  s.watchPlan(id, p => seen.push(p.name));
  await s.savePlan(id, named("b"), 1);
  assert.deepEqual(seen, ["a", "b"]);
});
test("damaged saved text is set aside, not a crash or a loss", async () => {
  const m = memory({ "opmo-pitwall.plans": "{oops" });
  const s = makeStore(null, m);
  assert.deepEqual(await once(cb => s.watchPlans(cb)), []);
  await s.createPlan(named("a"));
  assert.equal(m.getItem("opmo-pitwall.plans.damaged"), "{oops");
});
test("an older plan missing newer fields still opens", async () => {
  const s = makeStore(null, memory({ "opmo-pitwall.plans": JSON.stringify({ x: { name: "Old", rev: 3, car: { tankL: 80 } } }) }));
  const p = await once(cb => s.watchPlan("x", cb));
  assert.equal(p.car.reserveLaps, 1);
  assert.deepEqual(p.locks, {});
});
test("a missing plan reads as null", async () => {
  assert.equal(await once(cb => makeStore(null, memory()).watchPlan("nope", cb)), null);
});

// Stand-in for the Firebase SDK, holding documents in memory.
function fakeSdk() {
  const docs = new Map();
  return {
    docs,
    initializeApp: () => ({}), initializeAuth: () => ({}), getFirestore: () => ({}),
    collection: () => "endurance_plans", doc: (_, c, id) => ({ id: id ?? "p1" }),
    runTransaction: async (_, fn) => fn({
      get: async ({ id }) => ({ exists: () => docs.has(id), data: () => docs.get(id) }),
      set: ({ id }, d) => docs.set(id, d),
    }),
    signInWithEmailAndPassword: async (_, email, pw) => { if (pw !== "right") throw Object.assign(new Error(), { code: "auth/invalid-credential" }); return email; },
  };
}
test("team saves refuse a clash too", async () => {
  const sdk = fakeSdk();
  const s = makeStore({ projectId: "x" }, memory(), async () => sdk);
  assert.equal(s.mode, "team");
  const id = await s.createPlan(named("a"));
  assert.equal(await s.savePlan(id, named("b"), 1), 2);
  assert.equal(sdk.docs.get(id).rev, 2);
  await assert.rejects(s.savePlan(id, named("c"), 1), StaleRevisionError);
});
test("a wrong team password reads plainly", async () => {
  const s = makeStore({ projectId: "x" }, memory(), async () => fakeSdk());
  await assert.rejects(s.signIn("nope"), /password isn't right/);
  await s.signIn("right");
});
test("creating while offline fails plainly instead of queueing copies", async () => {
  const sdk = fakeSdk();
  sdk.runTransaction = async () => { throw Object.assign(new Error("[code=unavailable]"), { code: "unavailable" }); };
  const s = makeStore({ projectId: "x" }, memory(), async () => sdk);
  await assert.rejects(s.createPlan(named("a")), /Check your internet/);
  assert.equal(sdk.docs.size, 0);
});
test("offline is not reported as missing", async () => {
  const sdk = fakeSdk();
  const missing = fromCache => ({ exists: () => false, empty: true, docs: [], metadata: { fromCache } });
  let send;
  sdk.onSnapshot = (ref, options, cb) => { assert.equal(options.includeMetadataChanges, true); send = cb; return () => {}; };
  const s = makeStore({ projectId: "x" }, memory(), async () => sdk);
  for (const watch of [(cb, off) => s.watchPlan("p", cb, () => {}, off), (cb, off) => s.watchPlans(cb, () => {}, off)]) {
    const got = [];
    watch(() => got.push("answer"), () => got.push("offline"));
    await new Promise(r => setTimeout(r, 5));
    send(missing(true)); send(missing(false));
    assert.deepEqual(got, ["offline", "answer"]);
  }
});
