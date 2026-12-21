"""Remembers the login (encrypted for this Windows user) and the last race."""
import base64
import ctypes
import json
import os
from ctypes import wintypes
from pathlib import Path

FOLDER = Path(os.environ.get("APPDATA", ".")) / "OpMoPitWall"


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _dpapi(function: str, data: bytes) -> bytes:
    source, result = _Blob(len(data), ctypes.create_string_buffer(data, len(data))), _Blob()
    if not getattr(ctypes.windll.crypt32, function)(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError(f"{function} failed")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def save(values: dict):
    FOLDER.mkdir(parents=True, exist_ok=True)
    login = values.get("login") or ""
    hidden = base64.b64encode(_dpapi("CryptProtectData", login.encode())).decode() if login else ""
    target = FOLDER / "settings.json"
    target.with_suffix(".tmp").write_text(json.dumps({"login": hidden, "plan": values.get("plan") or ""}), encoding="utf-8")
    target.with_suffix(".tmp").replace(target)


def load() -> dict:
    try:
        saved = json.loads((FOLDER / "settings.json").read_text(encoding="utf-8"))
        plan, hidden = str(saved.get("plan") or ""), saved.get("login") or ""
    except (OSError, ValueError, AttributeError):
        return {"login": "", "plan": ""}
    try:
        login = _dpapi("CryptUnprotectData", base64.b64decode(hidden)).decode() if hidden else ""
    except (OSError, ValueError):
        login = ""
    return {"login": login, "plan": plan}
