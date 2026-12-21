"""The SimHub plugin is the driver app's code written again in C#. Both have to give the same answers.

Needs the .NET SDK and SimHub on this PC; skipped without them.
"""
import hashlib
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from helper import simhub
from helper.app import VERSION
from helper.cloud import _plain
from helper.derive import Frame, Tracker
from helper.sender import Sender
from helper.sim import frame_from
from test_sender import DATA, PLAN, Clock, FakeCloud

ROOT = Path(__file__).parents[2]
SIMHUB = Path(r"C:\Program Files (x86)\SimHub")
if not shutil.which("dotnet") or not (SIMHUB / "SimHub.Plugins.dll").exists():
    pytest.skip("no .NET SDK or SimHub on this PC", allow_module_level=True)


def build(project, *more):
    done = subprocess.run(["dotnet", "build", str(ROOT / "simhub" / project), "-c", "Release", "-v", "q", "-nologo", *more], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


@pytest.fixture(scope="module")
def plugin():
    build("tests")
    def run(*args):
        done = subprocess.run([str(ROOT / "simhub/tests/bin/Release/net48/PluginTests.exe"), *map(str, args)], capture_output=True, text=True, timeout=110)
        assert done.returncode == 0, done.stderr
    return run


@pytest.fixture
def play(plugin, tmp_path):
    def run(**work):
        ask, answer = tmp_path / "ask.json", tmp_path / "answer.json"
        ask.write_text(json.dumps(work), encoding="utf-8")
        plugin("play", ask, answer)
        return json.loads(answer.read_text(encoding="utf-8"))
    return run


def same(a, b, where=""):
    if isinstance(a, dict) and isinstance(b, dict):
        assert a.keys() == b.keys(), where
        for k in a: same(a[k], b[k], f"{where}.{k}")
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        assert len(a) == len(b), where
        for i, (x, y) in enumerate(zip(a, b)): same(x, y, f"{where}[{i}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert a is not None and b is not None and abs(a - b) < 1e-6, f"{where}: {a} / {b}"
    else:
        assert a == b and isinstance(a, bool) == isinstance(b, bool), f"{where}: {a} / {b}"


def a_drive(rng, frames=220):
    """A made-up run with stops, driver changes, missing values and jumps."""
    f = {**DATA["start"], "lap": rng.choice([0, 1, 1, 20, 34, 36]), "on_pit_road": rng.random() < 0.4, "fuel_l": rng.uniform(5, 100)}
    use = rng.uniform(2, 4)
    for _ in range(frames):
        step = rng.uniform(0.05, 0.4)
        if f["on_pit_road"]:
            if rng.random() < 0.4 and f["fuel_l"] is not None: f["fuel_l"] = min(100, f["fuel_l"] + rng.uniform(0, 60))
            if rng.random() < 0.2: f["driver"] = rng.choice(["Ann", "Ben Example2", "Cat"])
            if rng.random() < 0.4: f["on_pit_road"] = False
        else:
            f["lap_pct"] += step
            f["fuel_l"] = max(0, (f["fuel_l"] if f["fuel_l"] is not None else 50) - use * step * rng.uniform(0.9, 1.1))
            if f["lap_pct"] >= 1: f["lap_pct"] -= 1; f["lap"] += 1 if rng.random() < 0.97 else 3
            elif rng.random() < 0.3: f["last_lap_s"] = rng.uniform(100, 112)
            if f["fuel_l"] < 8 or rng.random() < 0.02: f["on_pit_road"] = True
            if rng.random() < 0.01: f["fuel_l"] = None
        f["race_s"] = (f["race_s"] or 0) + step * 105
        f["left_s"] = None if rng.random() < 0.02 else max(0, 9000 - f["race_s"])
        if rng.random() < 0.005: f = {**f, "run": rng.choice(["1-2", "1-3"]), "lap": rng.choice([1, f["lap"]])}
        yield dict(f)


def test_stints_laps_and_fuel(play):
    runs, wanted = [], []
    for case in DATA["cases"]:
        plan, state, frames = case.get("plan") or DATA["plan"], dict(DATA["start"]), []
        for change in case["frames"]: state.update(change); frames.append(dict(state))
        runs.append({"plan": plan, "previous": case.get("previous"), "frames": frames})
    for seed in range(300):
        rng = random.Random(seed)
        plan = rng.choice([DATA["plan"], {}, {"car": {"fuelPerLapL": -1, "reserveLaps": None}, "drivers": [{"name": None}]}, {**DATA["plan"], "stints": []}])
        previous = rng.choice([None, {"run": "1-2", "stintN": rng.choice([1, 2]), "stintLap": rng.choice([1, 30]), "stintS": 5, "stintFuelL": rng.choice([None, 98]),
                                      "lap": rng.choice([1, 20, 33]), "driver": rng.choice(["Ann", "Cat"]), "fuelL": rng.choice([None, 12])}])
        runs.append({"plan": plan, "previous": previous, "frames": list(a_drive(rng))})
    for r in runs:
        tracker = Tracker(r["plan"], r["previous"])
        wanted.append([dict(zip(("record", "laps"), tracker.update(Frame(**f)))) for f in r["frames"]])
    same(wanted, play(tracker=runs)["tracker"])


def test_simhub_values(play):
    asks, rng = [], random.Random(1)
    for seed in range(150):
        plan = {**DATA["plan"], "name": rng.choice(["Daytona 24", None]), "units": rng.choice(["L", "gal"])}
        tracker = Tracker(plan)
        for f in a_drive(rng, 12): record, _ = tracker.update(Frame(**f))
        if record["fuelL"] is not None: record["fuelL"] += 0.001        # an exact half may round either way
        record.update(demo=rng.random() < 0.2, state=rng.choice([record["state"], "out"]))
        asks.append({"record": rng.choice([record, record, record, None]), "plan": rng.choice([plan, plan, {}]), "age": rng.choice([-3, 0, 2, 9.9, 10.5, 59, 61, None])})
    wanted = [simhub.values(a["record"], a["plan"], a["age"]) for a in asks]
    for v in wanted: v["FuelVsPlanText"] = v["FuelVsPlanText"].replace("-0.0 ", "+0.0 ").replace("-0.00 ", "+0.00 ")      # Python shows a minus on zero
    same(wanted, play(values=asks)["values"])


def test_box_advice(play):
    box = DATA["box"]
    asks = [{"record": {**box["start"], **c["record"]}, "row": box["row"] if c["planned"] else None, "more": c["more"]} for c in box["cases"]]
    assert [(a["lap"], a["why"]) for a in play(box=asks)["box"]] == [(c["lap"], c["why"]) for c in box["cases"]]


def a_script(rng):
    """Two or three PCs getting in and out while the internet comes and goes."""
    def fresh(i):
        return {**DATA["start"], "driver": ["Ann", "Ben", "Cat"][i], "in_car": rng.random() < 0.6,
                **rng.choice([{}, {}, {}, {"run": "0-0", "session": "Offline Testing", "left_s": None}, {"run": "55-2", "left_s": 2700}])}
    pcs = [fresh(i) for i in range(rng.choice([2, 3]))]
    now, seconds = [dict(p) for p in pcs], []
    for _ in range(rng.choice([60, 400])):
        second = {"set": [], "step": rng.sample(range(len(pcs)), rng.choice([len(pcs), len(pcs), len(pcs) - 1]))}
        if rng.random() < 0.03: second["offline"] = rng.random() < 0.5
        if rng.random() < 0.02: second["plan"] = rng.choice([PLAN, {**PLAN, "stints": []}, {**PLAN, "car": {**PLAN["car"], "fuelPerLapL": 5}}])
        for i, f in enumerate(now):
            f["fuel_l"] = max(0, f["fuel_l"] - 0.1); f["lap_pct"] += 0.04
            if f["lap_pct"] >= 1: f["lap_pct"] -= 1; f["lap"] += 1
            if rng.random() < 0.03: f["in_car"] = not f["in_car"]
            change = {"pc": i, "frame": None if rng.random() < 0.01 else dict(f), "broken": rng.random() < 0.01}
            second["set"].append(change)
        seconds.append(second)
    return {"plan": PLAN, "pcs": pcs, "seconds": seconds}


class PC:
    def __init__(self, state): self.state, self.broken = state, False
    def read(self):
        if self.broken: raise ValueError
        return None if self.state is None else Frame(**self.state)


def in_python(script):
    cloud, clock, seen = FakeCloud(), Clock(), []
    cloud.clock, cloud.saved_plan, cloud.runs = clock, script["plan"], []
    send_lap = cloud.send_lap
    cloud.send_lap = lambda id, run, row: (send_lap(id, run, row), cloud.runs.append(f"{run} {row['lap']}"))
    sims = [PC(p) for p in script["pcs"]]
    senders = [Sender(s, cloud, "p", about={"sender": f"pc{i}"}, clock=clock) for i, s in enumerate(sims)]
    for second in script["seconds"]:
        cloud.offline = second.get("offline", cloud.offline)
        cloud.saved_plan = second.get("plan", cloud.saved_plan)
        for c in second["set"]: sims[c["pc"]].state, sims[c["pc"]].broken = c["frame"], c["broken"]
        line = []
        for i in second["step"]:
            s = senders[i].step()
            line.append([s.sim == "on", s.car == "in", s.cloud, s.text, senders[i].current is not None])
        seen.append({"pcs": line, "record": cloud.records.get("p"), "sends": cloud.sends, "laps": list(cloud.runs)})
        clock.now += 1
    return seen


def test_who_speaks_for_the_car(play):
    scripts = [a_script(random.Random(seed)) for seed in range(60)]
    wanted = [in_python(s) for s in scripts]
    said = {pc[3] for run in wanted for second in run for pc in second["pcs"]}
    assert len(said) >= 5, said         # the scripts reach every message
    same(wanted, play(sender=scripts)["sender"])


def test_database_values(play):
    value = {"mapValue": {"fields": {"a": {"integerValue": "1790000000000"}, "b": {"doubleValue": 2.5}, "c": {"nullValue": None}, "d": {"stringValue": "2026-01-24T18:40:00Z"},
                                     "e": {"booleanValue": True}, "f": {"arrayValue": {"values": [{"mapValue": {}}]}}, "g": {"arrayValue": {}}}}}
    same([_plain(value)], play(plain=[value])["plain"])


def test_web_requests(plugin, tmp_path):
    plugin("cloud", tmp_path / "answer.json")
    got = json.loads((tmp_path / "answer.json").read_text(encoding="utf-8"))
    db, docs = "https://opmo-pit-wall-default-rtdb.firebaseio.com", "https://firestore.googleapis.com/v1/projects/opmo-pit-wall/databases/(default)/documents/endurance_plans"
    now = '{".sv":"timestamp"}'
    claim, again = ('{"sender":"me","lap":4,"since":%s,"at":%s}' % (since, now) for since in (now, "1790000000123"))
    fields = "?pageSize=300&mask.fieldPaths=name&mask.fieldPaths=startUtc&mask.fieldPaths=archived&mask.fieldPaths=carName"
    live = f"{db}/live/p1.json ?auth=T2"
    assert [a.strip() for a in got["asked"][2:4] + got["asked"][5:-1]] == [
        f"GET {db}/live/p%2F1.json ?auth=T1", f"GET {db}/live/p1.json ?auth=T1", f"GET {live}", f"GET {live}", f"GET {live}",
        f"PUT {live}  {claim}", f"GET {live}", f"PUT {live}  {claim}", f"GET {live}", f"PUT {live}  {again}", f"PUT {live}  {again}",
        f'PUT {db}/laps/p1/1-2/l7.json ?auth=T2  {{"lap":7,"at":{now}}}',
        f"GET {docs} {fields} Bearer T2", f"GET {docs} {fields}&pageToken=N Bearer T2", f"GET {docs}/p1  Bearer T2", f"GET {live}"]
    assert '"password":"right"' in got["asked"][1] and got["asked"][4].endswith("grant_type=refresh_token&refresh_token=R1")
    assert got["answers"] == ["BadPassword: That password isn't right.", "R1", "nothing", {"lap": 3}, "Offline: Can't reach the team database", "Offline: The team database answered 503",
                              1790000000123, got["answers"][7], 1790000000123, got["answers"][9], "sent", ["new", "old"], {"raceMinutes": 1440}, got["answers"][13]]
    assert [got["answers"][i].split(":")[0] for i in (7, 9, 13)] == ["NotCurrent", "NotCurrent", "SignedOut"]
    assert "LEAKED" not in str(got["answers"])


def test_a_real_recording(plugin, tmp_path):
    """SimHub's own iRacing reader against the driver app's, on a file iRacing wrote."""
    files = sorted(Path.home().glob("Documents/iRacing/telemetry/dallarap217*.ibt"), key=lambda p: p.stat().st_mtime)
    if not files:
        pytest.skip("no recording on this PC")
    import irsdk
    import yaml
    every = 600
    plugin("recording", files[-1], tmp_path / "answer.json", every)
    got = json.loads((tmp_path / "answer.json").read_text(encoding="utf-8"))
    raw = files[-1].read_bytes()
    size, at = (int.from_bytes(raw[i:i + 4], "little") for i in (16, 20))
    info = yaml.safe_load(raw[at:at + size].split(b"\0")[0].decode("utf-8" if b"Encoding: UTF8" in raw[at:at + 256] else "cp1252"))
    ibt = irsdk.IBT()
    ibt.open(str(files[-1]))
    try:
        wanted = [vars(frame_from(lambda n: ibt.get(i, n) if n in ibt.var_headers_names else None, info)) for i in range(0, len(got) * every, every)]
    finally:
        ibt.close()
    assert len(got) > 20 and any(f["in_car"] for f in got) and got[0]["driver"] and got[0]["tire"]
    same(wanted, got)


# ---- updating ------------------------------------------------------------------------------------
def release(version, tag="live-v", name="OpMoPitWall.SimHub.dll", **more):
    return {"tag_name": tag + version, "assets": [{"name": name, "browser_download_url": "https://x", "digest": "sha256:" + "a" * 64}], **more}


def test_picks_the_newest_plugin_only(play):
    feed = [release("9.0.0", tag="v"), release("0.9.0"), release("0.10.0"), release("0.11.0", draft=True), release("0.12.0", prerelease=True), release("0.13.0", name="OpMoPitWall.exe")]
    no_digest = release("0.14.0"); del no_digest["assets"][0]["digest"]
    asks = [{"feed": feed, "current": "0.4.0"}, {"feed": feed, "current": "0.10.0"}, {"feed": [no_digest], "current": "0.4.0"}, {"feed": [], "current": "0.4.0"}]
    assert play(newest=asks)["newest"] == ["0.10.0", None, None, None]


def test_a_plugin_in_use_is_replaced(plugin, tmp_path):
    simhub_folder = tmp_path / "simhub"; simhub_folder.mkdir()
    def made(version):
        build("plugin", f"-p:Version={version}", "-o", str(tmp_path / version), f"-p:IntermediateOutputPath={tmp_path / version}/obj/")
        return tmp_path / version / "OpMoPitWall.SimHub.dll"
    old, new, newer = made("0.0.1"), made("0.0.2"), made("0.0.3")
    file = simhub_folder / old.name
    shutil.copy(old, file)
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    installs = [{"version": "0.0.2", "data": str(new), "sha": "0" * 64}, {"version": "0.0.9", "data": str(new), "sha": sha(new)},
                {"version": "0.0.2", "data": str(new), "sha": sha(new)}, {"version": "0.0.3", "data": str(newer), "sha": sha(newer)}]
    (tmp_path / "ask.json").write_text(json.dumps({"installs": installs}), encoding="utf-8")
    plugin("install", file, tmp_path / "answer.json", tmp_path / "ask.json")
    assert json.loads((tmp_path / "answer.json").read_text(encoding="utf-8")) == [
        "0.0.1", "The new version didn't download properly", "The new version isn't what its release says", "0.0.2", "0.0.3", True, True, True, True]
    assert file.read_bytes() == newer.read_bytes() and not file.with_name(file.name + ".new").exists()


def test_app_and_plugin_carry_the_same_version():
    assert f"<Version>{VERSION}</Version>" in (ROOT / "simhub/plugin/OpMoPitWall.SimHub.csproj").read_text(encoding="utf-8")
