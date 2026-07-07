/* Pit Wall client — polls /api/state and paints the board. Read-only observer;
 * setup posts to /api/config. Vanilla JS, no dependencies. */

const $ = (id) => document.getElementById(id);
let plan = null;

function fmtClock(s) {
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}
const GEARS = { "-1": "R", 0: "N" };

async function loadPlan() {
  try { plan = await (await fetch("/api/plan")).json(); renderStintTable(); } catch { /* retry next tick */ }
}

function renderStintTable() {
  if (!plan) return;
  const tb = $("stintTable").querySelector("tbody");
  tb.innerHTML = "";
  for (const s of plan.stint_plan.stints) {
    const tr = document.createElement("tr");
    tr.dataset.stint = s.stint_num;
    tr.innerHTML =
      `<td>${s.stint_num}</td>` +
      `<td><span class="swatch" style="background:${s.driver_color}"></span>${s.driver_name}</td>` +
      `<td>${s.laps_in_stint}</td><td>${s.fuel_load.toFixed(1)} L</td>` +
      `<td>${s.pit_lap ?? "—"}</td>`;
    tb.appendChild(tr);
  }
  const wp = plan.weather_plan;
  $("planMeta").textContent =
    `${plan.stint_plan.total_laps} laps · ${plan.stint_plan.pit_stops} fuel stops` +
    (wp.fuel && wp.fuel.tire_stops ? ` · ${wp.fuel.tire_stops} tire stops` : "") +
    (plan.gripset_applied ? " · gripset applied" : "");
}

function setBar(id, frac) { $(id).style.width = Math.max(0, Math.min(1, frac)) * 100 + "%"; }
function kv(id, text, cls) { const el = $(id); el.textContent = text; el.className = cls || ""; }

function renderAlerts(alerts) {
  const host = $("alerts");
  host.innerHTML = "";
  for (const a of alerts || []) {
    const d = document.createElement("div");
    d.className = "alert " + a.level;
    d.textContent = a.text;
    host.appendChild(d);
  }
}

async function tick() {
  let st;
  try { st = await (await fetch("/api/state")).json(); }
  catch { $("connStatus").textContent = "server unreachable"; return; }

  const f = st.frame, live = st.live, ps = st.plan_summary;

  $("connDot").className = "dot " + (f.connected ? "live" : "demo");
  $("connStatus").textContent = f.connected ? `live · ${f.driver || ""}` : "DEMO (sim not connected)";
  $("clock").textContent = fmtClock(f.session_time_remain_s);

  // live
  $("speed").textContent = Math.round(f.speed_kph);
  $("gear").textContent = GEARS[f.gear] ?? f.gear;
  $("pos").textContent = f.position ?? "–";
  $("lap").textContent = f.lap;
  setBar("thr", f.throttle);
  setBar("brk", f.brake);
  setBar("rpm", (f.rpm || 0) / 9000);

  // fuel
  $("fuelL").textContent = f.fuel_l.toFixed(1);
  setBar("fuelBar", f.fuel_pct);
  kv("fuelLaps", live.laps_of_fuel_left + " laps");
  const fd = live.fuel_delta_l;
  kv("fuelDelta", (fd > 0 ? "+" : "") + fd.toFixed(1) + " L", fd >= 1 ? "bad" : fd <= -1 ? "good" : "");
  kv("fuelHr", f.fuel_use_per_hour != null ? f.fuel_use_per_hour.toFixed(1) + " L/h" : "–");

  // pit window
  $("pitIn").textContent = live.pit_in_laps ?? "–";
  const cs = live.current_stint;
  kv("stintNum", cs ? "#" + cs.stint_num : "–");
  kv("stintDriver", cs ? cs.driver_name : "–");
  kv("stintEnd", cs && cs.pit_lap ? "lap " + cs.pit_lap : "finish");
  const pd = live.pace_delta_s;
  kv("pace", pd == null ? "–" : (pd > 0 ? "+" : "") + pd.toFixed(1) + "s", pd == null ? "" : pd > 0.5 ? "bad" : pd < -0.2 ? "good" : "");

  // weather
  $("wetPct").textContent = Math.round(live.wetness_01 * 100);
  setBar("wetBar", live.wetness_01);
  kv("curTire", (live.current_tire || "–").toUpperCase());
  kv("recTire", (live.recommended_tire || "–").toUpperCase(), live.tire_mismatch ? "warn" : "good");
  kv("xover", live.next_crossover_min != null
    ? `${live.next_crossover_tire.toUpperCase()} @ ${Math.round(live.next_crossover_min)}m` : "—");

  // highlight active stint row
  document.querySelectorAll("#stintTable tr").forEach((tr) =>
    tr.classList.toggle("active", cs && tr.dataset.stint == cs.stint_num));

  renderAlerts(live.alerts);
}

// ---- setup dialog ----
let pendingGripset = undefined;
async function openCfg() {
  const cur = await (await fetch("/api/config")).json();
  const form = $("cfgForm");
  for (const k of ["race_minutes", "lap_time_s", "fuel_per_lap_l", "tank_l", "pit_loss_s"]) {
    if (form[k]) form[k].value = cur.config[k];
  }
  $("gripStatus").textContent = cur.gripset_applied ? "gripset loaded" : "";
  pendingGripset = undefined;
  $("cfgDialog").showModal();
}

$("gripFile").addEventListener("change", (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const r = new FileReader();
  r.onload = () => {
    try { pendingGripset = JSON.parse(r.result); $("gripStatus").textContent = "gripset ready"; }
    catch { $("gripStatus").textContent = "invalid JSON"; pendingGripset = undefined; }
  };
  r.readAsText(file);
});

$("cfgForm").addEventListener("submit", async (e) => {
  if (e.submitter && e.submitter.value === "cancel") return;
  const form = e.target;
  const config = {};
  for (const k of ["race_minutes", "lap_time_s", "fuel_per_lap_l", "tank_l", "pit_loss_s"]) {
    config[k] = parseFloat(form[k].value);
  }
  const body = { config };
  if (pendingGripset !== undefined) body.gripset = pendingGripset;
  await fetch("/api/config", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  await loadPlan();
});

$("cfgBtn").addEventListener("click", openCfg);

loadPlan();
tick();
setInterval(tick, 1000);
