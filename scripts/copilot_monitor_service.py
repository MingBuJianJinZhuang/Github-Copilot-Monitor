"""Run Uvicorn and record the identity of the actual Windows venv worker."""

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import sys

import uvicorn


def creation_filetime() -> int:
    created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
    if not ctypes.windll.kernel32.GetProcessTimes(
        wintypes.HANDLE(-1),
        ctypes.byref(created),
        ctypes.byref(exited),
        ctypes.byref(kernel),
        ctypes.byref(user),
    ):
        raise ctypes.WinError()
    return (created.dwHighDateTime << 32) | created.dwLowDateTime


def main(launch_id: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{32}", launch_id):
        raise ValueError("Invalid service launch ID.")
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "backend"))
    marker = root / "logs" / "copilot-api-owner.json"
    marker.parent.mkdir(exist_ok=True)
    identity = json.dumps({
        "pid": os.getpid(),
        "created": str(creation_filetime()),
        "launch_id": launch_id,
    })
    temp = marker.with_name(f".copilot-api-owner-{launch_id}.tmp")
    try:
        temp.write_text(identity, encoding="utf-8")
        temp.replace(marker)
    finally:
        temp.unlink(missing_ok=True)
    try:
        uvicorn.run("api_server.main:app", host="127.0.0.1", port=8000)
    finally:
        # A newer worker may already own the marker.
        try:
            if marker.read_text(encoding="utf-8") == identity:
                marker.unlink()
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    main(sys.argv[1])
