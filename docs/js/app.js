/* Sign-in, addresses and saving. The screens are in the *-view.js files. */
import { FIREBASE_CONFIG } from "./firebase-config.js";
import { makeStore } from "./store.js";
import { createAutosave } from "./autosave.js";
import { withStints } from "../lib/stints.js";
import { el } from "./dom.js";
import { racesView } from "./races-view.js";
import { planView } from "./plan-view.js";

const store = makeStore(FIREBASE_CONFIG, localStorage);
const app = document.getElementById("app");
const statusBox = document.getElementById("status");
const actions = document.getElementById("actions");
const notice = document.getElementById("notice");
const WORDS = {
  saved: store.mode === "device" ? "Saved on this device only" : "Saved",
  saving: "Saving", unsaved: "Not saved yet", clash: "Not saved yet",
};

const open = new Map();      // plan id -> autosave, kept so unsent edits survive changing screens
let leave = () => {};
let signedIn = false;
let current = null;          // id of the plan on screen

function setStatus(state) {
  const shown = state === "saving" && !navigator.onLine && store.mode === "team" ? "unsaved" : state;
  statusBox.textContent = WORDS[shown] ?? "";
  statusBox.dataset.state = shown ?? "";
}
/** Kept in the header, which stays in view: a clash here, or unsent work in another plan. */
function drawNotice() {
  const here = open.get(current), clash = here?.state === "clash";
  const others = [...open].filter(([id, s]) => id !== current && s.dirty());
  notice.replaceChildren(
    ...(clash ? [el("div", { role: "alert", class: "alert row" }, "Someone else changed this plan while you were editing. Your changes aren't being saved.",
      el("button", { onclick: () => here.resolve("theirs") }, "Use theirs"), el("button", { onclick: () => here.resolve("mine") }, "Keep mine"))] : []),
    ...others.map(([id, s]) => el("div", { class: "alert" }, "Not saved yet: ", el("a", { href: `#/plan/${encodeURIComponent(id)}` }, s.plan.name || "Unnamed race"))));
}
const problem = text => app.replaceChildren(el("p", { role: "alert", class: "alert" }, text), el("p", {}, el("a", { href: "#/" }, "All races")));

function showSignIn() {
  const error = el("p", { role: "alert", class: "alert", hidden: true });
  const password = el("input", { type: "password", autocomplete: "current-password", required: true });
  const button = el("button", { class: "primary" }, "Sign in");
  app.replaceChildren(el("form", {
    class: "signin",
    onsubmit: async e => {
      e.preventDefault();
      button.disabled = true;
      error.hidden = true;
      try { await store.signIn(password.value); } catch (x) { error.textContent = x.message; error.hidden = false; }
      button.disabled = false;
    },
  }, el("h1", {}, "Team sign-in"), el("label", { class: "field" }, el("span", {}, "Team password"), password), button, error));
  password.focus();
}

function showPlan(id) {
  let view = null, session = open.get(id);
  current = id;
  const start = plan => {
    if (!session) {
      session = createAutosave({
        plan, save: (p, rev) => store.savePlan(id, withStints(p), rev),
        onState: s => { session.state = s; session.show?.(s); drawNotice(); }, onAdopt: () => session.redraw?.(),
      });
      open.set(id, session);
    }
    session.show = setStatus;
    session.redraw = () => view.draw();
    view = planView(app, session);
    if (!session.plan.stints) session.changed();        // saved before stints were stored
    if (!session.dirty()) setStatus("saved");
    else if (session.state === "clash") setStatus("clash");
    else session.changed();
  };
  if (session) start();        // unsent edits open even with no connection
  const stop = store.watchPlan(id, plan => {
    if (!plan) return view ? undefined : problem("That plan isn't here. Check the link.");
    if (!view) start(plan);
    session.remote(plan);
  }, () => view || problem("Couldn't open that plan."), () => view || problem("Can't reach the team's plans. Trying again..."));
  if (store.mode === "team") {
    const copy = el("button", { onclick: async () => {
      try { await navigator.clipboard.writeText(location.href); copy.textContent = "Copied"; } catch { copy.textContent = "Copy it from the address bar"; }
      setTimeout(() => { copy.textContent = "Copy link"; }, 2000);
    } }, "Copy link");
    actions.append(copy);
  }
  return () => { stop(); current = null; if (session) { session.show = session.redraw = null; session.flush(); } };
}

function route() {
  leave();
  leave = () => {};
  actions.replaceChildren();
  setStatus(null);
  drawNotice();
  if (!signedIn) return showSignIn();
  if (store.mode === "team") actions.append(el("button", { class: "quiet", onclick: () => store.signOut() }, "Sign out"));
  const id = /^#\/plan\/(.+)$/.exec(location.hash)?.[1];
  leave = id ? showPlan(decodeURIComponent(id)) : racesView(app, store, problem);
  drawNotice();
}

store.ready?.catch(() => problem("Couldn't load the team's plans. Check your internet connection and reload."));
store.onUser(ok => { signedIn = ok; route(); });
addEventListener("hashchange", route);
addEventListener("online", () => { for (const s of open.values()) s.flush(); });
document.addEventListener("visibilitychange", () => { if (document.hidden) for (const s of open.values()) s.flush(); });
addEventListener("beforeunload", e => { if ([...open.values()].some(s => s.dirty())) e.preventDefault(); });
