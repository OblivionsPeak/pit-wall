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
log = logging.getLogger("pitwall")


@dataclass
class Status:
    sim: str = "off"        # off | on
    car: str = "out"        # out | in
    cloud: str = "ok"       # ok | offline | other driver | signed out
    text: str = ""


class Sender:
    def __init__(self, sim, cloud, plan_id: str, demo: bool = False, about: dict | None = None, clock=time.monotonic):
        self.sim, self.cloud, self.plan_id, self.demo, self.clock = sim, cloud, plan_id, demo, clock
        self.about = about or {}
        self.status = Status()
        self.sent_at = None
        self._plan, self._plan_at = None, None
        self._tracker, self._record, self._since = None, None, None
        self._silent = False            # someone newer is in the car: stay quiet until our driver gets in again
        self._next_send = 0.0
        self._laps = deque()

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
        self.status = Status("on" if frame else "off", "in" if frame and frame.in_car else "out", self.status.cloud)
        if self.status.car == "out":
            return self._got_out()
        now = self.clock()
        due = now >= self._next_send
        if self._tracker is None:
            if not due:
                return
            # The last record carries the stint on from the driver before, or from before a restart.
            self._read_plan(now)
            self._tracker = Tracker(self._plan, self.cloud.live(self.plan_id))
        record, laps = self._tracker.update(frame)
        self._record = {**record, **self.about, "demo": self.demo}
        self._laps.extend((record["run"], row) for row in laps)
        if self._silent:
            self.status.cloud = "other driver"
            self.status.text = "Another driver is sending"
            return
        if not due:
            return
        self._next_send = now + SEND_EVERY_S
        try:
            self._since = self.cloud.send(self.plan_id, self._record, self._since)
        except NotCurrent:
            self._silent = True
            self.status.cloud = "other driver"
            return
        self.sent_at, self.status.cloud = now, "ok"
        self._send_laps()
        if now - self._plan_at >= PLAN_EVERY_S:
            self._read_plan(now)
            self._tracker.plan = self._plan

    def _send_laps(self):
        while self._laps:
            run, row = self._laps[0]
            self.cloud.send_lap(self.plan_id, run, row)
            self._laps.popleft()

    def _read_plan(self, now):
        self._plan, self._plan_at = self.cloud.plan(self.plan_id), now

    def _got_out(self):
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
