"""Dry stint / fuel / driver-rotation planning.

A standalone port of the endurance-planner core so Pit Wall stays
self-contained (no import from that repo). Given race config + drivers,
returns the stint table: fuel loads, pit laps, and rotation.

Kept intentionally simple and pure so tests can pin exact values.
"""

from __future__ import annotations

import math

SAFETY_BUFFER_LAPS = 2.0            # keep this many laps of fuel in reserve
FUEL_MODE_MULTIPLIERS = {"lean": 0.94, "normal": 1.0, "push": 1.08}


def plan_stints(config: dict, drivers: list | None = None) -> dict:
    """config keys: race_minutes, lap_time_s, tank_l, fuel_per_lap_l,
    pit_loss_s (unused here but kept for parity), fuel_mode, max_continuous_hrs.

    drivers: optional list of {name, id, color, target_lap_s, target_fpl}.
    Returns {stints, total_laps, laps_per_tank, laps_per_stint, ...}.
    """
    race_dur_s = float(config["race_minutes"]) * 60.0
    global_lap_s = float(config["lap_time_s"])
    fuel_capacity = float(config["tank_l"])
    global_base_fpl = float(config["fuel_per_lap_l"])
    fuel_mode = config.get("fuel_mode", "normal")
    max_continuous_hrs = float(config.get("max_continuous_hrs", 2.5))

    multiplier = FUEL_MODE_MULTIPLIERS.get(fuel_mode, 1.0)
    global_fpl = global_base_fpl * multiplier

    g_usable = fuel_capacity - (global_fpl * SAFETY_BUFFER_LAPS)
    laps_per_tank = int(math.floor(g_usable / global_fpl)) if global_fpl > 0 else 999
    g_fatigue_laps = int(math.floor(max_continuous_hrs * 3600 / global_lap_s)) if global_lap_s > 0 else 999
    laps_per_stint = min(laps_per_tank, g_fatigue_laps)

    stints = []
    current_lap = 1
    stint_num = 1
    driver_index = 0
    total_time_s = 0.0
    n_drivers = max(len(drivers), 1) if drivers else 1

    while True:
        driver = (drivers[driver_index % n_drivers]
                  if drivers
                  else {"name": f"Driver {(driver_index % n_drivers) + 1}", "id": None,
                        "color": "#4fc3f7", "target_lap_s": None, "target_fpl": None})

        raw_lap_s = driver.get("target_lap_s")
        d_lap_s = float(raw_lap_s) if raw_lap_s and float(raw_lap_s) > 0 else global_lap_s
        raw_fpl = driver.get("target_fpl")
        d_base_fpl = float(raw_fpl) if raw_fpl and float(raw_fpl) > 0 else global_base_fpl
        d_fpl = d_base_fpl * multiplier

        d_usable = fuel_capacity - (d_fpl * SAFETY_BUFFER_LAPS)
        d_laps_per_tank = int(math.floor(d_usable / d_fpl)) if d_fpl > 0 else 999
        d_fatigue_laps = int(math.floor(max_continuous_hrs * 3600 / d_lap_s)) if d_lap_s > 0 else 999
        d_laps_per_stint = max(min(d_laps_per_tank, d_fatigue_laps), 1)

        remaining_s = race_dur_s - total_time_s
        remaining_laps_avail = int(math.floor(remaining_s / d_lap_s)) if d_lap_s > 0 else 0
        if remaining_laps_avail <= 0:
            break

        stint_laps = min(d_laps_per_stint, remaining_laps_avail)
        end_lap = current_lap + stint_laps - 1
        is_last = remaining_laps_avail <= stint_laps
        pit_lap = end_lap if not is_last else None

        fuel_load = round(stint_laps * d_fpl + d_fpl * SAFETY_BUFFER_LAPS, 2)
        fuel_load = min(fuel_load, fuel_capacity)

        stints.append({
            "stint_num": stint_num,
            "driver_name": driver.get("name", ""),
            "driver_id": driver.get("id"),
            "driver_color": driver.get("color", "#4fc3f7"),
            "start_lap": current_lap,
            "end_lap": end_lap,
            "pit_lap": pit_lap,
            "fuel_load": fuel_load,
            "fuel_mode": fuel_mode,
            "laps_in_stint": stint_laps,
            "is_last": is_last,
            "start_time_s": round(total_time_s, 1),
        })

        total_time_s += stint_laps * d_lap_s
        current_lap = end_lap + 1
        stint_num += 1
        driver_index += 1

    total_laps = stints[-1]["end_lap"] if stints else 0
    return {
        "stints": stints,
        "total_laps": total_laps,
        "laps_per_tank": laps_per_tank,
        "laps_per_stint": laps_per_stint,
        "fuel_per_lap": round(global_fpl, 3),
        "total_stints": len(stints),
        "pit_stops": max(len(stints) - 1, 0),
    }


def stint_for_lap(stints: list, lap: int) -> dict | None:
    for s in stints:
        if s["start_lap"] <= lap <= s["end_lap"]:
            return s
    return stints[-1] if stints else None
