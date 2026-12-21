/* The list of race plans, and ways to start one. */
import { newPlan } from "../lib/plan.js";
import { fmtLocal } from "../lib/time.js";
import { el } from "./dom.js";

const when = ms => `${new Date(ms).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}, ${fmtLocal(ms)}`;

/** Next Saturday, 13:00 where the viewer is. */
function nextSaturday() {
  const d = new Date();
  d.setDate(d.getDate() + ((6 - d.getDay()) || 7));
  d.setHours(13, 0, 0, 0);
  return d.getTime();
}

export function racesView(app, store, problem) {
  let plans = [], showArchived = false;
  const list = el("ul", { id: "races" });
  const error = el("p", { role: "alert", class: "alert", hidden: true });
  const attempt = fn => async e => {
    const button = e.currentTarget;
    button.disabled = true;
    error.hidden = true;
    try { await fn(); } catch (x) { error.textContent = x.message || "That didn't work. Try again."; error.hidden = false; }
    button.disabled = false;
  };
  const create = async plan => { location.hash = `#/plan/${await store.createPlan(plan)}`; };
  const archivedToggle = el("label", { class: "check", hidden: true },
    el("input", { type: "checkbox", onchange: e => { showArchived = e.target.checked; draw(); } }), "Show archived");

  app.replaceChildren(
    el("div", { class: "row" }, el("h1", {}, "Races"),
      el("button", { class: "primary", onclick: attempt(() => create({ ...newPlan(), startUtc: nextSaturday() })) }, "New race")),
    error, list, archivedToggle);

  function draw() {
    const shown = plans.filter(p => showArchived || !p.archived).sort((a, b) => b.startUtc - a.startUtc);
    archivedToggle.hidden = !plans.some(p => p.archived);
    list.replaceChildren(...shown.map(({ id, ...plan }) => {
      const name = plan.name || "Unnamed race";
      return el("li", {},
        el("a", { href: `#/plan/${encodeURIComponent(id)}` }, el("strong", {}, name),
          el("span", {}, [plan.track, plan.carName, when(plan.startUtc), plan.raceMinutes && `${plan.raceMinutes / 60} h`].filter(Boolean).join(" · "))),
        el("button", { "aria-label": `Copy ${name}`, onclick: attempt(() => store.createPlan({ ...plan, name: `${name} (copy)`, archived: false, replan: null })) }, "Copy"),
        el("button", { "aria-label": `${plan.archived ? "Restore" : "Archive"} ${name}`, onclick: attempt(() => store.savePlan(id, { ...plan, archived: !plan.archived }, plan.rev)) }, plan.archived ? "Restore" : "Archive"));
    }));
    if (!shown.length) list.append(el("li", { class: "empty" }, "No races yet. Start one with New race."));
  }
  return store.watchPlans(all => { plans = all; draw(); }, () => problem("Couldn't load the team's plans."),
    () => { if (!plans.length) list.replaceChildren(el("li", { class: "empty" }, "Can't reach the team's plans. Trying again...")); });
}
