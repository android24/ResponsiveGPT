"""Durable local replacements; serialize completely before touching the target."""

import json
import os
from pathlib import Path
import tempfile


def sync_directory(path):
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_bytes(path, data, *, fault=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fault = fault or (lambda stage: None)
    fault("before_write")
    fd, name = tempfile.mkstemp(
        prefix="." + path.name + ".", suffix=".pending", dir=path.parent
    )
    try:
        with os.fdopen(fd, "wb") as out:
            middle = len(data) // 2
            out.write(data[:middle])
            fault("during_write")
            out.write(data[middle:])
            out.flush()
            os.fsync(out.fileno())
        fault("before_replace")
        os.replace(name, path)
        sync_directory(path.parent)
        fault("after_replace")
    finally:
        if os.path.exists(name):
            os.unlink(name)


def atomic_json(path, value, *, fault=None):
    data = (
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False
        ).encode("utf-8")
        + b"\n"
    )
    atomic_bytes(path, data, fault=fault)


def append_json_record(path, value):
    data = json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n"
    with open(path, "a", encoding="utf-8") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
