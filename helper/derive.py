"""Stint tracking and every worked-out live value. No sim, no network.

tests/cases/live.json is the contract: the SimHub plugin has to meet the same cases.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import median

REFUEL_L = 0.5          # a stop that adds less than this isn't a refuel


@dataclass
class Frame:
    in_car: bool
    run: str
    session: str
    race_s: float | None
    left_s: float | None
    lap: int
    lap_pct: float
    last_lap_s: float | None
    fuel_l: float | None
    on_pit_road: bool
    driver: str
    pos: int | None = None
    inc: int | None = None
    tire: str | None = None
    wet: int | None = None


def _r(value, places):
    return None if value is None else round(value, places)


def same_person(sim_name: str, plan_name: str) -> bool:
    """iRacing says "Ben Example2"; the plan may just say "Ben"."""
    sim, plan = ({w.strip("0123456789") for w in n.lower().split()} - {""} for n in (sim_name, plan_name))
    return bool(sim and plan) and (sim <= plan or plan <= sim)


class Tracker:
    """Feed it frames in order. `plan` may be swapped for a newer one at any time."""

    def __init__(self, plan: dict, previous: dict | None = None):
        self.plan = plan
        self._previous = previous
        self._run = None

    # ---- stint -------------------------------------------------------------
    def _begin(self, f: Frame):
        prev = self._previous if self._previous and self._previous.get("run") == f.run else None
        self._previous = None
        self._run, self._last = f.run, None
        self._burns, self._line_fuel, self._lap_pitted, self._pending = [], None, f.on_pit_road, None
        self._pit_fuel = f.fuel_l
        self._driver = f.driver
        self._lap_times = []
        self._unsure = False            # a stop may have been missed, so the plan decides the stint number at pit exit
        if prev and (f.lap < (prev.get("stintLap") or 1) or (f.lap <= 1 and prev.get("stintN") == 1)):
            prev = None                 # another run with the same number, or a change of driver on the grid
        if prev and f.lap - (prev.get("lap") or f.lap) > self._stint_laps(prev.get("stintN")) / 2:
            prev = None                 # nobody was sending for most of a stint
        if prev:
            self._stint = [prev.get("stintN") or 1, prev.get("stintLap") or 1, prev.get("stintS"), prev.get("stintFuelL")]
            self._driver, self._pit_fuel = prev.get("driver"), prev.get("fuelL")
            if not f.on_pit_road and self._is_new_stint(f):
                self._new_stint(f)
                self._stint[3] = None        # the stop itself was missed, so the starting fuel is unknown
        elif f.lap <= 1:
            self._stint = [1, 1, 0, f.fuel_l]
        else:
            row = next((s for s in self.plan.get("stints") or [] if s["startLap"] <= f.lap <= s["endLap"]), None)
            self._unsure = f.on_pit_road
            self._stint = [row["n"], row["startLap"], row["startS"], None] if row else [1, 1, 0, None]

    def _stint_laps(self, n) -> int:
        row = next((s for s in self.plan.get("stints") or [] if s["n"] == n), None)
        return row["endLap"] - row["startLap"] + 1 if row else 1000

    def _leave_first_stop(self, f: Frame):
        """First seen in the pits: a full tank means the stint nearest this lap starts here."""
        row = min(self.plan.get("stints") or [], key=lambda s: abs(s["startLap"] - f.lap), default=None)
        if row and row["n"] > 1 and f.fuel_l is not None and f.fuel_l >= 0.8 * row["fuelL"]:
            self._stint, self._driver = [row["n"], f.lap, f.race_s, f.fuel_l], f.driver
        elif self._is_new_stint(f):
            self._new_stint(f)

    def _is_new_stint(self, f: Frame) -> bool:
        refuelled = f.fuel_l is not None and self._pit_fuel is not None and f.fuel_l >= self._pit_fuel + REFUEL_L
        return refuelled or f.driver != self._driver

    def _new_stint(self, f: Frame):
        self._stint = [self._stint[0] + 1, f.lap, f.race_s, f.fuel_l]
        self._driver = f.driver

    def _follow_pits(self, f: Frame):
        was = self._last.on_pit_road if self._last else f.on_pit_road
        if f.on_pit_road:
            self._lap_pitted = True
            if not was:
                self._pit_fuel = f.fuel_l
            elif f.fuel_l is not None and self._pit_fuel is not None:
                self._pit_fuel = min(self._pit_fuel, f.fuel_l)
        elif was:
            if f.lap <= 1 and self._stint[0] == 1:
                self._stint[3], self._driver = f.fuel_l, f.driver      # leaving for the grid, not a stop
            elif self._unsure:
                self._leave_first_stop(f)
            elif self._is_new_stint(f):
                self._new_stint(f)
            self._unsure = False

    # ---- laps ----------------------------------------------------------------
    def _follow_laps(self, f: Frame) -> list[dict]:
        done = []
        if self._pending and self._last:
            # The sim fills in the lap time just after the line, so the lap waits one frame for it.
            done.append({**self._pending, "timeS": _r(f.last_lap_s, 3)})
            if f.last_lap_s and not self._pending["pit"]:
                self._lap_times = (self._lap_times + [f.last_lap_s])[-5:]
            self._pending = None
        if self._last and f.lap > self._last.lap:
            use = self._fuel_per_lap()[0] or 0
            at_line = None if f.fuel_l is None else f.fuel_l + f.lap_pct * use
            clean = f.lap == self._last.lap + 1 and not self._lap_pitted
            if clean and at_line is not None and self._line_fuel is not None and self._line_fuel - at_line > 0.05:
                self._burns = (self._burns + [self._line_fuel - at_line])[-5:]
            self._pending = {"lap": f.lap - 1, "driver": self._last.driver, "fuelL": _r(at_line, 2),
                             "stintN": self._stint[0], "pit": self._lap_pitted}
            self._line_fuel, self._lap_pitted = at_line, f.on_pit_road
        elif not self._last and f.lap_pct < 0.02:
            self._line_fuel = f.fuel_l
        return done

    def _planned(self, key: str, driver: str) -> float | None:
        """This driver's own number, else the car's. The page stores unreadable text as -1."""
        own = next((d.get(key) for d in self.plan.get("drivers") or [] if same_person(driver, d.get("name") or "")), None)
        return next((v for v in (own, (self.plan.get("car") or {}).get(key)) if v and v > 0), None)

    def _lap_time(self, f: Frame) -> float | None:
        """Typical, so one slow lap can't hide a stop."""
        if len(self._lap_times) >= 2:
            return median(self._lap_times)
        return self._planned("lapTimeS", f.driver) or f.last_lap_s

    def _fuel_per_lap(self) -> tuple[float | None, bool]:
        if len(self._burns) >= 2:
            return median(self._burns), True
        return self._planned("fuelPerLapL", self._driver), False

    # ---- the record --------------------------------------------------------------
    def update(self, f: Frame) -> tuple[dict, list[dict]]:
        if f.run != self._run:
            self._begin(f)
        self._follow_pits(f)
        laps = self._follow_laps(f)
        self._last = f

        n, start_lap, start_s, start_fuel = self._stint
        use, measured = self._fuel_per_lap()
        planned = self._planned("fuelPerLapL", f.driver)
        laps_of_fuel = box = vs_plan = None
        to_end = False
        if f.fuel_l is not None and use:
            laps_of_fuel = f.fuel_l / use
            reserve = (self.plan.get("car") or {}).get("reserveLaps")
            reserve = 1 if reserve is None else reserve
            after_this = math.floor(laps_of_fuel - (1 - f.lap_pct) - reserve + 1e-9)
            box = f.lap + max(0, after_this)
            lap_s = self._lap_time(f)
            if f.left_s is not None and lap_s:
                last_lap = f.lap + max(0, math.ceil(f.left_s / lap_s - (1 - f.lap_pct)))
                if box >= last_lap and laps_of_fuel >= last_lap - f.lap + 1 - f.lap_pct:
                    box, to_end = None, True
        if f.fuel_l is not None and start_fuel is not None and planned:
            vs_plan = (start_fuel - f.fuel_l) - planned * (f.lap - start_lap + f.lap_pct)
        return {
            "v": 1, "run": f.run, "session": f.session, "driver": f.driver,
            "state": "pit" if f.on_pit_road else "driving",
            "raceS": _r(f.race_s, 0), "leftS": _r(f.left_s, 0), "lap": f.lap, "lastLapS": _r(f.last_lap_s, 3),
            "pos": f.pos, "inc": f.inc, "fuelL": _r(f.fuel_l, 2), "fuelPerLapL": _r(use, 2), "measured": measured,
            "lapsOfFuel": _r(laps_of_fuel, 1), "tire": f.tire, "wet": f.wet,
            "stintN": n, "stintLap": start_lap, "stintS": _r(start_s, 0), "stintFuelL": _r(start_fuel, 2),
            "fuelVsPlanL": _r(vs_plan, 1), "boxLap": box, "toEnd": to_end,
        }, laps
