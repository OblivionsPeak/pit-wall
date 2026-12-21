import hashlib
import io
import json
import subprocess
import time
from pathlib import Path

import pytest

from helper import app as app_module, update
from helper.app import App
from helper.cloud import Offline
from test_app import FakeCloud, folder, until, window  # noqa: F401

NEW = b"the new program"


class Program(type(Path())):
    """A path that can carry the pretend feed."""


def release(version, tag="live-v", data=NEW, **more):
    asset = {"name": "OpMoPitWall.exe", "browser_download_url": f"https://x/{version}", "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
    return {"tag_name": tag + version, "assets": [asset], **more}


@pytest.fixture
def exe(tmp_path, monkeypatch):
    """A pretend program, a pretend GitHub, and a note of what was started."""
    path = Program(tmp_path / "Pit Wall (1).exe")
    path.write_bytes(b"the old program")
    path.feed, path.data, path.ran = [release("0.10.0")], NEW, []
    monkeypatch.setattr(update, "_open", lambda url: io.BytesIO(json.dumps(path.feed).encode() if url == update.FEED else path.data))
    monkeypatch.setattr(subprocess, "run", lambda a, **k: path.ran.append(a[1]))
    monkeypatch.setattr(subprocess, "Popen", lambda a, **k: path.ran.append(a[1]))
    return path


def beside(exe, ending): return exe.with_name(exe.name + ending)


def test_picks_the_newest_driver_app_only():
    feed = [release("9.0.0", tag="v"), release("0.9.0"), release("0.10.0"), release("0.11.0", draft=True), release("0.12.0", prerelease=True)]
    assert update.newest(feed, "0.2.0")[0] == "0.10.0"
    assert update.newest(feed, "0.10.0") is None
    no_digest = release("0.13.0"); del no_digest["assets"][0]["digest"]
    assert update.newest([no_digest], "0.2.0") is None


def test_fetch_then_install(exe):
    assert update.fetch("0.2.0", exe) == "0.10.0"
    assert exe.read_bytes() == b"the old program" and exe.ran == ["--selftest"]
    update.install(exe)
    assert exe.read_bytes() == NEW and exe.ran[-1] == "--updated"
    update.clean_up(exe)
    assert not beside(exe, ".old").exists() and not beside(exe, ".new").exists()


def test_a_damaged_download_is_refused(exe):
    exe.data = b"half a prog"
    with pytest.raises(Offline):
        update.fetch("0.2.0", exe)
    assert exe.ran == [] and not beside(exe, ".new").exists()


def test_a_version_that_does_not_start_is_thrown_away(exe, monkeypatch):
    def broken(*a, **k): raise subprocess.CalledProcessError(1, "x")
    monkeypatch.setattr(subprocess, "run", broken)
    with pytest.raises(subprocess.CalledProcessError):
        update.fetch("0.2.0", exe)
    assert exe.read_bytes() == b"the old program" and not beside(exe, ".new").exists()


def test_a_failed_install_puts_the_old_one_back(exe, monkeypatch):
    update.fetch("0.2.0", exe)
    def blocked(*a, **k): raise PermissionError
    monkeypatch.setattr(subprocess, "Popen", blocked)
    with pytest.raises(PermissionError):
        update.install(exe)
    assert exe.read_bytes() == b"the old program"


def test_never_updates_while_sending(window, monkeypatch):
    installed = []
    monkeypatch.setattr(app_module.update, "install", installed.append)
    app = App(window, cloud=FakeCloud())
    app.close = lambda: None
    app.password.insert(0, "right"); app.do_sign_in()
    until(window, lambda: app.plans)
    app.quiet_since -= 10
    app.start(demo=True)
    app.new_version = "0.10.0"
    until(window, lambda: app.sender)
    end = time.time() + 1
    until(window, lambda: time.time() > end)
    assert installed == []
    app.finish()
    end = time.time() + 1
    until(window, lambda: time.time() > end)
    assert installed == []              # the goodbye record goes first
    until(window, lambda: installed)
