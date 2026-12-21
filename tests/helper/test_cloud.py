import json
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from helper.cloud import BadPassword, Cloud, NotCurrent, Offline


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def setup(self): super().setup(); self.server.connections += 1
    def log_message(self, *a): pass

    def _go(self):
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size).decode()
        self.server.seen.append((self.command, self.path, body, self.headers.get("Authorization")))
        status, reply = self.server.answer(self.command, self.path, body)
        data = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        if self.server.hang_up: self.close_connection = True       # without saying so, as real servers do when idle
    do_GET = do_PUT = do_POST = _go


@pytest.fixture
def server():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    s.seen, s.tokens, s.db, s.connections, s.hang_up = [], 0, {}, 0, False

    def answer(method, path, body):
        if path.startswith("/auth"):
            ok = json.loads(body)["password"] == "right"
            return (200, {"idToken": "SECRET0", "refreshToken": "REFRESH", "expiresIn": "3600"}) if ok else (400, {"error": {"message": "INVALID_LOGIN_CREDENTIALS"}})
        if path.startswith("/token"):
            s.tokens += 1
            return 200, {"id_token": f"SECRET{s.tokens}", "refresh_token": "REFRESH", "expires_in": "3600"}
        return s.data(method, path, body)

    def data(method, path, body):
        key = path.split(".json")[0]
        if method == "PUT":
            s.db[key] = json.loads(body)
            return 200, s.db[key]
        record = s.db.get(key)
        return 200, {**record, "since": 1234} if record and isinstance(record.get("since"), dict) else record
    s.answer, s.data = answer, data
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()


@pytest.fixture
def cloud(server):
    base = f"http://127.0.0.1:{server.server_port}"
    return Cloud({"key": "K", "email": "e", "auth": f"{base}/auth", "token": f"{base}/token", "firestore": f"{base}/fs", "db": f"{base}/db"}, timeout=1)


def test_wrong_password(cloud):
    with pytest.raises(BadPassword):
        cloud.sign_in("nope")


def test_claim_then_keep_the_same_start(cloud, server):
    cloud.sign_in("right")
    since = cloud.send("p", {"lap": 1})
    assert since == 1234
    assert server.db["/db/live/p"] == {"lap": 1, "since": {".sv": "timestamp"}, "at": {".sv": "timestamp"}}
    cloud.send("p", {"lap": 2}, since)
    assert server.db["/db/live/p"]["since"] == 1234


def test_laps_go_under_their_run(cloud, server):
    cloud.sign_in("right")
    cloud.send_lap("p", "81-2", {"lap": 5, "timeS": 104.5})
    assert server.db["/db/laps/p/81-2/l5"]["timeS"] == 104.5


def test_expired_login_is_renewed_once_and_retried(cloud, server):
    cloud.sign_in("right")
    good = server.data
    server.data = lambda m, p, b: (401, {"error": "Auth token is expired"}) if "SECRET0" in p else good(m, p, b)
    assert cloud.live("p") is None
    assert server.tokens == 1


def test_refused_means_someone_newer_is_in(cloud, server):
    cloud.sign_in("right")
    server.data = lambda *a: (401, {"error": "Permission denied"})
    with pytest.raises(NotCurrent):
        cloud.send("p", {"lap": 1}, 5)


def test_unreachable_is_offline_and_never_shows_the_login(cloud, server):
    cloud.sign_in("right")
    server.data = lambda *a: (503, {"error": "x"})
    for call in (lambda: cloud.live("p"), lambda: cloud.plans(), lambda: cloud.send("p", {}, 1)):
        with pytest.raises(Offline) as e:
            call()
        shown = "".join(traceback.format_exception(e.value))
        assert "SECRET" not in shown
    cloud.config["db"] = "http://127.0.0.1:9/db"
    with pytest.raises(Offline):
        cloud.live("p")


def test_resume_with_a_saved_login(cloud, server):
    assert cloud.resume("REFRESH") is True
    assert cloud.refresh_token == "REFRESH"


def test_a_saved_login_that_no_longer_works(cloud, server):
    server.answer = lambda *a: (400, {"error": {"message": "TOKEN_EXPIRED"}})
    assert cloud.resume("OLD") is False


def test_plans_become_plain_values(cloud, server):
    cloud.sign_in("right")
    doc = {"name": "x/endurance_plans/abc", "fields": {
        "name": {"stringValue": "Daytona"}, "startUtc": {"integerValue": "5"}, "archived": {"booleanValue": False}, "replan": {"nullValue": None},
        "car": {"mapValue": {"fields": {"fuelPerLapL": {"doubleValue": 2.8}}}}, "stints": {"arrayValue": {"values": [{"mapValue": {"fields": {"n": {"integerValue": "1"}}}}]}}, "locks": {"mapValue": {}}, "forecast": {"arrayValue": {}}}}
    old = {"name": "x/endurance_plans/old", "fields": {"name": {"stringValue": "Old"}, "archived": {"booleanValue": True}}}
    server.data = lambda m, p, b: (200, doc) if "/abc" in p else (200, {"documents": [doc, old]})
    assert [(p["id"], p["name"], p["startUtc"]) for p in cloud.plans()] == [("abc", "Daytona", 5)]      # archived ones are left out
    assert cloud.plan("abc") == {"name": "Daytona", "startUtc": 5, "archived": False, "replan": None, "car": {"fuelPerLapL": 2.8}, "stints": [{"n": 1}], "locks": {}, "forecast": []}
    assert server.seen[-1][3] == "Bearer SECRET0"


def test_one_connection_is_reused_and_reopened_when_dropped(cloud, server):
    cloud.sign_in("right")
    for lap in range(10): cloud.send("p", {"lap": lap}, 5)
    assert server.connections == 1
    server.hang_up = True; cloud.send("p", {"lap": 11}, 5); time.sleep(0.1)
    cloud.send("p", {"lap": 12}, 5)
    assert server.db["/db/live/p"]["lap"] == 12


def test_two_claims_at_once_leave_one_owner(cloud, server):
    cloud.sign_in("right")
    good = server.data
    def raced(m, p, b):
        if m == "GET": return 200, {"sender": "other", "since": 99}
        return good(m, p, b)
    server.data = raced
    with pytest.raises(NotCurrent):
        cloud.send("p", {"sender": "me", "lap": 1})


def test_server_clock_comes_from_the_server(cloud, server):
    cloud.sign_in("right")
    assert abs(cloud.server_now() - time.time() * 1000) < 2500
