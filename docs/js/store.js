/* Where plans are saved: this device, or the team's Firestore. */
import { newPlan } from "../lib/plan.js";

const KEY = "opmo-pitwall.plans";
const COLLECTION = "endurance_plans";
// .invalid can never be registered, so nobody can receive a password reset for it.
const TEAM_EMAIL = "pitwall@opmo.invalid";

export class StaleRevisionError extends Error {
  constructor(current) { super("Someone else changed this plan"); this.current = current; }
}

const UNREACHABLE = "Couldn't reach the team's plans. Check your internet connection and try again.";

/** Fill in fields an older saved plan may lack. */
function complete(plan) {
  const base = newPlan();
  return { ...base, ...plan, car: { ...base.car, ...plan.car } };
}

export function makeStore(config, storage, loadSdk = loadFirebase) {
  return config ? teamStore(config, loadSdk) : deviceStore(storage);
}

function deviceStore(storage) {
  const watchers = new Set();
  const read = () => {
    const text = storage.getItem(KEY);
    try { return JSON.parse(text) ?? {}; } catch {
      storage.setItem(`${KEY}.damaged`, text);
      return {};
    }
  };
  const tell = () => { for (const w of watchers) w(); };
  const write = all => { storage.setItem(KEY, JSON.stringify(all)); tell(); };
  const watch = fn => { watchers.add(fn); fn(); return () => watchers.delete(fn); };
  globalThis.addEventListener?.("storage", e => { if (e.key === KEY) tell(); });
  return {
    mode: "device",
    async signIn() {}, async signOut() {},
    onUser(cb) { cb(true); return () => {}; },
    watchPlans: cb => watch(() => cb(Object.entries(read()).map(([id, p]) => ({ ...complete(p), id })))),
    watchPlan: (id, cb) => watch(() => { const p = read()[id]; cb(p ? complete(p) : null); }),
    async createPlan(plan) {
      const id = Array.from(crypto.getRandomValues(new Uint8Array(10)), b => b.toString(36).padStart(2, "0")).join("");
      write({ ...read(), [id]: { ...plan, rev: 1 } });
      return id;
    },
    async savePlan(id, plan, baseRev) {
      const all = read();
      if (!all[id] || all[id].rev !== baseRev) throw new StaleRevisionError(all[id] ? complete(all[id]) : null);
      write({ ...all, [id]: { ...plan, rev: baseRev + 1 } });
      return baseRev + 1;
    },
  };
}

async function loadFirebase() {
  const at = "https://www.gstatic.com/firebasejs/10.12.0/firebase-";
  const [app, auth, db] = await Promise.all(["app", "auth", "firestore"].map(m => import(`${at}${m}.js`)));
  return { ...app, ...auth, ...db };
}

function teamStore(config, loadSdk) {
  const ready = loadSdk().then(sdk => {
    const app = sdk.initializeApp(config);
    // Not getAuth(): it also loads pop-up sign-in code this page never uses.
    const auth = sdk.initializeAuth(app, { persistence: [sdk.indexedDBLocalPersistence, sdk.browserLocalPersistence] });
    return { sdk, app, auth, db: sdk.getFirestore(app) };
  });
  /** Subscribe once the SDK is loaded; the returned stop works before that too. */
  const later = subscribe => {
    let stop = null, stopped = false;
    ready.then(r => { if (!stopped) stop = subscribe(r); });
    return () => { stopped = true; stop?.(); };
  };
  return {
    mode: "team",
    ready,
    async signIn(password) {
      const { sdk, auth } = await ready;
      try { await sdk.signInWithEmailAndPassword(auth, TEAM_EMAIL, password); } catch (e) {
        if (/credential|password|user-not-found/.test(e.code)) throw new Error("That password isn't right.");
        if (/too-many/.test(e.code)) throw new Error("Too many tries. Wait a few minutes.");
        throw new Error("Couldn't sign in. Check your internet connection.");
      }
    },
    async signOut() { const { sdk, auth } = await ready; await sdk.signOut(auth); },
    onUser: cb => later(({ sdk, auth }) => sdk.onAuthStateChanged(auth, u => cb(!!u))),
    // Offline, Firestore answers "nothing here" from its empty cache; onOffline keeps that apart from a real answer.
    watchPlans: (cb, onError, onOffline) => later(({ sdk, db }) => sdk.onSnapshot(sdk.collection(db, COLLECTION), { includeMetadataChanges: true },
      snap => (snap.empty && snap.metadata.fromCache ? onOffline() : cb(snap.docs.map(d => ({ ...complete(d.data()), id: d.id })))), onError)),
    watchPlan: (id, cb, onError, onOffline) => later(({ sdk, db }) => sdk.onSnapshot(sdk.doc(db, COLLECTION, id), { includeMetadataChanges: true },
      d => (!d.exists() && d.metadata.fromCache ? onOffline() : cb(d.exists() ? complete(d.data()) : null)), onError)),
    async createPlan(plan) {
      const { sdk, db } = await ready;
      const ref = sdk.doc(sdk.collection(db, COLLECTION));
      // A transaction fails when offline; a plain add would queue silently and vanish on reload.
      try {
        await sdk.runTransaction(db, async tx => { if (!(await tx.get(ref)).exists()) tx.set(ref, { ...plan, rev: 1 }); });
      } catch { throw new Error(UNREACHABLE); }
      return ref.id;
    },
    async savePlan(id, plan, baseRev) {
      const { sdk, db } = await ready;
      const ref = sdk.doc(db, COLLECTION, id);
      return sdk.runTransaction(db, async tx => {
        const now = await tx.get(ref);
        if (!now.exists() || now.data().rev !== baseRev) throw new StaleRevisionError(now.exists() ? complete(now.data()) : null);
        tx.set(ref, { ...plan, rev: baseRev + 1 });
        return baseRev + 1;
      }).catch(e => { throw e instanceof StaleRevisionError ? e : new Error(UNREACHABLE); });
    },
  };
}
