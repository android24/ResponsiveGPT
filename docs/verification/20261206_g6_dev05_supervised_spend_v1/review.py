"""Replay archived public/local evidence and repeat the ten ordinary-entry refusals; never dispatch."""
from datetime import datetime
import json
from pathlib import Path
import runpy
import sys
from scripts import g6_dev05_disconnected_ports as p

HERE = Path(__file__).resolve().parent
AS_OF = "2026-12-06T22:33:34+08:00"

def review():
    raw = HERE/"raw"
    def load(name):
        return json.loads((raw/name).read_bytes())
    status, r, db = map(load,("batch-status.json","unresolved-spend-review.json","ledger-extract.json"))
    [hit] = [json.loads(line) for line in (raw/"local-receiver.jsonl").read_text().splitlines()]
    [charge], [attempt], [role], [enrolled] = (db[k] for k in ("charges","attempts","roles","enrollments"))
    assert db["owner"] == [dict(run_id=r["run_id"],identity_hash=r["identity_hash"])]
    assert db["stop"] == [dict(stop="unresolved native usage")]
    assert enrolled["run_id"]==role["run"]==hit["identity_receipt"]["run_id"]==r["run_id"]
    assert enrolled["identity"]==r["identity_hash"] and role["pid"]==hit["pid"]==status["runs"][0]["process_pid"]
    assert role["role"]=="fast" and role["slot"]==charge["slot"]==p.SID
    assert attempt["state"]==attempt["usage_status"]=="unknown" and attempt["usage"] is None
    assert db["events"]==[dict(attempt_id=r["attempt_id"],state=s) for s in ("prepared","dispatch_started","unknown")]
    assert charge["logical_key"]==attempt["logical_key"] and charge["attempt"]==attempt["attempt_id"]==r["attempt_id"]
    assert all(r[k]==hit[k] for k in ("attempt_id","run_id","identity_hash","reserved_tokens","reserved_test_nano_usd",
                                       "actual_test_nano_usd","wire_sha256"))
    wire = p._samples()["fast"]
    assert p.owner.digest(p.owner.encode(wire))==r["wire_sha256"] and hit["state"]=="dispatch_started"
    limit=wire["max_completion_tokens"]
    n=sum(256+len(m["content"].encode()) for m in wire["messages"])
    assert n+limit==attempt["reservation"]==r["reserved_tokens"]==status["runs"][0]["cost"]["reserved_tokens"]
    assert n*db["rates"]["input_rate"]+limit*db["rates"]["output_rate"]==r["reserved_test_nano_usd"]==charge["reserved"]
    assert charge["actual"] is r["actual_test_nano_usd"] is None and r["can_retry"] is False
    assert r["status"]=="UNRESOLVED_RESERVATION_RETAINED" and r["dispatch_events"]==1
    assert p.owner.digest((raw/"batch-status.json").read_bytes())==r["batch_status_sha256"]
    assert [x["status"] for x in status["runs"]]==["FAILED"]+["NOT_STARTED_BATCH_STOP"]*9
    assert [x["slot_id"] for x in status["runs"]]==list(p.match.ev.public_catalog())
    missing=load("missing-journal.json")
    assert missing["status"]=="STOP_ACCOUNTING_NOT_VERIFIED" and missing["can_retry"] is False
    old=runpy.run_path(str(HERE.parent/"20261206_g6_dev05_pilot_gate_v1/review.py"))["review"]()
    assert len(old["public_probes"])==10 and old["decision"]=="HOLD_NO_DISPATCH"
    assert datetime.fromisoformat(AS_OF)>datetime.fromisoformat(old["recorded_window_end"])
    return dict(as_of=AS_OF, engineering="PASS_FIRST_FAST_LOST_REPLY_OFFLINE_ONLY",
        local_transport_deliveries=1, reserved_tokens=n+limit, reserved_test_nano_usd=charge["reserved"],
        actual_test_nano_usd=None, later_slots_not_started=9, ordinary_research_entries_refused=10,
        pilot_decision="NO_GO_NO_DISPATCH", window_end=old["recorded_window_end"],required_window_s=old["required_contiguous_s"],
        blockers=["No admitted production path joining the owner-only research evaluator to both metered roles",
                  "No batch-specific production release and funded book evidenced in the reviewed records",
                  "Registered continuous window expired; no replacement assumed"],
        research_slots_started=0,external_requests=0,new_qualified_pairs=0,formal_N=None,scientific_support="NOT_EVALUATED")

if __name__=="__main__":
    sys.addaudithook(p.staging.guard)
    print(json.dumps(review(),indent=2,sort_keys=True))
