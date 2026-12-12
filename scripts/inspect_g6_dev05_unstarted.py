"""Extract the untouched tail of the stopped DEV-05 batch. No dispatch or private inputs."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3


SOURCE = Path(__file__).resolve().parents[1] / "runs/g6_dev05_fb4efeb1_01"
PINS = {
    "development-plan.json": "fb4efeb148ba7a6627463290f26a8dfbb060b233e4473b1cf3713fc127feaed7",
    "batch-started.json": "75cf6f68f9692ca0f72da4ab847d4b346b98d1ab70a859f38d68e9d6cda6f36b",
    "batch-status.json": "79fea0d33c9a10d438f8974087c6f41eaad8224b336302d9b626189881b8e650",
}


def checked(path, name):
    member = path / name
    if member != member.resolve():
        raise ValueError("Redirected source: " + name)
    raw = member.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PINS[name]:
        raise ValueError("Changed source: " + name)
    return json.loads(raw)


def inspect(source):
    plan = checked(source, "development-plan.json")
    started = checked(source, "batch-started.json")
    status = checked(source, "batch-status.json")
    slots = plan["slots"]
    ids = [s["slot_id"] for s in slots]
    if (status["status"] != "STOPPED" or status["retry_allowed"] is not False
            or started["plan_sha256"] != status["plan_sha256"] or status["plan_sha256"] != PINS["development-plan.json"]
            or len(set(ids)) != 10 or ids != [r["slot_id"] for r in status["runs"]]
            or [r["status"] for r in status["runs"]] != ["FAILED"] + ["NOT_STARTED_BATCH_STOP"] * 9):
        raise ValueError("Unexpected batch history")
    for sid in ids[1:]:
        if any(os.path.lexists(p) for p in (source/(sid+".started.json"), source/"runs"/sid)):
            raise ValueError("Unstarted slot has execution artifacts: " + sid)
    book = source/"dev05-money.sqlite"
    if book != book.resolve():
        raise ValueError("Redirected source money book")
    with closing(sqlite3.connect(book.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        for table in ("charges", "enrollments", "sdk_roles"):
            if db.execute("SELECT DISTINCT slot FROM "+table).fetchall() != [(ids[0],)]:
                raise ValueError("Unexpected slot in " + table)
        held, reserved = db.execute(
            "SELECT COUNT(*), COALESCE(SUM(reserved),0) FROM charges WHERE actual IS NULL").fetchone()
        metered, = db.execute("SELECT SUM(actual) FROM charges").fetchone()
    failed = status["runs"][0]
    if (held, reserved, metered) != (failed["unsettled"], failed["reserved_nano_usd"], failed["metered_nano_usd"]):
        raise ValueError("Money ledger differs from terminal receipt")
    return dict(kind="dev05_untouched_slot_inventory_v1", dispatchable=False,
                source_batch=source.name, source_sha256=PINS, source_status="STOPPED",
                excluded_failed_slot=ids[0], preserved_unresolved_requests=held,
                preserved_reserved_nano_usd=reserved,
                slots=[dict(source_position=i, unit=s["unit_id"], arm=s["arm"], slot_id=s["slot_id"])
                       for i,s in enumerate(slots[1:],2)])


if __name__ == "__main__":
    print(json.dumps(inspect(SOURCE), indent=2))
