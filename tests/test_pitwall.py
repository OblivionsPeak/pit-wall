"""Pit Wall unit tests — stint math, plan-vs-actual reconciliation, demo sanity."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import stint
import pitwall
import telemetry

CFG = {
    "race_minutes": 120.0, "lap_time_s": 105.0, "fuel_per_lap_l": 2.8,
    "tank_l": 100.0, "pit_loss_s": 45.0, "fuel_mode": "normal", "max_continuous_hrs": 2.5,
}


def test_stint_plan_known_values():
    p = stint.plan_stints(CFG, [])
    assert p["laps_per_tank"] == 33
    assert p["total_laps"] == 68
    assert p["total_stints"] == 3
    assert p["pit_stops"] == 2
    assert p["stints"][0]["start_lap"] == 1 and p["stints"][0]["end_lap"] == 33
    assert p["stints"][0]["pit_lap"] == 33
    assert p["stints"][-1]["is_last"] is True and p["stints"][-1]["pit_lap"] is None


def test_stint_for_lap():
    p = stint.plan_stints(CFG, [])
    assert stint.stint_for_lap(p["stints"], 1)["stint_num"] == 1
    assert stint.stint_for_lap(p["stints"], 34)["stint_num"] == 2
    assert stint.stint_for_lap(p["stints"], 999)["is_last"] is True


def test_driver_rotation():
    drivers = [{"name": "A", "color": "#f00"}, {"name": "B", "color": "#0f0"}]
    p = stint.plan_stints(CFG, drivers)
    names = [s["driver_name"] for s in p["stints"]]
    assert names[0] == "A" and names[1] == "B" and names[2] == "A"


def test_build_plan_structure():
    plan = pitwall.build_plan(CFG, [], None)
    assert "stint_plan" in plan and "weather_plan" in plan
    assert plan["crossover_wetness"] is not None
    assert plan["gripset_applied"] is False


def test_gripset_overrides_weather_params():
    gs = {"tempest_params": {"crossover_wetness": 0.30, "wet_pace_penalty_s": 6.3}}
    plan = pitwall.build_plan(CFG, [], gs)
    assert plan["gripset_applied"] is True
    assert plan["weather_plan"]["params"]["crossover_wetness"] == 0.30
    # 6.3s penalty on a 105s lap -> 6.0% wet pace delta
    assert abs(plan["weather_plan"]["params"]["wet_pace_delta_pct"] - 6.0) < 0.01


def test_compute_live_fuel_overburn():
    plan = pitwall.build_plan(CFG, [], None)
    # lap 10, burned 10% more than the 2.8 L/lap plan
    fuel = 100.0 - 10 * 2.8 * 1.10
    frame = {"lap": 10, "fuel_l": fuel, "session_time_s": 1050.0,
             "track_wetness_01": 0.0, "player_tire_compound": "slick", "last_lap_s": 106.0}
    live = pitwall.compute_live(CFG, plan, frame)
    assert abs(live["fuel_delta_l"] - 2.8) < 0.01           # overburning +2.8L
    assert live["laps_of_fuel_left"] == 22
    assert live["pit_in_laps"] == 22
    assert any("Overburn" in a["text"] for a in live["alerts"])
    assert live["pace_delta_s"] == 1.0


def test_compute_live_tire_mismatch():
    plan = pitwall.build_plan(CFG, [], None)
    xover = plan["crossover_wetness"]
    wet_frame = {"lap": 5, "fuel_l": 80.0, "session_time_s": 300.0,
                 "track_wetness_01": min(0.99, xover + 0.3), "player_tire_compound": "slick"}
    live = pitwall.compute_live(CFG, plan, wet_frame)
    assert live["recommended_tire"] == "wet"
    assert live["tire_mismatch"] is True
    assert any("WET" in a["text"] for a in live["alerts"])

    dry_frame = dict(wet_frame, track_wetness_01=0.0)
    live2 = pitwall.compute_live(CFG, plan, dry_frame)
    assert live2["recommended_tire"] == "slick" and live2["tire_mismatch"] is False


def test_compute_live_pit_now_when_dry():
    plan = pitwall.build_plan(CFG, [], None)
    frame = {"lap": 32, "fuel_l": 3.0, "session_time_s": 3360.0,
             "track_wetness_01": 0.0, "player_tire_compound": "slick"}
    live = pitwall.compute_live(CFG, plan, frame)
    assert live["laps_of_fuel_left"] == 0
    assert any(a["level"] == "critical" for a in live["alerts"])


def test_demo_race_advances():
    demo = telemetry.DemoRace(CFG)
    f0 = demo.frame_at(0.0)
    f1 = demo.frame_at(600.0)     # 10 min in
    assert f1["lap"] > f0["lap"]
    assert f1["fuel_l"] < 100.0
    assert 0.0 <= f1["track_wetness_01"] <= 1.0
    # rain band around 40-60 min should raise wetness
    f_wet = demo.frame_at(50 * 60.0)
    assert f_wet["track_wetness_01"] > 0.3
