from pathlib import Path

import pytest

from helper.derive import Tracker
from helper.sim import DemoSim, frame_from

VALUES = {"IsOnTrack": True, "SessionNum": 2, "SessionTimeTotal": 86400.0, "SessionTimeRemain": 86000.0, "Lap": 12, "LapDistPct": 0.25,
          "LapLastLapTime": 105.2, "FuelLevel": 61.2, "OnPitRoad": False, "PlayerCarIdx": 7, "PlayerCarPosition": 3,
          "PlayerCarTeamIncidentCount": 4, "PlayerTireCompound": 1, "TrackWetness": 5}
INFO = {"WeekendInfo": {"SubSessionID": 81234567},
        "SessionInfo": {"Sessions": [{"SessionNum": 0, "SessionType": "Practice"}, {"SessionNum": 2, "SessionType": "Race"}]},
        "DriverInfo": {"Drivers": [{"CarIdx": 3, "UserName": "Someone"}, {"CarIdx": 7, "UserName": "Ann Example"}],
                       "DriverTires": [{"TireIndex": 0, "TireCompoundType": "Hard"}, {"TireIndex": 1, "TireCompoundType": "Wet"}]}}


def frame(values=None, info=INFO):
    return frame_from({**VALUES, **(values or {})}.get, info)


def test_everything_maps():
    f = frame()
    assert (f.in_car, f.run, f.session, f.race_s, f.left_s) == (True, "81234567-2", "Race", 400.0, 86000.0)
    assert (f.lap, f.lap_pct, f.last_lap_s, f.fuel_l, f.on_pit_road) == (12, 0.25, 105.2, 61.2, False)
    assert (f.driver, f.pos, f.inc, f.tire, f.wet) == ("Ann Example", 3, 4, "wet", 5)
    assert frame({"PlayerTireCompound": 0}).tire == "dry"


def test_unlimited_session_has_no_clock():
    f = frame({"SessionTimeTotal": 604800.0, "SessionTimeRemain": 604800.0})
    assert f.race_s is None and f.left_s is None


def test_missing_information_is_blank_not_a_crash():
    f = frame_from(lambda name: None, {})
    assert (f.in_car, f.lap, f.lap_pct, f.fuel_l, f.tire, f.driver, f.session) == (False, 0, 0.0, None, None, "", "")
    assert frame({"LapLastLapTime": -1.0, "PlayerCarPosition": 0}).last_lap_s is None


def test_empty_names_in_the_session_information():
    """iRacing sends Initials: "" for many drivers; pyirsdk before 1.3.8 crashed on it every second."""
    import mmap
    import irsdk
    text = b'---\nWeekendInfo:\n SubSessionID: 1\n\nDriverInfo:\n Drivers:\n - CarIdx: 7\n   UserName: Ann Example\n   AbbrevName: ""\n   Initials: ""\n\n...\n'
    with mmap.mmap(-1, 1024) as memory:
        memory[112:112 + len(text)] = text
        for at, value in ((0, 2), (4, 1), (12, 1), (16, len(text)), (20, 112), (32, 1)):
            memory[at:at + 4] = value.to_bytes(4, "little")
        ir = irsdk.IRSDK()
        ir._shared_mem, ir._header, ir.is_initialized = memory, irsdk.Header(memory), True
        assert frame(info={"DriverInfo": ir["DriverInfo"]}).driver == "Ann Example"
        ir._shared_mem = ir._header = None


def test_demo_runs_through_a_stop_and_a_driver_change():
    stints = [{"n": 1, "driverId": "a", "startLap": 1, "endLap": 34, "startS": 0, "fuelL": 98},
              {"n": 2, "driverId": "b", "startLap": 35, "endLap": 68, "startS": 3615, "fuelL": 98}]
    plan = {"raceMinutes": 120, "car": {"lapTimeS": 105, "fuelPerLapL": 2.8, "tankL": 100, "pitLossS": 45, "reserveLaps": 1},
            "drivers": [{"id": "a", "name": "Ann"}, {"id": "b", "name": "Ben"}], "stints": stints}
    now = [0.0]
    sim, tracker, seen = DemoSim(plan, clock=lambda: now[0]), Tracker(plan), []
    for _ in range(400):
        record, _laps = tracker.update(sim.read())
        seen.append((record["stintN"], record["driver"], record["state"]))
        now[0] += 1
    assert list(dict.fromkeys(seen)) == [(1, "Ann", "driving"), (1, "Ann", "pit"), (1, "Ben", "pit"), (2, "Ben", "driving")]
    assert record["stintLap"] == 35 and record["run"] == "demo"


def test_replaying_a_real_recording():
    files = sorted(Path.home().glob("Documents/iRacing/telemetry/dallarap217*.ibt"), key=lambda p: p.stat().st_mtime)
    if not files:
        pytest.skip("no recording on this PC")
    import irsdk
    ibt = irsdk.IBT()
    ibt.open(str(files[-1]))
    try:
        total = len(ibt.get_all("Lap"))
        columns = {n: ibt.get_all(n) for n in VALUES if n in ibt.var_headers_names}
        tracker, laps = Tracker({"car": {"fuelPerLapL": 3, "reserveLaps": 1}}), []
        for i in range(0, total, 60):
            record, done = tracker.update(frame_from(lambda n: columns[n][i] if n in columns else None, INFO))
            laps += done
    finally:
        ibt.close()
    numbers = [l["lap"] for l in laps]
    assert numbers == list(range(numbers[0], numbers[0] + len(numbers)))
    if record["measured"]:
        assert 2 < record["fuelPerLapL"] < 5
    print(files[-1].name, len(laps), "laps", record["fuelPerLapL"], "L per lap, box", record["boxLap"])
