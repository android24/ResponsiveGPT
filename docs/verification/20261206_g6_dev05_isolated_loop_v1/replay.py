"""Read retained substitute-only evidence. No new run, target draw, grant or model call."""
import gzip
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from contextlib import closing
from tempfile import TemporaryDirectory

from scripts.g6_dev05_frame_evaluation import ARRIVALS, ev, owner, permit
from scripts.g6_dev05_isolated_loop import guard, reconcile
from scripts.report_g6_frozen_preference import report_phase
from tests.test_g6_dev05_research_evaluator import fixture_goal

sys.addaudithook(guard)
base = Path(__file__).resolve().parent/"raw"
root, peer = base/"full", base/"evaluator"
read = lambda p: json.loads(p.read_bytes())
h = bytes.fromhex
claim, proof = read(root/ev.CLAIM), read(root/"frame-endorsement.json")
body, key = claim["body"], h(claim["evaluator_key"])
authority, delegation = h(proof["authority_key"]), h(proof["delegation_message"])
prefix = ev.DOMAIN + b"delegate\x00"
assert delegation.startswith(prefix) and body["delegation"] == owner.digest(delegation)
assert json.loads(delegation[len(prefix):])["evaluator_key"] == key.hex()
owner.check_signature(authority, delegation, h(claim["delegation_signature"]))
owner.check_signature(key, ev._message(body), h(claim["signature"]))
owner.check_signature(authority, permit(body), h(proof["endorsement"]))
assert body["commitment"] != ev.public_catalog()[body["slot"]]["commitment"]
summary = reconcile(root, peer, body, key)
assert read(root/"isolated-status.json")["rows"] == [
    dict(slot=body["slot"],run_id=body["run_id"],export_digest=summary["export_digest"],status="COMPLETED")]
with gzip.open(root/"trajectory.jsonl.gz","rt") as trace:
    rows = [json.loads(line) for line in trace]
goal = {body["user"]: fixture_goal(body["unit"])}
score = report_phase(body["user"],rows,goal,read(root/"study.json")["evaluation_initial"]["gap_m"])
export = read(peer/"frozen.json")["body"]
assert score == export["score"] and score["status"] == "observed"
capsule = read(root/"freeze-capsule.json")
assert capsule["writer_token_revoked"] and capsule["source_frame"] == 600 and summary["frozen_checks"] == 300
assert owner.digest((root/"preferences.sqlite").read_bytes()) == capsule["preference_store_sha256"]
def readonly(path):
    return closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True))

with readonly(root/"preferences.sqlite") as db:
    arrived = sorted(round(json.loads(r[0])["arrived_at_time_s"]*5) for r in db.execute("SELECT body FROM feedback"))
with readonly(peer/"scores.sqlite") as db:
    assert [r for r in db.execute("SELECT episode_id,count(*) FROM receipts GROUP BY episode_id")] == [
        ("episode:"+str(i),58) for i in range(3)]
    dispositions = [json.loads(r[0]) for r in db.execute("SELECT result FROM deliveries")]
assert arrived == sorted(ARRIVALS) == sorted(d["frame"] for d in dispositions if d["status"]=="released_to_adaptation_channel")
assert len(dispositions) == 12 and sum(d["status"]=="withheld_frozen_owner_only" for d in dispositions) == export["frozen_feedback_withheld"] == 4
for case in ("lost","deadline","wrong_run"):
    folder = base/case
    batch = read(folder/"isolated-status.json")
    assert batch["research_slots"] == batch["external_requests"] == 0
    assert [r["status"] for r in batch["rows"]] == ["FAILED"]+["NOT_STARTED_BATCH_STOP"]*9
    processes = read(folder/"frame-workers.json")
    assert processes["reaped"] and len({processes[k] for k in ("learner","evaluator","supervisor")}) == 3
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"journal.sqlite"
        with gzip.open(folder/"execution.sqlite.gz","rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src,dst)
        with readonly(path) as db:
            assert json.loads(db.execute("SELECT body FROM owner").fetchone()[0])["run_id"] == batch["rows"][0]["run_id"]
            assert list(db.execute("SELECT frame_id FROM phases WHERE phase='outcome' ORDER BY frame_id")) == [(0,),(1,),(2,)]
print("PASS: substitute full, 900 frames, 8 delivered, 4 withheld, 2 windows, 3 fail-stops; no research pairs.")
