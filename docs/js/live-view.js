/* The car right now, next to the plan. */
import { buildStints } from "../lib/stints.js";
import { fmtLap, fmtLocal } from "../lib/time.js";
import { liveState, replanPoint, boxAdvice, samePerson, fmtClock } from "../lib/live.js";
import { watchLive } from "./live-store.js";
import { el } from "./dom.js";

const L_PER_GAL = 3.785411784;
const APP_LINK = "https://github.com/OblivionsPeak/pit-wall/releases/latest";
const WHY = { fuel: "Fuel decides", plan: "As planned", driver: "Only to change drivers. Fuel lasts to the finish", finish: "Fuel lasts to the finish", unknown: "Not enough data yet" };
const ago = s => (s < 90 ? `${Math.round(s)} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`);

export function liveView(app, store, planId, nav, onReplan) {
  let plan = null, stints = [], live = null, failed = false;
  const title = el("h1"), who = el("p", { id: "who", role: "status" }), note = el("div", { id: "live-note" });
  const box = el("div", { id: "box" }), stats = el("dl", { id: "stats" }), next = el("section", { id: "next" });
  const replan = el("button", { hidden: true, onclick: () => onReplan(replanPoint(live.record)) }, "Re-plan the rest from this stint");
  app.replaceChildren(nav, title, who, note, el("div", { id: "now" }, box, stats), next, replan);

  const fuel = (l, sign = "") => (l == null ? "" : `${sign}${Number((plan.units === "gal" ? l / L_PER_GAL : l).toFixed(plan.units === "gal" ? 2 : 1))} ${plan.units}`);
  const nameOf = id => { const i = plan.drivers.findIndex(d => d.id === id); return i < 0 ? "Needs a driver" : plan.drivers[i].name.trim() || `Driver ${i + 1}`; };
  const stat = (label, main, more = "") => el("div", {}, el("dt", {}, label), el("dd", {}, main || "-"), el("dd", { class: "more" }, more));

  function draw() {
    if (!plan) return;
    title.textContent = plan.name || "Unnamed race";
    const r = live?.record, { kind, ageS } = liveState(r, Date.now() + (live?.offsetMs ?? 0));
    const racing = r?.session === "Race", at = racing ? stints.findIndex(s => s.n === r.stintN) : -1, row = stints[at];
    const shown = kind !== "none";
    app.dataset.live = kind;

    note.replaceChildren(...[
      failed && el("p", { role: "alert", class: "alert" }, "Couldn't open the live data. Reload the page, and sign in again if that doesn't help."),
      !failed && live && !live.connected && el("p", { class: "alert" }, "This page has lost its connection. Trying again..."),
      shown && r.demo && el("p", { class: "todo" }, "Demo race. Not the real car."),
      shown && !racing && el("p", { class: "todo" }, `${r.session || "Not a race"}: the plan's laps and times don't apply yet.`),
    ].filter(Boolean));

    if (failed) who.textContent = "";
    else if (!live?.loaded) who.textContent = "Connecting...";
    else if (!r) who.replaceChildren("Nobody is sending yet. Whoever drives runs the ", el("a", { href: APP_LINK }, "OpMo Pit Wall app"), " on their PC.");
    else if (kind === "none") who.textContent = `Nobody is sending. Last heard from ${r.driver || "the car"} ${ago(ageS)}.`;
    else {
      const wrong = r.state !== "pit" && row?.driverId && r.driver && !samePerson(r.driver, nameOf(row.driverId));
      who.replaceChildren(el("strong", {}, r.driver || "Unknown driver"),
        kind === "out" ? ` got out ${ago(ageS)}` : `${r.state === "pit" ? " in the pits" : ""}, ${ago(ageS)}`,
        ...(wrong ? [" ", el("span", { class: "warn" }, `The plan has ${nameOf(row.driverId)} in this stint.`)] : []));
    }

    box.hidden = stats.hidden = !shown;
    if (!shown) { box.replaceChildren(); stats.replaceChildren(); }
    if (shown) {
      const advice = boxAdvice(r, row, at >= 0 && at < stints.length - 1), thisLap = advice.lap === r.lap;
      box.className = thisLap ? "now" : "";
      box.replaceChildren(el("span", {}, advice.why === "finish" ? "No more stops" : "Box at the end of lap"),
        el("strong", {}, advice.lap ?? (advice.why === "finish" ? "Finish" : "-")),
        el("span", {}, thisLap ? "This lap" : advice.lap ? `${advice.lap - r.lap} more after this one` : ""),
        el("span", {}, WHY[advice.why], advice.why === "fuel" && racing && row ? `. Plan said ${row.endLap}` : advice.why === "plan" && r.boxLap ? `. Fuel lasts to ${r.boxLap}` : ""));
      const over = r.fuelVsPlanL;
      stats.replaceChildren(
        stat("Fuel", fuel(r.fuelL), r.lapsOfFuel == null ? "" : `${r.lapsOfFuel} laps`),
        stat("Lap", String(r.lap), fmtLap(r.lastLapS) && `Last ${fmtLap(r.lastLapS)}`),
        stat("Time left", fmtClock(r.leftS), [r.pos && `P${r.pos}`, r.inc != null && `${r.inc}x`].filter(Boolean).join(", ")),
        stat("Fuel per lap", r.fuelPerLapL == null ? "" : `${(plan.units === "gal" ? r.fuelPerLapL / L_PER_GAL : r.fuelPerLapL).toFixed(2)} ${plan.units}`, r.measured ? "Measured" : "From the plan"),
        stat("Used vs plan", over == null ? "" : fuel(over, over > 0 ? "+" : ""), over == null ? "" : over > 0 ? "More than planned" : "On plan or better"),
        stat("Stint", String(r.stintN), [`Since lap ${r.stintLap}`, r.tire === "wet" ? "wet tires" : r.tire === "dry" && "dry tires"].filter(Boolean).join(", ")));
    }

    const coming = shown && at >= 0 ? stints.slice(at + 1, at + 4) : stints.filter(s => plan.startUtc + s.startS * 1000 > Date.now()).slice(0, 3);
    next.hidden = !coming.length;
    next.replaceChildren(el("h2", {}, "Next in the plan"), el("ul", {}, coming.map(s => {
      const d = plan.drivers.find(x => x.id === s.driverId);
      return el("li", { style: { "--driver": d?.color ?? "transparent" } }, el("span", {}, fmtLocal(plan.startUtc + s.startS * 1000)), el("strong", {}, nameOf(s.driverId)), el("span", {}, `Laps ${s.startLap}-${s.endLap}`));
    })));
    replan.hidden = !shown || !replanPoint(r);
  }

  const stop = watchLive(store, planId, now => { live = now; failed = false; draw(); }, () => { failed = true; draw(); });
  const timer = setInterval(draw, 1000);
  return {
    setPlan(p) { plan = p; stints = buildStints(p).stints; draw(); },
    stop() { stop(); clearInterval(timer); delete app.dataset.live; },
  };
}
