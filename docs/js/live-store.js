/* Live car data from the team's Realtime Database. Connected only while someone is looking. */
const HIDDEN_MS = 60000;
let loading = null;

function load(store) {
  return loading ??= Promise.all([store.ready, import("https://www.gstatic.com/firebasejs/10.12.0/firebase-database.js")]).then(([{ app }, sdk]) => {
    sdk.forceWebSockets();       // the fallback loads scripts, which this page's own policy forbids
    return { sdk, db: sdk.getDatabase(app) };
  }).catch(e => { loading = null; throw e; });
}

/** onChange({record, connected, offsetMs}) on every change. Returns stop(). */
export function watchLive(store, planId, onChange, onError) {
  let stopped = false, stops = [], timer = null, link = null;
  const now = { record: null, connected: true, offsetMs: 0, loaded: false };
  const tell = part => { Object.assign(now, part); if (!stopped) onChange(now); };
  const onVisible = () => {
    clearTimeout(timer);
    if (document.hidden) timer = setTimeout(() => link?.sdk.goOffline(link.db), HIDDEN_MS);
    else link?.sdk.goOnline(link.db);
  };
  document.addEventListener("visibilitychange", onVisible);
  load(store).then(({ sdk, db }) => {
    if (stopped) return;
    link = { sdk, db };
    sdk.goOnline(db);
    const on = (path, fn) => stops.push(sdk.onValue(sdk.ref(db, path), snap => fn(snap.val()), onError));
    on(".info/serverTimeOffset", v => tell({ offsetMs: v ?? 0 }));
    on(".info/connected", v => tell({ connected: !!v }));
    on(`live/${planId}`, v => tell({ record: v, loaded: true }));
  }).catch(() => { if (!stopped) onError(); });
  return () => {
    stopped = true;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", onVisible);
    for (const stop of stops) stop();
    link?.sdk.goOffline(link.db);
  };
}
