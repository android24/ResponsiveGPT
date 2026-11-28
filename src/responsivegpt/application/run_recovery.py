"""Immutable checkpoint commits and preserved recovery projections, local only."""

import hashlib
import json
from pathlib import Path
import shutil
import uuid

from ..infrastructure.atomic_io import atomic_json, atomic_bytes, sync_directory


def checkpoint_commit(path, value):
    path = Path(path)
    commits = path.parent / "checkpoint_commits"
    commits.mkdir(exist_ok=True)
    previous = sorted(commits.glob("*.json"))
    seq = int(previous[-1].name.split("_")[0]) + 1 if previous else 0
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    ).encode()
    record = {
        "sequence": seq,
        "payload": value,
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    target = commits / f"{seq:08d}_{uuid.uuid4().hex}.json"
    atomic_json(target, record)
    atomic_json(path, value)


def restore_checkpoint(path):
    path = Path(path)
    files = sorted((path.parent / "checkpoint_commits").glob("*.json"))
    if not files:
        raise ValueError(
            "Uncommitted run requires request reconciliation; original evidence preserved"
        )
    records = []
    for file in files:
        record = json.loads(file.read_text())
        data = json.dumps(
            record["payload"],
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        ).encode()
        if hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise ValueError("Checkpoint commit hash mismatch")
        if record["sequence"] != len(records):
            raise ValueError("Checkpoint commit sequence mismatch")
        records.append(record)
    # A missing/corrupt/stale pointer is reconstructable only from commits.
    try:
        current = json.loads(path.read_text())
    except (ValueError, OSError):
        current = None
    if current != records[-1]["payload"]:
        if path.exists():
            preserve_recovery_inputs(path.parent, [path.name])
        atomic_json(path, records[-1]["payload"])
    return records[-1]["payload"]


def preserve_recovery_inputs(run_dir, names):
    root = Path(run_dir)
    archive = root / "recovery" / uuid.uuid4().hex
    files = [root / name for name in names if (root / name).is_file()]
    if not files:
        return None
    archive.mkdir(parents=True)
    hashes = {}
    for file in files:
        data = file.read_bytes()
        target = archive / file.name
        atomic_bytes(target, data)
        target.chmod(0o444)
        hashes[file.name] = hashlib.sha256(data).hexdigest()
    atomic_json(
        archive / "manifest.json",
        {
            "scope": "Original bytes before recovery projection; no request ledger rollback",
            "files": hashes,
        },
    )
    (archive / "manifest.json").chmod(0o444)
    sync_directory(archive)
    return archive


def valid_jsonl_prefix(path):
    """Only a damaged final line is quarantinable; corrupt middle is fatal."""
    lines = Path(path).read_bytes().splitlines(keepends=True)
    rows = []
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            if i != len(lines) - 1:
                raise ValueError(
                    "Corrupt middle JSONL record; manual reconciliation required"
                ) from None
            break
        if not isinstance(value, dict):
            raise ValueError("JSONL record must be an object")
        rows.append(value)
    return rows


def iter_valid_jsonl_bytes(path):
    """Validate one row at a time and retain original bytes for projection."""
    with Path(path).open("rb") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                if stream.read(1):
                    raise ValueError(
                        "Corrupt middle JSONL record; manual reconciliation required"
                    ) from None
                break
            if not isinstance(value, dict):
                raise ValueError("JSONL record must be an object")
            yield line, value
