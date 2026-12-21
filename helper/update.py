"""Replaces this program with the newest published driver app."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

from .cloud import Offline

FEED = "https://api.github.com/repos/OblivionsPeak/pit-wall/releases?per_page=30"
ASSET = "OpMoPitWall.exe"
log = logging.getLogger("pitwall")


def _numbers(version: str) -> tuple:
    return tuple(int(n) for n in version.split("."))


def _open(url: str):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "OpMoPitWall"}), timeout=15)


def _beside(exe, ending: str) -> Path:
    return Path(f"{exe}{ending}")


def _environment() -> dict:
    return {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}     # else the new program looks for its parts in ours


def newest(releases: list, version: str) -> tuple | None:
    """(version, address, sha256) of the newest driver app above `version`. The repo also publishes another program."""
    found = []
    for r in releases:
        tag = re.fullmatch(r"live-v(\d+\.\d+\.\d+)", r.get("tag_name") or "")
        if not tag or r.get("draft") or r.get("prerelease") or _numbers(tag[1]) <= _numbers(version):
            continue
        for a in r.get("assets") or []:
            digest = re.fullmatch(r"sha256:([0-9a-f]{64})", a.get("digest") or "")
            if a.get("name") == ASSET and digest:
                found.append((tag[1], a["browser_download_url"], digest[1]))
    return max(found, key=lambda f: _numbers(f[0]), default=None)


def fetch(version: str, exe) -> str | None:
    """Download a newer version next to this one and try it out. Returns its number, or None if this is the newest."""
    new = _beside(exe, ".new")
    try:
        with _open(FEED) as reply:
            found = newest(json.load(reply), version)
        if not found:
            return None
        number, address, digest = found
        with _open(address) as reply:
            data = reply.read()
    except (OSError, ValueError) as e:
        raise Offline("Couldn't check for a new version") from e
    if hashlib.sha256(data).hexdigest() != digest:
        raise Offline("The new version didn't download properly")
    try:
        new.write_bytes(data)
        subprocess.run([str(new), "--selftest"], env=_environment(), timeout=60, check=True)
    except BaseException:
        new.unlink(missing_ok=True)
        raise
    return number


def install(exe) -> None:
    """Swap in the fetched version and start it. Windows lets a running program be renamed, but not overwritten."""
    exe, old, new = Path(exe), _beside(exe, ".old"), _beside(exe, ".new")
    old.unlink(missing_ok=True)
    exe.rename(old)
    try:
        new.rename(exe)
        subprocess.Popen([str(exe), "--updated"], env=_environment(), close_fds=True)
    except OSError:
        exe.unlink(missing_ok=True)
        old.rename(exe)
        raise


def clean_up(exe) -> None:
    """Remove the version before this one, once it has closed."""
    for _ in range(20):
        try:
            return _beside(exe, ".old").unlink(missing_ok=True)
        except OSError:
            time.sleep(1)
    log.warning("couldn't remove the old version")
