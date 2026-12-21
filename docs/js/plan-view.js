/* One race plan. Inputs are drawn once; results are updated on every change. */
import { checkPlan } from "../lib/plan.js";
import { buildStints, driverSummary, replanFrom, replanProblem } from "../lib/stints.js";
import { rainAdvice } from "../lib/rain.js";
import { parseLap, fmtLap, fmtDuration, fmtLocal, raceHours } from "../lib/time.js";
import { fmtClock } from "../lib/live.js";
import { el, field, choice } from "./dom.js";

const COLORS = ["#6cb6ff", "#ffb454", "#7ee787", "#e58fd8", "#5ed3d0", "#f0e06a", "#b69cff", "#ff9b85"];
const L_PER_GAL = 3.785411784;
const HOUR_MS = 3600000;

function newDriver(plan) {
  const color = COLORS.find(c => !plan.drivers.some(d => d.color === c)) ?? COLORS[plan.drivers.length % COLORS.length];
  return { id: `d${crypto.getRandomValues(new Uint32Array(1))[0].toString(36)}`, name: "", color, lapTimeS: null, fuelPerLapL: null, maxInRow: null, unavailable: [] };
}

const number = text => (text.trim() === "" || !Number.isFinite(Number(text)) ? null : Number(text));
const show = v => (v == null ? "" : String(Number(v.toFixed(2))));
const localInput = ms => (ms ? new Date(ms - new Date(ms).getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "");
/** "3:20" or "3:20:15" of race time, in seconds. */
const clock = text => { const m = /^\s*(\d+):([0-5]\d)(?::([0-5]\d))?\s*$/.exec(text); return m ? m[1] * 3600 + m[2] * 60 + Number(m[3] ?? 0) : null; };
/** A driver's own number: empty means the car's, unreadable is kept as -1 so it gets pointed out. */
const own = read => text => (text.trim() === "" ? null : read(text) ?? -1);
const ownText = (v, format) => (v === -1 ? "?" : format(v));
const decimal = { inputmode: "decimal" }, whole = { inputmode: "numeric" };

export function planView(app, session, nav) {
  const box = id => el("section", { id });
  const setup = box("setup"), problems = box("problems"), drivers = box("drivers"), stintsBox = box("stints"), rain = box("rain");
  app.replaceChildren(nav, setup, problems, drivers, stintsBox, rain);

  let result = { stints: [] }, drawnHours = "";
  const plan = () => session.plan;
  const fuelOut = l => show(l != null && plan().units === "gal" ? l / L_PER_GAL : l);
  const fuelIn = text => { const v = number(text); return v != null && plan().units === "gal" ? v * L_PER_GAL : v; };
  const changed = () => { session.changed(); drawResults(); };
  /** Store what was typed under `key` of whatever `target()` is now. */
  const set = (target, key, read) => text => { target()[key] = read(text); changed(); };
  const nameOf = d => d.name.trim() || `Driver ${plan().drivers.indexOf(d) + 1}`;
  const hoursNow = () => (checkPlan(plan()).some(x => ["raceMinutes", "startUtc"].includes(x.field)) ? [] : raceHours(plan().startUtc, plan().raceMinutes));

  // ---- numbers at the top ---------------------------------------------------
  function drawSetup() {
    const p = plan(), car = () => plan().car, isOpen = setup.querySelector("details")?.open;
    setup.replaceChildren(
      el("div", { class: "row title" },
        field("Race name", p.name, set(plan, "name", String), { class: "wide", placeholder: "Daytona 24" }),
        field("Start (your time)", localInput(p.startUtc), set(plan, "startUtc", t => new Date(t).getTime() || 0), { type: "datetime-local" })),
      el("div", { class: "row numbers" },
        field("Hours", show(p.raceMinutes == null ? null : p.raceMinutes / 60), set(plan, "raceMinutes", t => { const h = number(t); return h == null ? null : Math.round(h * 60); }), decimal),
        field("Lap time", fmtLap(p.car.lapTimeS), set(car, "lapTimeS", parseLap), { placeholder: "1:45.0" }),
        field("Fuel per lap", fuelOut(p.car.fuelPerLapL), set(car, "fuelPerLapL", fuelIn), decimal),
        field("Tank", fuelOut(p.car.tankL), set(car, "tankL", fuelIn), decimal),
        field("Pit stop (s)", show(p.car.pitLossS), set(car, "pitLossS", number), decimal)),
      el("details", { open: isOpen }, el("summary", {}, "More settings"),
        el("div", { class: "row numbers" },
          field("Track", p.track, set(plan, "track", String), { class: "wide" }),
          field("Car", p.carName, set(plan, "carName", String), { class: "wide" }),
          field("Spare laps of fuel", show(p.car.reserveLaps), set(car, "reserveLaps", number), decimal),
          field("Most stints in a row", show(p.maxInRow), set(plan, "maxInRow", number), whole),
          field("Rest to aim for (h)", show(p.minRestH), set(plan, "minRestH", number), decimal),
          choice("Fuel unit", p.units, [["L", "L"], ["gal", "gal"]], v => { plan().units = v; session.changed(); draw(); }))));
  }

  // ---- drivers ----------------------------------------------------------------
  function drawDrivers() {
    const hours = hoursNow(), list = plan().drivers, every = hours.length > 30 ? 6 : 3;
    const openRows = new Set([...drivers.querySelectorAll("details[open]")].map(d => d.closest(".driver").dataset.id));
    drawnHours = String(hours);
    const tick = h => { const [day, time] = fmtLocal(h * HOUR_MS).split(" "); return time === "00:00" ? day : time; };
    drivers.style.setProperty("--hours", hours.length || 1);
    drivers.replaceChildren(el("h2", {}, "Drivers"),
      ...(list.length && hours.length ? [
        el("p", { class: "hint" }, "Click or drag across the hours someone can't drive. Times are yours."),
        el("div", { class: "scale", "aria-hidden": "true" }, hours.map((h, i) => el("span", {}, i % every ? "" : tick(h))))] : []),
      ...list.map((d, i) => driverRow(d, i, hours, openRows.has(d.id))),
      el("button", { onclick: () => {
        plan().drivers.push(newDriver(plan()));
        drawDrivers();
        changed();
        [...drivers.querySelectorAll(".name")].at(-1).focus();
      } }, "Add driver"));
  }

  function driverRow(d, i, hours, isOpen) {
    const bar = hours.length ? hoursBar(d, hours) : el("span");
    const remove = el("button", { class: "danger", onclick: () => { plan().drivers = plan().drivers.filter(x => x !== d); drawDrivers(); changed(); } }, "Remove driver");
    return el("div", { class: "driver", "data-id": d.id, style: { "--driver": d.color } },
      el("input", { class: "name", "aria-label": `Driver ${i + 1} name`, placeholder: `Driver ${i + 1}`, autocomplete: "off", value: d.name,
        oninput: e => { d.name = e.target.value; bar.setAttribute("aria-label", `Hours ${nameOf(d)} can drive`); changed(); } }),
      bar, el("div", { class: "sum" }),
      el("details", { open: isOpen }, el("summary", {}, "Own pace"),
        el("div", { class: "row numbers" },
          field("Own lap time", ownText(d.lapTimeS, fmtLap), set(() => d, "lapTimeS", own(parseLap)), { placeholder: "same as car" }),
          field("Own fuel per lap", ownText(d.fuelPerLapL, fuelOut), set(() => d, "fuelPerLapL", own(fuelIn)), { placeholder: "same as car", ...decimal }),
          field("Most in a row", ownText(d.maxInRow, show), set(() => d, "maxInRow", own(number)), { placeholder: "same as team", ...whole }),
          remove)));
  }

  /** One button per hour. Drag to paint; arrow keys and Enter also work. */
  function hoursBar(d, hours) {
    const cells = hours.map((h, k) => {
      const label = fmtLocal(h * HOUR_MS);
      return el("button", { type: "button", "aria-label": label, title: label, "aria-pressed": String(!d.unavailable.includes(h)), tabindex: k ? "-1" : "0" });
    });
    const isFree = b => b.getAttribute("aria-pressed") === "true";
    const mark = (from, to, free) => {
      for (let k = Math.min(from, to); k <= Math.max(from, to); k++) {
        d.unavailable = d.unavailable.filter(h => h !== hours[k]);
        if (!free) d.unavailable.push(hours[k]);
        cells[k].setAttribute("aria-pressed", String(free));
      }
      changed();
    };
    let drag = null;      // {free, last, x, waiting}
    const moveTo = x => {
      const r = bar.getBoundingClientRect(), k = Math.max(0, Math.min(cells.length - 1, Math.floor((x - r.left) / r.width * cells.length)));
      if (k === drag.last && !drag.waiting) return;
      mark(drag.last, k, drag.free);        // the whole span: fast drags skip cells
      drag.last = k;
      drag.waiting = false;
    };
    const bar = el("div", {
      class: "hours", role: "group", "aria-label": `Hours ${nameOf(d)} can drive`,
      onpointerdown: e => {
        const k = cells.indexOf(e.target);
        if (k < 0 || e.button) return;
        // A finger may be about to scroll the page, so wait for a sideways move or a tap.
        drag = { free: !isFree(cells[k]), last: k, x: e.clientX, waiting: true };
        bar.setPointerCapture(e.pointerId);
        if (e.pointerType !== "touch") moveTo(e.clientX);
      },
      onpointermove: e => { if (drag && !(drag.waiting && Math.abs(e.clientX - drag.x) < 6)) moveTo(e.clientX); },
      onpointerup: () => { if (drag?.waiting) moveTo(drag.x); drag = null; },
      onpointercancel: () => { drag = null; },
      onclick: e => { const k = cells.indexOf(e.target); if (e.detail === 0 && k >= 0) mark(k, k, !isFree(cells[k])); },   // keyboard only
      onkeydown: e => {
        const next = cells[cells.indexOf(e.target) + ({ ArrowRight: 1, ArrowLeft: -1 }[e.key] ?? NaN)];
        if (!next) return;
        e.preventDefault();
        e.target.tabIndex = -1;
        next.tabIndex = 0;
        next.focus();
      },
    }, cells, el("div", { class: "drives", "aria-hidden": "true" }));
    return bar;
  }

  // ---- results ------------------------------------------------------------------
  function drawResults() {
    result = buildStints(plan());
    if (String(hoursNow()) !== drawnHours) drawDrivers();
    problems.replaceChildren(...result.problems.map(x => el("p", {}, x.message)));
    problems.className = result.problems.length ? "todo" : "";
    drawSummary();
    drawStints();
    drawRainAdvice();
  }

  function drawSummary() {
    const { stints } = result, sums = driverSummary(plan(), stints), hours = hoursNow();
    const pct = s => (plan().startUtc + s * 1000 - hours[0] * HOUR_MS) / (hours.length * HOUR_MS) * 100;
    drivers.querySelectorAll(".driver").forEach((row, i) => {
      const s = sums[i];
      row.querySelector(".sum").replaceChildren(...(stints.length ? [
        el("span", {}, `${fmtDuration(s.driveS)} driving${s.shortestRestS == null ? "" : `, rest ${fmtDuration(s.shortestRestS)}`}`),
        ...s.warnings.map(w => el("span", { class: "warn" }, w))] : []));
      row.querySelector(".drives")?.replaceChildren(...stints.filter(x => x.driverId === s.driverId)
        .map(x => el("i", { style: { left: `${pct(x.startS)}%`, right: `${Math.max(0, 100 - pct(x.endS))}%` } })));
    });
  }

  // Rows are kept and updated, not rebuilt: a rebuild would swallow a click made straight after typing.
  const rows = [];
  function newRow(n) {
    const now = () => result.stints[n - 1];
    const relock = change => {
      const s = now();
      plan().locks[n] = { driverId: s.driverId, laps: plan().locks[n]?.laps ?? null, ...change };
      changed();
    };
    const cell = (...content) => el("td", {}, ...content);
    const time = cell(), laps = cell(), fuel = cell(), note = el("span", { class: "warn" });
    const pick = el("select", { "aria-label": `Driver for stint ${n}`, onchange: () => relock({ driverId: pick.value || null }) });
    const count = el("input", { class: "laps", "aria-label": `Laps in stint ${n}`, ...whole,
      onchange: () => { const v = number(count.value); relock({ laps: v >= 1 ? Math.round(v) : null }); count.value = now()?.laps ?? ""; } });
    const lock = el("button", { class: "lock", onclick: () => {
      if (!plan().locks[n]) return relock({});
      delete plan().locks[n];
      changed();
    } });
    const tr = el("tr", {}, cell(String(n)), time, cell(pick, note), laps, cell(count), fuel, cell(lock));
    let names = null;
    return { tr, update(s) {
      const ran = !!plan().replan && n < plan().replan.n, list = plan().drivers.map(d => [d.id, nameOf(d)]);
      if (names !== JSON.stringify(list)) {
        names = JSON.stringify(list);
        pick.replaceChildren(new Option("Needs a driver", ""), ...list.map(([id, name]) => new Option(name, id)));
      }
      const driver = plan().drivers.find(d => d.id === s.driverId);
      pick.value = driver?.id ?? "";
      tr.className = [ran && "ran", !driver && "open", s.locked && "locked"].filter(Boolean).join(" ");
      tr.style.setProperty("--driver", driver?.color ?? "transparent");
      time.textContent = fmtLocal(plan().startUtc + s.startS * 1000);
      laps.textContent = `${s.startLap}-${s.endLap}`;
      fuel.textContent = `${fuelOut(s.fuelL)} ${plan().units}`;
      note.textContent = s.note === "Needs a driver" ? "" : s.note;
      if (document.activeElement !== count) count.value = s.laps;
      pick.disabled = count.disabled = lock.disabled = ran;
      lock.textContent = ran ? "Done" : s.locked ? "Locked" : "Lock";
      lock.setAttribute("aria-label", ran ? `Stint ${n} is done` : `${s.locked ? "Unlock" : "Lock"} stint ${n}`);
    } };
  }

  const tbody = el("tbody"), stintsTitle = el("h2");
  const undo = el("button", { onclick: () => { plan().replan = null; changed(); } }, "Undo re-plan");
  function drawStints() {
    const { stints, totalLaps } = result;
    stintsBox.hidden = !stints.length;
    stintsTitle.textContent = `Stints: ${stints.length} (${stints.length - 1} stops, ${totalLaps} laps)`;
    while (rows.length < stints.length) { rows.push(newRow(rows.length + 1)); tbody.append(rows.at(-1).tr); }
    while (rows.length > stints.length) rows.pop().tr.remove();
    stints.forEach((s, i) => rows[i].update(s));
    undo.hidden = !plan().replan;
  }

  let showReplan;
  function buildStintsBox() {
    const n = field("Next stint", "", () => {}, whole), lap = field("Starts on lap", "", () => {}, whole), at = field("At race time", "", () => {}, { placeholder: "h:mm" });
    const error = el("p", { role: "alert", class: "warn" });
    const text = f => f.querySelector("input").value;
    const form = el("details");
    showReplan = point => {
      [[n, point.n], [lap, point.lap], [at, fmtClock(point.timeS)]].forEach(([f, v]) => { f.querySelector("input").value = v; });
      form.open = true;
      form.scrollIntoView({ block: "center" });
    };
    stintsBox.replaceChildren(stintsTitle,
      el("p", { class: "hint" }, "Picking a driver or changing the laps locks that stint, so it stays put when the rest changes."),
      el("table", {}, el("thead", {}, el("tr", {}, ["#", "Your time", "Driver", "On laps", "Laps", "Fuel", "Keep"].map(h => el("th", {}, h)))), tbody),
      form,
      undo);
    form.append(el("summary", {}, "Re-plan the rest"),
        el("p", { class: "hint" }, "Race not going to plan? Say where the next stint really starts. Earlier stints stay as they are."),
        el("div", { class: "row numbers" }, n, lap, at, el("button", { onclick: () => {
          const point = { n: number(text(n)), lap: number(text(lap)), timeS: clock(text(at)) };
          error.textContent = replanProblem(plan(), result.stints, point) ?? "";
          if (error.textContent) return;
          plan().replan = replanFrom(plan(), result.stints, point);
          changed();
        } }, "Re-plan")), error);
  }

  // ---- rain -----------------------------------------------------------------------
  const advice = el("div", { id: "advice" });
  function drawRain() {
    const list = plan().forecast;
    const minutes = (s, key) => t => { s[key] = Math.round((number(t) ?? 0) * 60); changed(); };
    rain.replaceChildren(el("h2", {}, "Rain"),
      ...list.map(s => el("div", { class: "row numbers" },
        field("From hour", show(s.fromMin / 60), minutes(s, "fromMin"), decimal),
        field("To hour", show(s.toMin / 60), minutes(s, "toMin"), decimal),
        field("Chance %", show(s.chance), t => { s.chance = Math.max(0, Math.min(100, number(t) ?? 0)); changed(); }, whole),
        choice("How hard", s.strength, [[0.3, "Light"], [0.6, "Moderate"], [0.9, "Heavy"]], v => { s.strength = Number(v); changed(); }),
        el("button", { class: "danger", onclick: () => { plan().forecast = list.filter(x => x !== s); drawRain(); changed(); } }, "Remove"))),
      el("button", { onclick: () => {
        const start = Math.round((plan().raceMinutes ?? 360) / 180) * 60;
        list.push({ fromMin: start, toMin: start + 120, chance: 80, strength: 0.9 });
        drawRain();
        changed();
      } }, "Add rain"), advice);
  }

  function drawRainAdvice() {
    const r = result.stints.length ? rainAdvice(plan()) : null, word = t => (t === "wet" ? "wets" : "slicks");
    advice.replaceChildren(...(r ? [
      el("p", {}, `Start on ${word(r.startTire)}.`),
      ...r.changes.map(c => el("p", {}, `${fmtLocal(plan().startUtc + c.atMin * 60000)}: change to ${word(c.tire)}`)),
      el("p", {}, r.lapsLost ? `About ${r.lapsLost} fewer laps than a dry race.` : "No real effect on laps."),
      el("p", { class: "hint" }, "A rough estimate, not iRacing's own numbers. The stints above don't change for rain. If it stays wet, update the lap time and fuel, then re-plan the rest."),
    ] : []));
  }

  function draw() { drawSetup(); drawDrivers(); drawRain(); drawResults(); }
  buildStintsBox();
  draw();
  return { draw, showReplan };
}
