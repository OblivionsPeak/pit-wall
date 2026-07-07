"""Tempest Strategist — wet-weather strategy engine.

Pure functions only: no I/O, no Flask, no pyirsdk. Everything takes a
forecast timeline + a params dict and returns plain dicts/lists so it is
trivially unit-testable and the web layer can pass user-tweaked params
straight through.

Model overview
--------------
1. simulate_wetness()   — integrate precipitation minus drying into a 0–1
                          track-wetness curve over the race.
2. lap_time()           — lap-time model for (wetness, tire) given the user's
                          dry pace and penalty parameters.
3. plan_tire_windows()  — pick the faster tire minute-by-minute with
                          hysteresis, then keep only switches that pay back
                          the pit loss.
4. fuel_plan()          — laps and fuel per window (wet laps are slower, so
                          fewer laps/hour and slightly less fuel/lap).
5. build_strategy()     — top-level: forecast + params -> full plan.

Every constant lives in DEFAULT_PARAMS and is surfaced in the UI. The
community-guess parameters are documented in RESEARCH.md.
"""

from __future__ import annotations

import math

# ---------------------------------------------------------------------------
# Parameters — all user-visible and adjustable. Values marked [GUESS] are
# community estimates, not documented iRacing numbers (see RESEARCH.md §2).
# ---------------------------------------------------------------------------

DEFAULT_PARAMS = {
    # Race / car basics (user must set these)
    "race_minutes": 120.0,          # race length
    "dry_lap_s": 105.0,             # dry pace on slicks, seconds
    "pit_loss_s": 45.0,             # total time lost for a stop (drive-through delta + service)
    "fuel_per_lap_dry_l": 2.8,      # dry fuel burn, litres/lap
    "tank_l": 100.0,                # tank capacity, litres
    "starting_tire": "slick",       # "slick" | "wet"

    # Pace model [GUESS] defaults — calibrate from practice
    "wet_pace_delta_pct": 10.0,     # wet tires on a fully wet track vs dry pace
    "wet_on_dry_penalty_pct": 7.0,  # wet tires on a bone-dry track (overheating)
    "slick_on_wet_penalty_pct": 30.0,  # slicks at full wet (near-undriveable)
    "slick_wet_knee": 0.25,         # wetness where slicks start falling off a cliff
    "fuel_wet_factor": 0.92,        # fuel/lap multiplier at full wet (slower = less fuel)

    # Wetness dynamics [GUESS]
    "wetting_rate_per_min": 0.08,   # wetness gained per minute at 100% precip intensity
    "base_drying_rate_per_min": 0.025,  # wetness lost per minute, no rain, baseline
    "temp_dry_boost_per_c": 0.0006,     # extra drying per °C of track temp above 20 °C
    "wind_dry_boost_per_ms": 0.0008,    # extra drying per m/s of wind
    "initial_wetness": 0.0,         # 0=dry .. 1=soaked at race start

    # Crossover / decision [GUESS]
    "crossover_wetness": 0.40,      # above this, wets are faster
    "recross_wetness": 0.30,        # on a drying track, slicks pay below this (hysteresis)
    "timestep_min": 1.0,            # simulation resolution
    "min_window_min": 4.0,          # ignore tire windows shorter than this
}

TIRES = ("slick", "wet")


def merged_params(overrides: dict | None = None) -> dict:
    """DEFAULT_PARAMS with numeric overrides applied (unknown keys ignored)."""
    p = dict(DEFAULT_PARAMS)
    for k, v in (overrides or {}).items():
        if k not in p:
            continue
        if k == "starting_tire":
            if v in TIRES:
                p[k] = v
        else:
            try:
                p[k] = float(v)
            except (TypeError, ValueError):
                pass
    return p


# ---------------------------------------------------------------------------
# 1. Wetness simulation
# ---------------------------------------------------------------------------

def _forecast_at(forecast: list[dict], t_min: float) -> dict:
    """Block of the forecast in effect at t_min (step function, blocks sorted
    by t_min; before the first block, the first block applies)."""
    if not forecast:
        return {"t_min": 0, "precip_chance": 0, "precip_intensity": 0,
                "air_temp_c": 20.0, "wind_ms": 2.0, "cloud_cover": 0.5}
    current = forecast[0]
    for block in forecast:
        if block.get("t_min", 0) <= t_min:
            current = block
        else:
            break
    return current


def expected_intensity(block: dict) -> float:
    """Expected precipitation 0..1: chance (%) x intensity (0..1).

    Using the expectation keeps the plan smooth; a 40% chance of heavy rain
    contributes as moderate expected wetting. The UI also lets the user view
    the pessimistic (intensity-if-it-rains) curve by setting chance to 100.
    """
    chance = max(0.0, min(100.0, float(block.get("precip_chance", 0)))) / 100.0
    intensity = max(0.0, min(1.0, float(block.get("precip_intensity", 0))))
    return chance * intensity


def drying_rate(block: dict, params: dict) -> float:
    """Wetness lost per minute when rain isn't (net) falling. [GUESS] model:
    baseline + temp boost + wind boost, halved under full cloud cover."""
    track_temp = float(block.get("air_temp_c", 20.0)) + 8.0  # crude track>air offset
    rate = params["base_drying_rate_per_min"]
    rate += max(0.0, track_temp - 20.0) * params["temp_dry_boost_per_c"]
    rate += max(0.0, float(block.get("wind_ms", 0.0))) * params["wind_dry_boost_per_ms"]
    cloud = max(0.0, min(1.0, float(block.get("cloud_cover", 0.5))))
    return rate * (1.0 - 0.5 * cloud)


def simulate_wetness(forecast: list[dict], params: dict) -> list[dict]:
    """Integrate the forecast into a wetness timeline.

    Returns [{t_min, wetness, precip, block}] at params['timestep_min']
    resolution from t=0 to race_minutes inclusive.
    """
    dt = max(0.25, float(params["timestep_min"]))
    w = max(0.0, min(1.0, float(params["initial_wetness"])))
    out = []
    t = 0.0
    end = float(params["race_minutes"])
    while t <= end + 1e-9:
        block = _forecast_at(forecast, t)
        precip = expected_intensity(block)
        out.append({"t_min": round(t, 3), "wetness": round(w, 4),
                    "precip": round(precip, 4)})
        dw = precip * params["wetting_rate_per_min"] - (1.0 - precip) * drying_rate(block, params)
        w = max(0.0, min(1.0, w + dw * dt))
        t += dt
    return out


# ---------------------------------------------------------------------------
# 2. Lap-time model
# ---------------------------------------------------------------------------

def lap_time(wetness: float, tire: str, params: dict) -> float:
    """Lap time in seconds for a tire at a given wetness (0..1).

    Slicks:  fine while nearly dry, then a steep (quadratic) penalty past the
             'knee' up to slick_on_wet_penalty_pct at full wet.
    Wets:    wet_pace_delta_pct at full wet, plus an overheating penalty that
             grows as the track dries (max wet_on_dry_penalty_pct bone dry).
    """
    w = max(0.0, min(1.0, wetness))
    base = float(params["dry_lap_s"])
    if tire == "slick":
        knee = params["slick_wet_knee"]
        if w <= knee:
            # Below the knee slicks lose only a little: at the knee itself the
            # penalty is 2% of the full slick_on_wet penalty.
            frac = (w / knee) if knee > 0 else 0.0
            pen = params["slick_on_wet_penalty_pct"] * 0.02 * frac
        else:
            frac = (w - knee) / (1.0 - knee)
            pen = params["slick_on_wet_penalty_pct"] * (0.02 + 0.98 * frac * frac)
        return base * (1.0 + pen / 100.0)
    elif tire == "wet":
        pen = params["wet_pace_delta_pct"] * w + params["wet_on_dry_penalty_pct"] * (1.0 - w)
        return base * (1.0 + pen / 100.0)
    raise ValueError(f"unknown tire {tire!r}")


def crossover_wetness_estimate(params: dict) -> float:
    """Wetness where the wet-tire lap time first beats the slick lap time,
    found by scanning the two model curves. Purely informational — the
    planner uses params['crossover_wetness'] (user-adjustable) for decisions."""
    for i in range(0, 1001):
        w = i / 1000.0
        if lap_time(w, "wet", params) < lap_time(w, "slick", params):
            return round(w, 3)
    return 1.0


# ---------------------------------------------------------------------------
# 3. Tire windows
# ---------------------------------------------------------------------------

def _preferred_tire(wetness: float, current: str, params: dict) -> str:
    """Hysteresis rule: switch to wets above crossover_wetness, back to
    slicks only below recross_wetness (dry line forms where cars run)."""
    if current == "slick":
        return "wet" if wetness >= params["crossover_wetness"] else "slick"
    return "slick" if wetness <= params["recross_wetness"] else "wet"


def plan_tire_windows(wetness_timeline: list[dict], params: dict) -> list[dict]:
    """Split the race into tire windows.

    Pass 1: minute-by-minute preferred tire with hysteresis.
    Pass 2: drop windows shorter than min_window_min (merge into neighbour).
    Pass 3: keep a switch only if the pace gained over the window beats
            pit_loss_s; otherwise merge back. Returns
            [{start_min, end_min, tire, avg_wetness, reason}].
    """
    if not wetness_timeline:
        return []
    tire = params["starting_tire"]
    windows = [{"start_min": 0.0, "tire": tire, "points": []}]
    for pt in wetness_timeline:
        want = _preferred_tire(pt["wetness"], tire, params)
        if want != tire:
            windows[-1]["end_min"] = pt["t_min"]
            windows.append({"start_min": pt["t_min"], "tire": want, "points": []})
            tire = want
        windows[-1]["points"].append(pt)
    windows[-1]["end_min"] = wetness_timeline[-1]["t_min"]

    # Pass 2 — merge windows that are too short into the previous window.
    merged = []
    for wdw in windows:
        dur = wdw["end_min"] - wdw["start_min"]
        if merged and dur < params["min_window_min"]:
            merged[-1]["end_min"] = wdw["end_min"]
            merged[-1]["points"].extend(wdw["points"])
        elif merged and merged[-1]["tire"] == wdw["tire"]:
            merged[-1]["end_min"] = wdw["end_min"]
            merged[-1]["points"].extend(wdw["points"])
        else:
            merged.append(wdw)
    windows = merged

    # Pass 3 — a switch must pay back pit loss vs staying on the old tire.
    kept = [windows[0]] if windows else []
    for wdw in windows[1:]:
        prev_tire = kept[-1]["tire"]
        if wdw["tire"] == prev_tire:
            kept[-1]["end_min"] = wdw["end_min"]
            kept[-1]["points"].extend(wdw["points"])
            continue
        gain = _window_gain_s(wdw, prev_tire, params)
        if gain > params["pit_loss_s"]:
            wdw["gain_s"] = round(gain, 1)
            kept.append(wdw)
        else:
            kept[-1]["end_min"] = wdw["end_min"]
            kept[-1]["points"].extend(wdw["points"])

    out = []
    for wdw in kept:
        pts = wdw["points"] or [{"wetness": 0.0}]
        avg_w = sum(p["wetness"] for p in pts) / len(pts)
        out.append({
            "start_min": round(wdw["start_min"], 1),
            "end_min": round(wdw["end_min"], 1),
            "tire": wdw["tire"],
            "avg_wetness": round(avg_w, 3),
            "gain_s": wdw.get("gain_s"),
        })
    return out


def _window_gain_s(window: dict, alternative_tire: str, params: dict) -> float:
    """Seconds gained over the window by running window['tire'] instead of
    alternative_tire, integrated over the window's wetness points."""
    gain = 0.0
    pts = window["points"]
    if not pts:
        return 0.0
    dt = max(0.25, float(params["timestep_min"]))
    for pt in pts:
        lt_new = lap_time(pt["wetness"], window["tire"], params)
        lt_alt = lap_time(pt["wetness"], alternative_tire, params)
        laps_per_min = 60.0 / lt_new
        gain += (lt_alt - lt_new) * laps_per_min * dt
    return gain


# ---------------------------------------------------------------------------
# 4. Fuel plan
# ---------------------------------------------------------------------------

def fuel_plan(windows: list[dict], params: dict) -> dict:
    """Laps + fuel per window, total fuel, and minimum fuel stops.

    Wet running is slower, so fewer laps/hour; fuel/lap also drops slightly
    (fuel_wet_factor at full wet, linear in wetness). Fuel stops are the
    stops needed beyond tire-change stops (tire stops refuel for free —
    same box time assumption, since fuel flows during tire service).
    """
    total_laps = 0.0
    total_fuel = 0.0
    per_window = []
    for wdw in windows:
        dur_min = wdw["end_min"] - wdw["start_min"]
        lt = lap_time(wdw["avg_wetness"], wdw["tire"], params)
        laps = dur_min * 60.0 / lt
        fpl = params["fuel_per_lap_dry_l"] * (
            1.0 - (1.0 - params["fuel_wet_factor"]) * wdw["avg_wetness"])
        fuel = laps * fpl
        per_window.append({
            "start_min": wdw["start_min"], "end_min": wdw["end_min"],
            "tire": wdw["tire"], "est_laps": round(laps, 1),
            "avg_lap_s": round(lt, 2), "fuel_l": round(fuel, 1),
            "fuel_per_lap_l": round(fpl, 2),
        })
        total_laps += laps
        total_fuel += fuel

    tank = params["tank_l"]
    stops_for_fuel = max(0, math.ceil(total_fuel / tank) - 1) if tank > 0 else 0
    tire_stops = max(0, len(windows) - 1)
    return {
        "per_window": per_window,
        "total_laps": round(total_laps, 1),
        "total_fuel_l": round(total_fuel, 1),
        "tire_stops": tire_stops,
        "min_stops_for_fuel": stops_for_fuel,
        "min_total_stops": max(stops_for_fuel, tire_stops),
    }


# ---------------------------------------------------------------------------
# 5. Top level
# ---------------------------------------------------------------------------

def build_strategy(forecast: list[dict], overrides: dict | None = None) -> dict:
    """Forecast blocks + param overrides -> full strategy plan."""
    params = merged_params(overrides)
    timeline = simulate_wetness(forecast, params)
    windows = plan_tire_windows(timeline, params)
    fuel = fuel_plan(windows, params)
    pit_stops = [
        {"t_min": w["start_min"], "to_tire": w["tire"], "gain_s": w.get("gain_s")}
        for w in windows[1:]
    ]
    return {
        "params": params,
        "wetness_timeline": timeline,
        "tire_windows": windows,
        "pit_stops": pit_stops,
        "fuel": fuel,
        "model_crossover_wetness": crossover_wetness_estimate(params),
    }
