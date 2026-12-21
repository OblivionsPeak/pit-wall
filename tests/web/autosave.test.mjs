import test from "node:test";
import assert from "node:assert/strict";
import { createAutosave } from "../../docs/js/autosave.js";
import { StaleRevisionError } from "../../docs/js/store.js";

const wait = ms => new Promise(r => setTimeout(r, ms));
function setup(save) {
  const states = [], adopted = [];
  const a = createAutosave({ plan: { rev: 1, v: 0 }, save, delayMs: 5, retryMs: 20, onState: s => states.push(s), onAdopt: p => adopted.push(p.v) });
  return { a, states, adopted };
}

test("quick edits become one save", async () => {
  const saved = [];
  const { a, states } = setup(async (p, rev) => { saved.push([p.v, rev]); return rev + 1; });
  a.plan.v = 1; a.changed(); a.plan.v = 2; a.changed();
  await wait(30);
  assert.deepEqual(saved, [[2, 1]]);
  assert.equal(states.at(-1), "saved");
});
test("an edit made while saving is saved next, on the new revision", async () => {
  const saved = [];
  const { a } = setup(async (p, rev) => { const v = p.v; await wait(15); saved.push([v, rev]); return rev + 1; });
  a.plan.v = 1; a.changed(); await wait(10); a.plan.v = 2; a.changed();
  await wait(60);
  assert.deepEqual(saved, [[1, 1], [2, 2]]);
});
test("a failed save stays visible and is sent later", async () => {
  let online = false;
  const { a, states } = setup(async (p, rev) => { if (!online) throw new Error("offline"); return rev + 1; });
  a.plan.v = 1; a.changed(); await wait(12);
  assert.equal(states.at(-1), "unsaved");
  online = true; await wait(50);
  assert.equal(states.at(-1), "saved");
});
test("a teammate's edit is taken when nothing is pending", () => {
  const { a, adopted } = setup(async () => 2);
  a.remote({ rev: 2, v: 9 });
  assert.deepEqual(adopted, [9]);
  assert.equal(a.plan.v, 9);
});
test("our own save coming back is not a teammate's edit", async () => {
  let a2;
  const { a, adopted, states } = setup(async (p, rev) => { a2.remote({ ...p, rev: rev + 1 }); await wait(2); return rev + 1; });
  a2 = a; a.plan.v = 1; a.changed(); await wait(30);
  assert.deepEqual(adopted, []);
  assert.equal(states.at(-1), "saved");
});
test("a clash keeps what was typed; either choice works", async () => {
  for (const choice of ["mine", "theirs"]) {
    const saved = [];
    const { a, states } = setup(async (p, rev) => {
      if (rev !== 5) throw new StaleRevisionError({ rev: 5, v: 9 });
      saved.push(p.v); return 6;
    });
    a.plan.v = 1; a.changed(); await wait(15);
    assert.equal(states.at(-1), "clash");
    assert.equal(a.plan.v, 1);
    a.resolve(choice); await wait(15);
    assert.equal(a.plan.v, choice === "mine" ? 1 : 9);
    assert.deepEqual(saved, choice === "mine" ? [1] : []);
    assert.equal(states.at(-1), "saved");
  }
});
test("typing during a clash does not overwrite the other version", async () => {
  let calls = 0;
  const { a, states } = setup(async () => { calls++; throw new StaleRevisionError({ rev: 5, v: 9 }); });
  a.changed(); await wait(12); a.plan.v = 3; a.changed(); await wait(40);
  assert.equal(calls, 1);
  assert.equal(states.at(-1), "clash");
});
test("a teammate's edit arriving while we have unsaved typing is a clash", () => {
  const { a, states } = setup(async () => 2);
  a.changed(); a.remote({ rev: 2, v: 9 });
  assert.equal(states.at(-1), "clash");
});
test("taking a teammate's version that arrived mid-save ends as saved", async () => {
  const box = {};
  const { a, states, adopted } = setup(async (p, rev) => { box.a.remote({ rev: rev + 2, v: 9 }); await wait(2); return rev + 1; });
  box.a = a; a.plan.v = 1; a.changed(); await wait(30);
  assert.deepEqual(adopted, [9]);
  assert.equal(states.at(-1), "saved");
});
