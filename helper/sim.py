"""One Frame at a time, from iRacing or from a made-up race. Reads only."""
from __future__ import annotations

import time

from .derive import Frame

UNLIMITED_S = 604800        # iRacing's "no time limit"


def _number(value, kind=float):
    try:
        return kind(value)
    except (TypeError, ValueError):
        return None


def frame_from(get, info: dict) -> Frame:
    """`get(name)` gives a telemetry value or None; `info` is the session information."""
    cars = info.get("DriverInfo") or {}
    session_num = _number(get("SessionNum"), int)
    sessions = (info.get("SessionInfo") or {}).get("Sessions") or []
    total, left = _number(get("SessionTimeTotal")), _number(get("SessionTimeRemain"))
    timed = total is not None and left is not None and 0 < total < UNLIMITED_S
    compound = _number(get("PlayerTireCompound"), int)
    tyre = next((t.get("TireCompoundType") for t in cars.get("DriverTires") or [] if t.get("TireIndex") == compound), None)
    last_lap = _number(get("LapLastLapTime"))
    return Frame(
        in_car=bool(get("IsOnTrack")),
        run=f"{(info.get('WeekendInfo') or {}).get('SubSessionID', 0)}-{session_num or 0}",
        session=next((s.get("SessionType") for s in sessions if s.get("SessionNum") == session_num), None) or "",
        race_s=total - left if timed else None,
        left_s=max(0.0, left) if timed else None,
        lap=max(0, _number(get("Lap"), int) or 0),
        lap_pct=min(1.0, max(0.0, _number(get("LapDistPct")) or 0.0)),
        last_lap_s=last_lap if last_lap and last_lap > 0 else None,
        fuel_l=_number(get("FuelLevel")),
        on_pit_road=bool(get("OnPitRoad")),
        driver=next((str(d.get("UserName") or "") for d in cars.get("Drivers") or [] if d.get("CarIdx") == get("PlayerCarIdx")), ""),
        pos=_number(get("PlayerCarPosition"), int) or None,
        inc=_number(get("PlayerCarTeamIncidentCount"), int),
        tire=None if tyre is None else "wet" if "wet" in str(tyre).lower() else "dry",
        wet=_number(get("TrackWetness"), int),
    )


class Sim:
    def __init__(self):
        import irsdk
        self._ir = irsdk.IRSDK()
        self._next_try = 0.0

    def read(self) -> Frame | None:
        """None = iRacing isn't running."""
        ir = self._ir
        if not (ir.is_initialized and ir.is_connected):
            if time.monotonic() < self._next_try:
                return None
            self._next_try = time.monotonic() + 5
            if ir.is_initialized:
                ir.shutdown()
            if not (ir.startup() and ir.is_connected):
                return None
        ir.freeze_var_buffer_latest()
        try:
            return frame_from(lambda name: ir[name], {k: ir[k] or {} for k in ("WeekendInfo", "SessionInfo", "DriverInfo")})
        finally:
            ir.unfreeze_var_buffer_latest()


class DemoSim:
    """Plays the plan itself, starting shortly before the first stop."""

    def __init__(self, plan: dict, clock=time.monotonic):
        self._plan, self._clock, self._start = plan, clock, clock()
        first = plan["stints"][0]
        lap_s = plan["car"]["lapTimeS"]
        self._from = max(0.0, first["startS"] + (first["endLap"] - first["startLap"] + 1) * lap_s - 90)

    def read(self) -> Frame:
        plan, car = self._plan, self._plan["car"]
        lap_s, use = car["lapTimeS"], car["fuelPerLapL"] * 1.02
        race_s = self._from + self._clock() - self._start
        names = {d["id"]: d["name"] for d in plan["drivers"]}
        stints = plan["stints"]
        i = max(k for k, s in enumerate(stints) if s["startS"] <= race_s)
        stint, laps = stints[i], (race_s - stints[i]["startS"]) / lap_s
        count = stint["endLap"] - stint["startLap"] + 1
        in_pits = laps >= count and i + 1 < len(stints)
        fuel = stint["fuelL"] - min(laps, count) * use
        if in_pits:
            stop = (laps - count) * lap_s / max(1, car["pitLossS"])      # 0..1 through the stop
            following = stints[i + 1]
            fuel += (following["fuelL"] - fuel) * min(1, stop * 1.25)
            stint, laps = (following, 0.0) if stop > 0.5 else (stint, count - 0.001)
        length = plan["raceMinutes"] * 60
        return Frame(
            in_car=True, run="demo", session="Race", race_s=race_s, left_s=max(0.0, length - race_s),
            lap=stint["startLap"] + int(laps), lap_pct=laps % 1, last_lap_s=lap_s + 0.4, fuel_l=max(0.0, fuel), on_pit_road=in_pits,
            driver=names.get(stint["driverId"]) or "Demo driver", pos=3, inc=2, tire="dry", wet=1)
