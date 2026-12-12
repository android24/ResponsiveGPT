"""Check native batch terminal state against the per-slot trace, usage ledger and stop."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
from status import FOLDER, ROOT
from pathlib import Path

HERE=Path(__file__).resolve().parent
def read(p):
    return json.loads(p.read_bytes())
def digest(p):
    return sha256(p.read_bytes()).hexdigest()
def check(ok):
    if not ok:
        raise ValueError("terminal evidence mismatch")

plan=FOLDER/"development-plan.json"
batch=read(FOLDER/"batch-status.json")
rows=read(HERE/"terminal.json")["rows"]
check(digest(plan)==batch["plan_sha256"]==read(FOLDER/"authorization.json")["plan_sha256"])
check(batch["pending"]==0 and [r["status"] for r in batch["runs"]]==["FAILED"]+["NOT_STARTED_BATCH_STOP"]*4)
check([s["slot_id"] for s in read(plan)["slots"]]==[r["slot"] for r in rows])
first=FOLDER/"runs"/rows[0]["slot"]
check(all(not (FOLDER/"runs"/r["slot"]).exists() for r in rows[1:]))
summary=read(first/"summary.json")
check(summary["source_frames"]==rows[0]["frames"]==385 and summary["status"]=="unresolved_request_stop"
      and summary["frozen_state_checks"]==0 and not summary["technical_complete"])
check(read(first/"worker_state.json")["status"]=="stopped")
cost=batch["runs"][0]["cost"]
with closing(sqlite3.connect((first/"requests.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
    unknown=db.execute("SELECT attempt_id,reservation,context FROM attempts WHERE state='unknown'").fetchall()
    check(len(unknown)==cost["unresolved_requests"]==1)
    aid,reservation,context=unknown[0]
    check(reservation==cost["reserved_tokens"]-cost["local_embedding_reserved_tokens"]==19724 and context=="reactive")
    check(db.execute("SELECT count(*) FROM attempts").fetchone()[0]==cost["attempts"]==201)
events=[r for r in map(json.loads,(first/"g6-connection-fast.jsonl").read_text().splitlines()) if r.get("attempt_id")==aid]
check([(r["phase"],r["event"]) for r in events]==[("sdk_send","started"),("dns","started"),("dns","completed"),
                                                   ("tcp","started"),("tcp","failed")])
failure=read(first/"g6-transport-errors.jsonl")
check(failure["attempt_id"]==aid and "ConnectTimeout" in failure["exception_classes"])
review=dict(status="FAILED_TERMINAL_NO_RETRY",plan_sha256=digest(plan),wall_seconds=batch["wall_elapsed_s"],
            complete_pairs=0,declared_pairs=4,first_slot=rows[0],unresolved_attempt=aid,
            dns_ms=events[2]["duration_ns"]/1e6,tcp_ms=events[4]["duration_ns"]/1e6,
            ledger=cost,source_observations="No TLS start or HTTP result for this attempt; final charge unknown.")
with (HERE/"review.json").open("x") as f:
    json.dump(review,f,indent=2)
    f.write("\n")
