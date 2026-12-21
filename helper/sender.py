"""Decides when this PC speaks for the car. One step() a second."""
from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass

from .cloud import NotCurrent, Offline, SignedOut
from .derive import Tracker

SEND_EVERY_S = 3
PLAN_EVERY_S = 60
CHECK_EVERY_S = 10          # how often a quiet PC looks whether the car is free again
QUIET_MS = 15_000           # the database rules use the same number
KEEP_MS = 300_000           # a race's last record is safe from other sessions this long
log = logging.getLogger("pitwall")


@dataclass
class Status:
    sim: str = "off"        # off | on
    car: str = "out"        # out | in
    cloud: str = "ok"       # ok | offline | other driver | signed out
    text: str = ""


def _fit(session, race_s, left_s, plan) -> int:
    """2 = a race as long as the planned one, 1 = some other race, 0 = not a race."""
    if session != "Race":
        return 0
    length = ((race_s or 0) + (left_s or 0)) / 60
    planned = plan.get("raceMinutes") or 0
    return 2 if planned and abs(length - planned) <= planned * 0.05 else 1


class Sender:
    def __init__(self, sim, cloud, plan_id: str, demo: bool = False, about: dict | None = None, clock=time.monotonic):
        self.sim, self.cloud, self.plan_id, self.demo, self.clock = sim, cloud, plan_id, demo, clock
        self.about = about or {}
        self.status = Status()
        self.sent_at = None
        self.current = None             # (record, clock time) while our driver is the one in the car
        self._plan, self._plan_at = None, None
        self._tracker, self._record, self._since = None, None, None
        self._silent = False            # someone newer is in the car: stay quiet until our driver gets in again
        self._next_send = self._next_check = 0.0
        self._laps = deque()

    @property
    def plan(self):
        return self._plan

    def step(self) -> Status:
        try:
            self._step()
        except SignedOut:
            self.status = Status(self.status.sim, self.status.car, "signed out", "Sign in again")
        except Offline as e:
            self._next_send = self.clock() + SEND_EVERY_S
            self.status = Status(self.status.sim, self.status.car, "offline", str(e))
        except Exception:               # a race must not end the program
            log.exception("step failed")
            self.status = Status(self.status.sim, self.status.car, self.status.cloud, "Small problem, trying again")
        return self.status

    def _step(self):
        frame = self.sim.read()
        self.status = Status("on" if frame else "off", "in" if frame and frame.in_car else "out", self.status.cloud,
                             self.status.text if self.status.cloud == "offline" else "")
        if self.status.car == "out":
            return self._got_out()
        now = self.clock()
        due = now >= self._next_send
        if self._tracker is None:
            if not due:
                return
            # The last record carries the stint on from the driver before, or from before a restart.
            self._plan, self._plan_at = self.cloud.plan(self.plan_id), now
            live = self.cloud.live(self.plan_id)
            self._tracker = Tracker(self._plan, live)
            self._silent = not self._may_take(frame, live, getting_in=True)
            self._next_check = now + CHECK_EVERY_S
        elif now - self._plan_at >= PLAN_EVERY_S:
            self._refresh_plan(now)
        record, laps = self._tracker.update(frame)
        self._record = {**record, **self.about, "demo": self.demo}
        self._laps.extend((record["run"], row) for row in laps)
        if self._silent and now >= self._next_check:
            self._next_check = now + CHECK_EVERY_S
            self._silent, self._since = not self._may_take(frame, self.cloud.live(self.plan_id)), None
        if self._silent:
            self.current = None
            self.status.cloud, self.status.text = "other driver", self._why
            return
        self.current = self._record, now
        if not due:
            return
        self._next_send = now + SEND_EVERY_S
        try:
            self._since = self.cloud.send(self.plan_id, self._record, self._since)
        except NotCurrent:
            self._silent, self._why, self.current = True, "Another driver is sending", None
            self._next_check = now + CHECK_EVERY_S
            self.status.cloud, self.status.text = "other driver", self._why
            return
        self.sent_at, self.status.cloud, self.status.text = now, "ok", ""
        self._send_laps()

    def _may_take(self, frame, live, getting_in=False) -> bool:
        """May this PC speak for the car, given what the database holds now?"""
        self._why = "Another driver is sending"
        if not live:
            return True
        age = self.cloud.server_now() - (live.get("at") or 0)
        if bool(live.get("demo")) != self.demo:
            return not self.demo or age > KEEP_MS
        if str(live.get("run")).split("-")[0] == frame.run.split("-")[0]:
            # Same event: only one of us can really be in the car, and that's whoever got in last.
            return getting_in or live.get("state") == "out" or age > QUIET_MS
        self._why = "Another session is live for this race"
        theirs = _fit(live.get("session"), live.get("raceS"), live.get("leftS"), self._plan)
        if _fit(frame.session, frame.race_s, frame.left_s, self._plan) > theirs:
            return True
        return age > (KEEP_MS if theirs else QUIET_MS) or (not theirs and (getting_in or live.get("state") == "out"))

    def _send_laps(self):
        while self._laps:
            run, row = self._laps[0]
            self.cloud.send_lap(self.plan_id, run, row)
            self._laps.popleft()

    def _refresh_plan(self, now):
        """Keeps the last good plan while someone is half way through an edit, or the internet is down."""
        self._plan_at = now
        try:
            plan = self.cloud.plan(self.plan_id)
        except Offline:
            return
        if plan.get("stints"):
            self._plan = self._tracker.plan = plan

    def _got_out(self):
        self.current = None
        if self._record and not self._silent and self._since is not None:
            try:
                self.cloud.send(self.plan_id, {**self._record, "state": "out"}, self._since)
            except (NotCurrent, Offline):
                pass            # the page shows the data's age either way
        if self._tracker:
            self._tracker = self._record = self._since = None
            self._silent = False
            self._next_send = 0.0
        elif self._laps and self.clock() >= self._next_send:
            self._send_laps()           # left over from when the internet was down

    def run(self, stop):
        while not stop.wait(1):
            self.step()
        self._got_out()
