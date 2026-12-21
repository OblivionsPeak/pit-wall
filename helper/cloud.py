"""The team's Firebase project over plain HTTPS.

Firebase takes the login for live data in the web address, so addresses must never reach a log or an error.
"""
from __future__ import annotations

import http.client
import json
import threading
import time
import urllib.parse
from email.utils import parsedate_to_datetime

CONFIG = {
    "key": "AIzaSyCijIR9SbNI23H6cnuK8GLFtEFNviCp-_U",       # public by design, like the one on the website
    "email": "pitwall@opmo.invalid",
    "auth": "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
    "token": "https://securetoken.googleapis.com/v1/token",
    "firestore": "https://firestore.googleapis.com/v1/projects/opmo-pit-wall/databases/(default)/documents",
    "db": "https://opmo-pit-wall-default-rtdb.firebaseio.com",
}
NOW = {".sv": "timestamp"}


class BadPassword(Exception): pass
class SignedOut(Exception): pass
class Offline(Exception): pass
class NotCurrent(Exception): pass


class _Refused(Exception):
    def __init__(self, status, text):
        super().__init__(status)
        self.status, self.text = status, text


def _plain(value: dict):
    kind, inner = next(iter(value.items()))
    if kind == "mapValue":
        return {k: _plain(v) for k, v in (inner.get("fields") or {}).items()}
    if kind == "arrayValue":
        return [_plain(v) for v in inner.get("values") or []]
    return int(inner) if kind == "integerValue" else inner


class Cloud:
    def __init__(self, config: dict = CONFIG, timeout: float = 5):
        self.config, self.timeout = dict(config), timeout
        self.refresh_token = ""
        self._id, self._expires = "", 0.0
        self._lines = threading.local()         # open connections, one set per thread
        self._server_ahead_ms = 0.0

    # ---- plumbing --------------------------------------------------------------
    def _call(self, method, url, body=None, headers=None, form=False):
        data = None if body is None else (urllib.parse.urlencode(body) if form else json.dumps(body)).encode()
        kind = "application/x-www-form-urlencoded" if form else "application/json"
        where = urllib.parse.urlsplit(url)
        path = where.path + (f"?{where.query}" if where.query else "")
        failure = Offline("Can't reach the team database")
        try:
            status, text = self._exchange(where, method, path, data, {"Content-Type": kind, **(headers or {})})
            if status == 200:
                return json.loads(text or "null")
            failure = _Refused(status, text) if status in (400, 401, 403, 404) else Offline(f"The team database answered {status}")
        except (OSError, ValueError, http.client.HTTPException):
            pass
        raise failure           # outside the except block, so the address isn't carried along

    def _exchange(self, where, method, path, data, headers):
        """Keeps the connection open: a new one for every send would use up a third of the free daily allowance."""
        lines = self._lines.__dict__
        line = lines.pop(where.netloc, None)
        for reused in ([True, False] if line else [False]):
            if not reused:
                line = (http.client.HTTPSConnection if where.scheme == "https" else http.client.HTTPConnection)(where.netloc, timeout=self.timeout)
            try:
                line.request(method, path, data, headers)
                reply = line.getresponse()
                text = reply.read().decode("utf-8", "replace")
            except (OSError, http.client.HTTPException) as e:
                line.close()
                if reused and not isinstance(e, TimeoutError):
                    continue            # the server hung up while it was idle
                raise
            if reply.getheader("Date"):
                self._server_ahead_ms = parsedate_to_datetime(reply.getheader("Date")).timestamp() * 1000 - time.time() * 1000
            lines[where.netloc] = line
            return reply.status, text

    def server_now(self) -> float:
        """Milliseconds, by the server's clock."""
        return time.time() * 1000 + self._server_ahead_ms

    def _signed_in(self, reply, id_key, refresh_key, expires_key):
        self._id, self.refresh_token = reply[id_key], reply[refresh_key]
        self._expires = time.monotonic() + int(reply[expires_key]) - 600

    def sign_in(self, password: str):
        try:
            reply = self._call("POST", f"{self.config['auth']}?key={self.config['key']}",
                               {"email": self.config["email"], "password": password, "returnSecureToken": True})
        except _Refused:
            reply = None
        if reply is None:
            raise BadPassword("That password isn't right.")
        self._signed_in(reply, "idToken", "refreshToken", "expiresIn")

    def resume(self, refresh_token: str) -> bool:
        """Use a saved login. False = it no longer works."""
        try:
            reply = self._call("POST", f"{self.config['token']}?key={self.config['key']}",
                               {"grant_type": "refresh_token", "refresh_token": refresh_token}, form=True)
        except _Refused:
            return False
        self._signed_in(reply, "id_token", "refresh_token", "expires_in")
        return True

    def _renew(self):
        if not self.resume(self.refresh_token):
            raise SignedOut("Sign in again")

    def _with_login(self, attempt):
        """attempt(token), renewing an expired login once."""
        if time.monotonic() > self._expires:
            self._renew()
        try:
            return attempt(self._id)
        except _Refused as e:
            if not (e.status == 401 and ("expired" in e.text.lower() or "UNAUTHENTICATED" in e.text)):
                raise
        self._renew()
        return attempt(self._id)

    def _db(self, method, path, body=None):
        safe = "/".join(urllib.parse.quote(str(p), safe="") for p in path)
        return self._with_login(lambda token: self._call(method, f"{self.config['db']}/{safe}.json?auth={token}", body))

    def _firestore(self, path):
        try:
            return self._with_login(lambda token: self._call("GET", self.config["firestore"] + path, headers={"Authorization": f"Bearer {token}"}))
        except _Refused as e:
            status = e.status
        raise Offline(f"Couldn't read the race plans ({status})")

    # ---- plans ---------------------------------------------------------------------
    def plans(self) -> list[dict]:
        """Every race that isn't archived, newest first."""
        found, page = [], ""
        while True:
            reply = self._firestore("/endurance_plans?pageSize=300&mask.fieldPaths=name&mask.fieldPaths=startUtc&mask.fieldPaths=archived&mask.fieldPaths=carName"
                                    + (f"&pageToken={urllib.parse.quote(page)}" if page else "")) or {}
            for doc in reply.get("documents") or []:
                found.append({"id": doc["name"].rsplit("/", 1)[1], **_plain({"mapValue": doc})})
            page = reply.get("nextPageToken")
            if not page:
                return sorted((p for p in found if not p.get("archived")), key=lambda p: p.get("startUtc") or 0, reverse=True)

    def plan(self, plan_id: str) -> dict:
        return _plain({"mapValue": self._firestore("/endurance_plans/" + urllib.parse.quote(plan_id, safe=""))})

    # ---- live data -------------------------------------------------------------------
    def live(self, plan_id: str) -> dict | None:
        try:
            return self._db("GET", ["live", plan_id])
        except _Refused:
            pass
        raise Offline("The team database refused to open. Its rules may not be published yet.")

    def send(self, plan_id: str, record: dict, since: int | None = None) -> int:
        """Without `since` this claims the car. Returns the claim to pass next time."""
        try:
            self._db("PUT", ["live", plan_id], {**record, "since": NOW if since is None else since, "at": NOW})
            if since is not None:
                return since
            stored = self._db("GET", ["live", plan_id]) or {}
            if stored.get("sender") == record.get("sender"):       # someone else may have claimed in between
                return stored["since"]
        except _Refused:
            pass
        raise NotCurrent("Another driver is in the car")

    def send_lap(self, plan_id: str, run: str, row: dict):
        try:
            self._db("PUT", ["laps", plan_id, run, f"l{row['lap']}"], {**row, "at": NOW})
            return
        except _Refused:
            pass
        raise Offline("The team database refused a lap")
