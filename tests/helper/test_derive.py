import copy
import json
from pathlib import Path

import pytest

from helper.derive import Frame, Tracker

DATA = json.loads((Path(__file__).parents[1] / "cases" / "live.json").read_text(encoding="utf-8"))


def play(frames, plan=DATA["plan"], previous=None):
    tracker, state, laps, record = Tracker(copy.deepcopy(plan), previous), dict(DATA["start"]), [], None
    for change in frames:
        state.update(change)
        record, done = tracker.update(Frame(**state))
        laps += done
    return record, laps


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["name"])
def test_case(case):
    plan = case.get("plan") or DATA["plan"]
    if case.get("plan_stints") == 3:
        plan = {**plan, "stints": plan["stints"] + [{"n": 3, "driverId": "a", "startLap": 67, "endLap": 100, "startS": 7200, "fuelL": 98}]}
    record, _ = play(case["frames"], plan=plan, previous=case.get("previous"))
    assert {k: record[k] for k in case["expect"]} == case["expect"]


def test_no_plan_numbers_still_gives_fuel():
    record, _ = play([{"fuel_l": 50}], plan={"car": {}, "drivers": []})
    assert record["fuelL"] == 50 and record["boxLap"] is None and record["stintN"] == 1


def test_laps_are_reported_once_with_the_time_that_arrives_late():
    # The sim updates the last lap time a moment after the line.
    _, laps = play([{"lap": 5, "last_lap_s": 106.0}, {"lap": 6, "lap_pct": 0.01, "fuel_l": 97, "last_lap_s": 106.0},
                    {"lap_pct": 0.04, "last_lap_s": 104.5}, {"lap_pct": 0.5}])
    assert [(l["lap"], l["timeS"], l["driver"], l["pit"]) for l in laps] == [(5, 104.5, "Ann", False)]


def test_a_lap_through_the_pits_is_marked_and_not_used_for_fuel():
    record, laps = play([{}, {"lap": 2, "fuel_l": 97}, {"on_pit_road": True}, {"lap": 3, "fuel_l": 90}, {"on_pit_road": False}, {"lap": 4, "fuel_l": 87}, {"lap_pct": 0.1}])
    assert [l["pit"] for l in laps] == [False, True, True]
    assert record["measured"] is False


def test_record_stays_small():
    record, _ = play([{"driver": "A" * 64, "lap": 800, "race_s": 86399.123456, "fuel_l": 61.23456}])
    assert len(json.dumps(record)) < 620
