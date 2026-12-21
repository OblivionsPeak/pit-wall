"""Shows the team's live car in SimHub, as External.OpMoPitWall.* values, on any PC with Start pressed.

SimHub's side is documented in its own folder: PluginSdk/ExternalPropertiesProvider/README.md
"""
from __future__ import annotations

import http.client
import json
import logging
import math
import time
import winreg

from .cloud import Offline, SignedOut
from .derive import same_person

APP = "OpMoPitWall"
READ_EVERY_S = 5            # the car's record, on PCs that aren't in the car
PLAN_EVERY_S = 60
RETRY_S = 5
OLD_S, GONE_S = 10, 60      # the website uses the same two numbers
L_PER_GAL = 3.785411784
WHY = {"fuel": "Fuel decides", "plan": "As planned", "driver": "Only to change drivers", "finish": "Fuel lasts to the finish", "unknown": "Not enough data yet"}
log = logging.getLogger("pitwall")


class Refused(Exception): pass


def box_advice(record: dict, row: dict | None, more: bool) -> tuple[int | None, str]:
    """The lap to box at the end of, and why. Same rule as boxAdvice() on the website."""
    box = record.get("boxLap")
    planned = row["endLap"] if more and row and record.get("session") == "Race" and row["endLap"] >= record["lap"] else None
    if planned is not None and record.get("toEnd"):
        return planned, "driver"
    if planned is not None and (box is None or planned <= box):
        return planned, "plan"
    if box is not None:
        return box, "fuel"
    return None, "finish" if record.get("toEnd") else "unknown"


def _name(plan: dict, driver_id) -> str:
    for i, d in enumerate(plan.get("drivers") or []):
        if d.get("id") == driver_id:
            return (d.get("name") or "").strip() or f"Driver {i + 1}"
    return "Needs a driver"


def _clock(s) -> str:
    return "" if s is None else f"{int(s) // 3600}:{int(s) // 60 % 60:02}:{int(s) % 60:02}"


def values(record: dict | None, plan: dict, age_s: float | None) -> dict:
    """Everything SimHub gets. Always the same names; None and "" mean not known."""
    age_s = None if age_s is None else max(0.0, age_s)
    if not record or age_s is None or age_s > GONE_S:
        state, record = "none", {}
    elif record.get("state") == "out":
        state = "out"
    else:
        state = "old" if age_s > OLD_S else "live"

    gallons = plan.get("units") == "gal"
    unit, places = ("gal", 2) if gallons else ("L", 1)
    def fuel(key, digits=places):
        v = record.get(key)
        return None if v is None else round(v / L_PER_GAL if gallons else v, digits)

    stints = plan.get("stints") or []
    racing = record.get("session") == "Race"
    at = next((i for i, s in enumerate(stints) if racing and s["n"] == record.get("stintN")), None)
    row = None if at is None else stints[at]
    following = stints[at + 1] if at is not None and at + 1 < len(stints) else None
    lap, why = box_advice(record, row, following is not None) if record else (None, "unknown")
    now = lap is not None and lap == record.get("lap")
    driver = record.get("driver") or ("Unknown driver" if record else "")
    status = {"none": "No live data", "out": f"{driver} got out", "old": f"{driver}, {math.floor(age_s or 0)} s old",
              "live": f"{driver}, in the pits" if record.get("state") == "pit" else driver}[state]
    over = fuel("fuelVsPlanL")
    return {
        "State": state, "Live": state == "live", "Demo": bool(record.get("demo")), "AgeSeconds": None if age_s is None else round(age_s),
        "Race": plan.get("name") or "", "Session": record.get("session") or "", "Driver": driver, "InPits": record.get("state") == "pit",
        "Lap": record.get("lap"), "Position": record.get("pos"), "Incidents": record.get("inc"), "LastLapSeconds": record.get("lastLapS"),
        "TimeLeftSeconds": record.get("leftS"), "Tire": record.get("tire") or "",
        "FuelUnit": unit, "Fuel": fuel("fuelL"), "FuelPerLap": fuel("fuelPerLapL", 2), "FuelMeasured": bool(record.get("measured")),
        "LapsOfFuel": record.get("lapsOfFuel"), "FuelVsPlan": over,
        "Stint": record.get("stintN"), "StintStartLap": record.get("stintLap"), "StintPlannedEndLap": row and row["endLap"],
        "PlannedDriverMismatch": bool(row and row.get("driverId") and driver and record.get("state") != "pit" and not same_person(driver, _name(plan, row["driverId"]))),
        "BoxLap": lap, "LapsToBox": None if lap is None else lap - record["lap"], "BoxNow": now, "BoxReason": why if record else "",
        "NextDriver": _name(plan, following["driverId"]) if following else "",
        "NextStintStartLap": following and following["startLap"], "NextStintEndLap": following and following["endLap"],
        # Ready to show as they are
        "StatusText": ("DEMO  " if record.get("demo") else "") + status,
        "TimeLeftText": _clock(record.get("leftS")),
        "BoxText": "" if not record else "BOX THIS LAP" if now else f"Box lap {lap}" if lap is not None else "No more stops" if why == "finish" else "Box lap -",
        "BoxReasonText": WHY[why] if record else "",
        "FuelText": "-" if fuel("fuelL") is None else f"{fuel('fuelL'):.{places}f} {unit}",
        "LapsOfFuelText": "-" if record.get("lapsOfFuel") is None else f"{record['lapsOfFuel']:.1f} laps",
        "FuelVsPlanText": "-" if over is None else f"{over:+.{places}f} {unit}",
        "NextText": f"Next: {_name(plan, following['driverId'])}, laps {following['startLap']}-{following['endLap']}" if following else "",
    }


class SimHub:
    """The connection. One post a second keeps it open; SimHub blanks the values 5 s after the last one."""

    def __init__(self):
        self._line = None

    def _port(self) -> int:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\SimHub") as key:
                return int(winreg.QueryValueEx(key, "HttpPort")[0])
        except (OSError, ValueError):
            return 8888

    def post(self, message: dict, ending: str = "") -> bool:
        """False = SimHub isn't running."""
        try:
            self._line = self._line or http.client.HTTPConnection("127.0.0.1", self._port(), timeout=2)
            self._line.request("POST", "/api/ExternalProperties" + ending, json.dumps(message), {"Content-Type": "application/json"})
            reply = self._line.getresponse()
            text = reply.read(2000).decode("utf-8", "replace")
        except (OSError, http.client.HTTPException):
            self.close()
            return False
        if reply.status != 200:
            raise Refused(f"{reply.status} {text}")
        return True

    def close(self):
        if self._line:
            self._line.close()
        self._line = None


class Link:
    """step() once a second. Never disturbs the Sender: it has its own thread and swallows its own problems."""

    def __init__(self, cloud, plan_id: str, sender, simhub=None, clock=time.monotonic):
        self.cloud, self.plan_id, self.sender, self.clock = cloud, plan_id, sender, clock
        self.simhub = simhub or SimHub()
        self.connected = False
        self._plan, self._record = {}, None
        self._next_plan = self._next_read = self._next_try = 0.0

    def step(self):
        now = self.clock()
        if now < self._next_try:
            return
        if not self.connected and not self._post({}):      # don't use the database for a SimHub that isn't there
            self._next_try = now + RETRY_S
            return
        self._refresh(now)
        record, age_s = self._latest()
        if not self._post(values(record, self._plan, age_s)):
            self._next_try = now + RETRY_S

    def _post(self, shown: dict) -> bool:
        self.connected = self.simhub.post({"app": APP, "values": shown})
        return self.connected

    def _refresh(self, now):
        try:
            if self.sender.current:         # it already keeps the plan up to date
                self._plan = self.sender.plan or self._plan
                return
            if now >= self._next_plan:
                self._next_plan = now + PLAN_EVERY_S
                self._plan = self.cloud.plan(self.plan_id)
            if now >= self._next_read:
                self._next_read = now + READ_EVERY_S
                self._record = self.cloud.live(self.plan_id)
        except (Offline, SignedOut):
            pass            # the values show their age

    def _latest(self):
        mine = self.sender.current
        if mine:            # straight from this PC's sim: fresher, and works without internet
            record, at = mine
            return record, self.clock() - at
        if not self._record:
            return None, None
        return self._record, (self.cloud.server_now() - (self._record.get("at") or 0)) / 1000

    def run(self, stop):
        while not stop.wait(1):
            try:
                self.step()
            except Exception:
                log.exception("SimHub link failed")
                self.connected, self._next_try = False, self.clock() + 30
        try:
            if self.connected:
                self.simhub.post({"app": APP}, "/Disconnect")
        except Refused:
            pass
        self.simhub.close()
        self.connected = False
