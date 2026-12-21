import os
import time
import tkinter as tk

import pytest
from PIL import ImageGrab

from helper import settings
from helper.app import App
from helper.cloud import BadPassword

SHOT = os.environ.get("PITWALL_SHOT")


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "FOLDER", tmp_path)
    return tmp_path


def test_saved_login_is_not_readable_and_comes_back(folder):
    settings.save({"login": "MY-SECRET-LOGIN", "plan": "abc"})
    assert b"MY-SECRET-LOGIN" not in (folder / "settings.json").read_bytes()
    assert settings.load() == {"login": "MY-SECRET-LOGIN", "plan": "abc"}


def test_damaged_settings_start_fresh(folder):
    (folder / "settings.json").write_text("{oops")
    assert settings.load() == {"login": "", "plan": ""}
    (folder / "settings.json").write_text('{"login": "bm90IHJlYWw=", "plan": "abc"}')
    assert settings.load() == {"login": "", "plan": "abc"}


# ---- the window itself, with a pretend database -------------------------------------
class FakeCloud:
    refresh_token = "LOGIN"
    def __init__(self): self.record, self.sent = None, 0
    def sign_in(self, password):
        if password != "right": raise BadPassword("That password isn't right.")
    def resume(self, login): return login == "LOGIN"
    def plans(self): return [{"id": "p1", "name": "Daytona 24", "carName": "Car 64"}, {"id": "p2", "name": "Sebring 12"}]
    def plan(self, _id):
        stints = [{"n": 1, "driverId": "a", "startLap": 1, "endLap": 34, "startS": 0, "fuelL": 98}, {"n": 2, "driverId": "b", "startLap": 35, "endLap": 68, "startS": 3615, "fuelL": 98}]
        return {"raceMinutes": 120, "car": {"lapTimeS": 105, "fuelPerLapL": 2.8, "tankL": 100, "pitLossS": 45, "reserveLaps": 1},
                "drivers": [{"id": "a", "name": "Ann"}, {"id": "b", "name": "Ben"}], "stints": stints}
    def live(self, _id): return self.record
    def server_now(self): return time.time() * 1000
    def send(self, _id, record, since=None): self.record = {**record, "at": time.time() * 1000}; self.sent += 1; return since or 1
    def send_lap(self, *a): pass


@pytest.fixture
def window():
    for attempt in range(5):        # Python 3.14 on Windows now and then can't find its own Tcl files when a process opens several windows
        try:
            root = tk.Tk()
            break
        except tk.TclError:
            if attempt == 4: raise
            time.sleep(0.2)
    yield root
    root.destroy()


def until(root, check, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        if check(): return
        time.sleep(0.02)
    raise AssertionError("waited too long")


def test_sign_in_demo_and_stop(window, folder):
    cloud = FakeCloud()
    app = App(window, cloud=cloud)
    app.password.insert(0, "wrong"); app.do_sign_in()
    until(window, lambda: "isn't right" in app.message["text"])
    app.password.delete(0, "end"); app.password.insert(0, "right"); app.do_sign_in()
    until(window, lambda: app.race.get() == "Daytona 24 - Car 64")
    app.race.current(1); app.start(demo=True)
    until(window, lambda: cloud.sent >= 1 and "sending" in app.rows["You"]["text"])
    assert cloud.record["demo"] is True and cloud.record["sender"] == app.sender_id
    if SHOT: window.update(); ImageGrab.grab(bbox=(window.winfo_rootx() - 8, window.winfo_rooty() - 32, window.winfo_rootx() + window.winfo_width() + 8, window.winfo_rooty() + window.winfo_height() + 8)).save(SHOT)
    app.toggle()
    until(window, lambda: cloud.record["state"] == "out")
    assert settings.load() == {"login": "LOGIN", "plan": "p2"}


def test_saved_login_skips_the_password_and_remembers_the_race(window):
    settings.save({"login": "LOGIN", "plan": "p2"})
    app = App(window, cloud=FakeCloud())
    until(window, lambda: app.race.get() == "Sebring 12")


def test_a_demo_never_covers_a_real_drive(window):
    settings.save({"login": "LOGIN", "plan": "p1"})
    cloud = FakeCloud()
    cloud.record = {"demo": False, "state": "driving", "at": time.time() * 1000}
    app = App(window, cloud=cloud)
    until(window, lambda: app.plans)
    app.start(demo=True)
    until(window, lambda: "driving in this race" in app.message["text"])
    assert cloud.sent == 0


def test_a_plan_without_stints_says_what_to_do(window):
    settings.save({"login": "LOGIN", "plan": "p1"})
    cloud = FakeCloud(); good = cloud.plan
    cloud.plan = lambda i: {k: v for k, v in good(i).items() if k != "stints"}
    app = App(window, cloud=cloud)
    until(window, lambda: app.plans)
    app.start(demo=True)
    until(window, lambda: "Open this race on the website" in app.message["text"])
