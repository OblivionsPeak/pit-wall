import http.server
import json
import threading
from pathlib import Path

import pytest

from helper.cloud import Offline
from helper.simhub import Link, Refused, SimHub, box_advice, values

BOX = json.loads((Path(__file__).parents[1] / "cases" / "live.json").read_text(encoding="utf-8"))["box"]
PLAN = {"name": "Daytona 24", "units": "L", "drivers": [{"id": "a", "name": "Ann"}, {"id": "b", "name": ""}],
        "stints": [{"n": 1, "driverId": "a", "startLap": 1, "endLap": 34}, {"n": 2, "driverId": "b", "startLap": 35, "endLap": 66}]}
RECORD = {"session": "Race", "driver": "Ann Example2", "state": "driving", "lap": 10, "leftS": 51730, "fuelL": 50, "fuelPerLapL": 2.8, "measured": True,
          "lapsOfFuel": 17.9, "stintN": 1, "stintLap": 1, "fuelVsPlanL": 1.24, "boxLap": 25, "toEnd": False, "demo": False, "at": 1_000_000}


@pytest.mark.parametrize("case", BOX["cases"], ids=json.dumps)
def test_box_rule_matches_the_website(case):
    assert box_advice({**BOX["start"], **case["record"]}, BOX["row"] if case["planned"] else None, case["more"]) == (case["lap"], case["why"])


def test_values_of_a_live_car():
    v = values(RECORD, PLAN, 1.2)
    assert (v["State"], v["Live"], v["BoxLap"], v["LapsToBox"], v["BoxNow"]) == ("live", True, 25, 15, False)
    assert (v["StatusText"], v["BoxText"], v["FuelText"], v["FuelVsPlanText"], v["TimeLeftText"]) == ("Ann Example2", "Box lap 25", "50.0 L", "+1.2 L", "14:22:10")
    assert v["NextText"] == "Next: Driver 2, laps 35-66" and v["PlannedDriverMismatch"] is False
    assert values({**RECORD, "lap": 25}, PLAN, 1)["BoxText"] == "BOX THIS LAP"
    assert values({**RECORD, "driver": "Cat"}, PLAN, 1)["PlannedDriverMismatch"] is True
    assert values(RECORD, {**PLAN, "units": "gal"}, 1)["FuelText"] == "13.21 gal"


def test_old_data_says_so_and_then_goes():
    assert values(RECORD, PLAN, 11)["StatusText"] == "Ann Example2, 11 s old" and values(RECORD, PLAN, 11)["Live"] is False
    assert values({**RECORD, "state": "out"}, PLAN, 5)["State"] == "out"
    for gone in (values(RECORD, PLAN, 61), values(None, PLAN, None), values(None, {}, None)):
        assert gone["State"] == "none" and gone["Fuel"] is None and gone["BoxText"] == "" and gone["StatusText"] == "No live data"


def test_names_never_change_and_fit_simhubs_rules():
    full, empty = values(RECORD, PLAN, 1), values(None, {}, None)
    assert list(full) == list(empty) and all(n.isalpha() and n.isascii() for n in full)
    for name in full:           # SimHub fixes a value's type the first time
        assert None in (full[name], empty[name]) or type(full[name]) is type(empty[name]), name


def test_practice_and_no_plan_do_not_crash():
    assert values({**RECORD, "session": "Practice"}, PLAN, 1)["NextText"] == ""
    assert values({**RECORD, "boxLap": None}, {}, 1)["BoxText"] == "Box lap -"


class FakeSimHub:
    def __init__(self): self.up, self.seen = True, []
    def post(self, message, ending=""): self.seen.append((ending, message.get("values"))) if self.up else None; return self.up
    def close(self): pass


class FakeCloud:
    def __init__(self): self.reads, self.down = 0, False
    def plan(self, _id): return PLAN
    def server_now(self): return 1_002_000
    def live(self, _id):
        if self.down: raise Offline("x")
        self.reads += 1; return RECORD


class FakeSender: current, plan = None, PLAN


@pytest.fixture
def link():
    now = [100.0]
    made = Link(FakeCloud(), "p", FakeSender(), FakeSimHub(), clock=lambda: now[0])
    made.now = now
    return made


def steps(link, n):
    for _ in range(n): link.step(); link.now[0] += 1


def test_a_teammates_car_is_read_every_few_seconds(link):
    steps(link, 10)
    assert link.cloud.reads == 2 and link.simhub.seen[-1][1]["Driver"] == "Ann Example2"


def test_our_own_car_needs_no_database(link):
    link.cloud.down = True
    link.sender.current = ({**RECORD, "driver": "Me", "at": None}, 100.0)
    link.step()
    assert link.cloud.reads == 0 and link.simhub.seen[-1][1]["StatusText"] == "Me"


def test_without_simhub_the_database_is_left_alone_until_it_starts(link):
    link.simhub.up = False
    steps(link, 20)
    assert link.cloud.reads == 0 and not link.connected
    link.simhub.up = True
    steps(link, 6)
    assert link.connected and link.simhub.seen[-1][1]["Lap"] == 10


def test_the_real_connection(monkeypatch):
    got = []
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a): pass
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); got.append((self.path, body))
            bad = body.get("app") == "bad"
            out = b'{"error":"no"}' if bad else b""
            self.send_response(400 if bad else 200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    hub = SimHub(); monkeypatch.setattr(hub, "_port", lambda: server.server_port)
    assert hub.post({"app": "a", "values": {}}) and got == [("/api/ExternalProperties", {"app": "a", "values": {}})]
    with pytest.raises(Refused): hub.post({"app": "bad"})
    hub.close(); server.shutdown(); server.server_close()
    assert hub.post({"app": "a"}) is False
