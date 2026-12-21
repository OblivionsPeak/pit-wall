import json
from pathlib import Path

from helper.cloud import NotCurrent, Offline
from helper.derive import Frame
from helper.sender import Sender

DATA = json.loads((Path(__file__).parents[1] / "cases" / "live.json").read_text(encoding="utf-8"))


class Clock:
    now = 1000.0
    def __call__(self): return self.now


class FakeSim:
    def __init__(self, **state): self.state = {**DATA["start"], **state}
    def read(self): return None if self.state is None else Frame(**self.state)
    def set(self, **k): self.state.update(k)


PLAN = {**DATA["plan"], "raceMinutes": 1440}


class FakeCloud:
    """One shared database with the same rule as the real one: older drivers are refused."""
    def __init__(self): self.records, self.laps, self.offline, self.claims, self.sends, self.saved_plan = {}, [], False, 0, 0, PLAN; self.clock = None
    def server_now(self): return self.clock() * 1000
    def _check(self):
        if self.offline: raise Offline("offline")
    def live(self, id): self._check(); return self.records.get(id)
    def plan(self, id): self._check(); return self.saved_plan
    def send(self, id, record, since=None):
        self._check()
        if since is None: self.claims += 1; since = self.claims
        if since < self.records.get(id, {}).get("since", 0): raise NotCurrent("newer")
        self.records[id] = {**record, "since": since, "at": self.server_now()}; self.sends += 1
        return since
    def send_lap(self, id, run, row): self._check(); self.laps.append(row["lap"])


def setup(cloud=None, clock=None, **state):
    clock, cloud, sim = clock or Clock(), cloud or FakeCloud(), FakeSim(**state)
    cloud.clock = clock
    return Sender(sim, cloud, "p", clock=clock), sim, cloud, clock


def run(sender, clock, seconds):
    for _ in range(seconds):
        status = sender.step(); clock.now += 1
    return status


def test_nothing_is_sent_while_out_of_the_car():
    s, sim, cloud, clock = setup(in_car=False)
    status = run(s, clock, 10)
    assert cloud.sends == 0 and (status.sim, status.car) == ("on", "out")
    sim.state = None
    assert run(s, clock, 1).sim == "off"


def test_sends_every_three_seconds():
    s, sim, cloud, clock = setup()
    run(s, clock, 30)
    assert 9 <= cloud.sends <= 11


def test_driver_change_carries_the_stint_on_and_the_first_pc_stays_quiet():
    a, sim_a, cloud, clock = setup(lap=34, fuel_l=5)
    run(a, clock, 4)
    sim_a.set(on_pit_road=True); run(a, clock, 4)
    sim_a.set(in_car=False); run(a, clock, 2)
    assert cloud.records["p"]["state"] == "out"
    b, sim_b, _, _ = setup(cloud, clock, driver="Ben", lap=35, fuel_l=99, on_pit_road=True)
    run(b, clock, 4)
    sim_b.set(on_pit_road=False, race_s=3615); run(b, clock, 4)
    assert (cloud.records["p"]["driver"], cloud.records["p"]["stintN"], cloud.records["p"]["stintLap"]) == ("Ben", 2, 35)


def test_a_slow_first_pc_cannot_take_the_feed_back():
    a, sim_a, cloud, clock = setup()
    run(a, clock, 4)
    b, _, _, _ = setup(cloud, clock, driver="Ben")
    run(b, clock, 4)
    status = run(a, clock, 10)
    assert cloud.records["p"]["driver"] == "Ben" and status.cloud == "other driver"
    sim_a.set(in_car=False); run(a, clock, 2)
    assert cloud.records["p"]["driver"] == "Ben" and cloud.records["p"]["state"] != "out"
    sim_a.set(in_car=True); run(a, clock, 4)
    assert cloud.records["p"]["driver"] == "Ann"


def test_five_minutes_offline_then_every_lap_arrives_once_in_order():
    s, sim, cloud, clock = setup()
    run(s, clock, 4)
    cloud.offline = True
    for lap in (2, 3, 4):
        sim.set(lap=lap, fuel_l=100 - 3 * lap); status = run(s, clock, 100)
    assert status.cloud == "offline" and cloud.laps == []
    cloud.offline = False
    assert run(s, clock, 8).cloud == "ok"
    assert cloud.laps == [1, 2, 3]


def test_laps_still_waiting_when_the_driver_gets_out_are_sent_later():
    s, sim, cloud, clock = setup()
    run(s, clock, 4)
    cloud.offline = True
    sim.set(lap=2, fuel_l=97); run(s, clock, 5)
    sim.set(in_car=False); run(s, clock, 5)
    cloud.offline = False
    run(s, clock, 5)
    assert cloud.laps == [1]


def test_a_plan_edit_is_picked_up():
    s, sim, cloud, clock = setup(lap=10, fuel_l=50)
    run(s, clock, 5)
    cloud.saved_plan = {**PLAN, "car": {**PLAN["car"], "fuelPerLapL": 5}}
    run(s, clock, 65)
    assert cloud.records["p"]["fuelPerLapL"] == 5


def test_one_bad_pass_does_not_stop_the_next(caplog):
    s, sim, cloud, clock = setup()
    good, sim.read = sim.read, lambda: 1 / 0
    status = run(s, clock, 1)
    assert "problem" in status.text.lower()
    sim.read = good
    assert run(s, clock, 4).cloud == "ok" and cloud.sends > 0


def test_a_test_drive_cannot_take_the_feed_from_the_race():
    race, _, cloud, clock = setup()
    run(race, clock, 4)
    other, _, _, _ = setup(cloud, clock, driver="Ben", run="0-0", session="Offline Testing", left_s=None, race_s=None)
    sprint, _, _, _ = setup(cloud, clock, driver="Cat", run="55-2", left_s=2700)
    for _ in range(10):
        run(race, clock, 1)
        assert "Another session" in other.step().text and "Another session" in sprint.step().text
    assert cloud.records["p"]["driver"] == "Ann"


def test_the_race_takes_over_from_a_test_drive_or_another_race():
    for state in ({"run": "0-0", "session": "Offline Testing", "left_s": None, "race_s": None}, {"run": "55-2", "left_s": 2700}):
        other, _, cloud, clock = setup(driver="Ben", **state)
        run(other, clock, 4)
        race, _, _, _ = setup(cloud, clock)
        run(race, clock, 4)
        for _ in range(20): other.step(); race.step(); clock.now += 1
        assert cloud.records["p"]["driver"] == "Ann"


def test_between_drivers_the_stint_is_safe_from_other_sessions():
    race, sim, cloud, clock = setup(lap=20, fuel_l=50)
    run(race, clock, 4); sim.set(in_car=False); run(race, clock, 2)
    other, _, _, _ = setup(cloud, clock, driver="Ben", run="0-0", session="Offline Testing", left_s=None)
    run(other, clock, 60)
    assert cloud.records["p"]["driver"] == "Ann"


def test_a_refused_driver_still_in_the_car_comes_back_when_the_other_goes_quiet():
    a, _, cloud, clock = setup()
    run(a, clock, 4)
    b, sim_b, _, _ = setup(cloud, clock, driver="Ben")
    run(b, clock, 4); run(a, clock, 4)
    assert cloud.records["p"]["driver"] == "Ben"
    sim_b.set(in_car=False); run(b, clock, 1)
    run(a, clock, 15)
    assert cloud.records["p"]["driver"] == "Ann" and cloud.records["p"]["state"] == "driving"


def test_a_broken_plan_edit_keeps_the_last_good_plan():
    s, sim, cloud, clock = setup(lap=10, fuel_l=50)
    run(s, clock, 5)
    cloud.saved_plan = {**PLAN, "car": {**PLAN["car"], "reserveLaps": None}, "stints": []}
    run(s, clock, 65)
    assert cloud.records["p"]["boxLap"] == 25
    sent = cloud.sends
    run(s, clock, 10)
    assert cloud.sends > sent


def test_offline_message_stays_up_between_tries():
    s, sim, cloud, clock = setup()
    run(s, clock, 4); cloud.offline = True; run(s, clock, 4)
    assert all(run(s, clock, 1).text for _ in range(6))
