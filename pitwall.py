"""The Pit Wall unifier: fuse race config + weather forecast + live telemetry
into one state, with plan-vs-actual deltas and actionable alerts.

build_plan() is computed once when config/forecast change.
compute_live() runs every telemetry frame and is a pure function (unit-tested).
"""

from __future__ import annotations

import stint
import strategy


def build_plan(config: dict, forecast: list | None, gripset: dict | None = None) -> dict:
    """Combine the dry stint plan and the Tempest weather plan.

    A grip-lab gripset (optional) overrides the weather crossover + wet penalty
    with measured numbers instead of the [GUESS] defaults.
    """
    overrides = {
        "race_minutes": float(config.get("race_minutes", 120.0)),
        "dry_lap_s": float(config.get("lap_time_s", 105.0)),
        "pit_loss_s": float(config.get("pit_loss_s", 45.0)),
        "fuel_per_lap_dry_l": float(config.get("fuel_per_lap_l", 2.8)),
        "tank_l": float(config.get("tank_l", 100.0)),
    }
    if gripset and isinstance(gripset.get("tempest_params"), dict):
        tp = gripset["tempest_params"]
        if "crossover_wetness" in tp:
            overrides["crossover_wetness"] = float(tp["crossover_wetness"])
            overrides["recross_wetness"] = max(0.0, float(tp["crossover_wetness"]) - 0.1)
        if "wet_pace_penalty_s" in tp and overrides["dry_lap_s"] > 0:
            overrides["wet_pace_delta_pct"] = round(
                100.0 * float(tp["wet_pace_penalty_s"]) / overrides["dry_lap_s"], 2)

    stint_plan = stint.plan_stints(config, config.get("drivers") or [])
    weather_plan = strategy.build_strategy(forecast or [], overrides)
    return {
        "stint_plan": stint_plan,
        "weather_plan": weather_plan,
        "crossover_wetness": weather_plan.get("model_crossover_wetness"),
        "gripset_applied": bool(gripset),
    }


def _next_crossover_min(weather_plan: dict, elapsed_min: float):
    """Session-minute of the next tire change in the weather plan, or None."""
    for w in weather_plan.get("tire_windows", [])[1:]:
        if w["start_min"] > elapsed_min + 1e-6:
            return w["start_min"], w["tire"]
    return None, None


def compute_live(config: dict, plan: dict, frame: dict) -> dict:
    """Pure plan-vs-actual reconciliation for one telemetry frame."""
    tank = float(config.get("tank_l", 100.0))
    fpl = float(config.get("fuel_per_lap_l", 2.8))
    target_lap_s = float(config.get("lap_time_s", 105.0))
    reserve_l = fpl * 2.0

    laps = int(frame.get("lap", 0) or 0)
    fuel_l = float(frame.get("fuel_l", 0.0) or 0.0)
    elapsed_min = float(frame.get("session_time_s", 0.0) or 0.0) / 60.0

    # --- fuel plan-vs-actual ---
    used = max(0.0, tank - fuel_l)
    planned_used = laps * fpl
    fuel_delta_l = round(used - planned_used, 2)          # + = overburning
    laps_of_fuel_left = int((fuel_l - reserve_l) / fpl) if fpl > 0 else 0
    laps_of_fuel_left = max(0, laps_of_fuel_left)

    # --- stint / pit window ---
    stints = plan.get("stint_plan", {}).get("stints", [])
    cur = stint.stint_for_lap(stints, max(1, laps))
    laps_to_pit_plan = None
    if cur and cur.get("pit_lap"):
        laps_to_pit_plan = max(0, cur["pit_lap"] - laps)

    # --- tire recommendation vs weather ---
    crossover = plan.get("crossover_wetness") or 0.4
    wet01 = float(frame.get("track_wetness_01", 0.0) or 0.0)
    recommended_tire = "wet" if wet01 >= crossover else "slick"
    current_tire = frame.get("player_tire_compound", "slick")
    tire_mismatch = recommended_tire != current_tire
    xover_min, xover_tire = _next_crossover_min(plan.get("weather_plan", {}), elapsed_min)

    # --- pace ---
    last_lap_s = frame.get("last_lap_s")
    pace_delta_s = round(last_lap_s - target_lap_s, 2) if last_lap_s else None

    # --- alerts (ordered by urgency) ---
    alerts = []
    if frame.get("on_pit_road"):
        alerts.append({"level": "info", "text": "On pit road"})
    if laps_of_fuel_left <= 0:
        alerts.append({"level": "critical", "text": "PIT NOW — fuel below reserve"})
    elif laps_of_fuel_left <= 1:
        alerts.append({"level": "critical", "text": "PIT THIS LAP — fuel"})
    elif laps_of_fuel_left <= 3:
        alerts.append({"level": "warn", "text": f"Fuel: {laps_of_fuel_left} laps left"})
    if tire_mismatch:
        alerts.append({"level": "warn",
                       "text": f"Switch to {recommended_tire.upper()} (track {int(wet01 * 100)}% wet)"})
    if fuel_delta_l >= 1.0:
        alerts.append({"level": "warn", "text": f"Overburning +{fuel_delta_l:.1f}L vs plan"})
    elif fuel_delta_l <= -1.0:
        alerts.append({"level": "info", "text": f"Saving {abs(fuel_delta_l):.1f}L vs plan"})
    if xover_min is not None and xover_min - elapsed_min <= 5:
        alerts.append({"level": "warn",
                       "text": f"{xover_tire.upper()} crossover in ~{xover_min - elapsed_min:.0f} min"})

    return {
        "laps_completed": laps,
        "fuel_l": round(fuel_l, 2),
        "fuel_used_l": round(used, 2),
        "fuel_delta_l": fuel_delta_l,
        "laps_of_fuel_left": laps_of_fuel_left,
        "current_stint": cur,
        "laps_to_pit_plan": laps_to_pit_plan,
        "pit_in_laps": min([v for v in [laps_of_fuel_left, laps_to_pit_plan] if v is not None], default=None),
        "recommended_tire": recommended_tire,
        "current_tire": current_tire,
        "tire_mismatch": tire_mismatch,
        "next_crossover_min": xover_min,
        "next_crossover_tire": xover_tire,
        "wetness_01": wet01,
        "pace_delta_s": pace_delta_s,
        "alerts": alerts,
    }
