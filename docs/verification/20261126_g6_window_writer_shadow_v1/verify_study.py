"""Independently verify the four repeated runs, immutable inputs and durable receipts."""
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3

from run_shadow import sha, USER
from window_writer import HERE, ROOT, STARTS, content_hash, replay_window, require
from ledger_snapshot import reconcile
from responsivegpt.application.preference_reasoning import validate_output


def read(path):
    return json.loads(path.read_bytes())


def database(path):
    db=sqlite3.connect(":memory:")
    db.deserialize(gzip.decompress(path.read_bytes()))
    db.row_factory=sqlite3.Row
    return db


def inspect(path):
    def get(name):
        return read(path/(name+".json"))
    binding=get("binding")
    source=HERE/"prior-implementation" if path.name in ("first","repeat") else HERE
    runner_source=HERE/"pre-backup-implementation" if path.name in ("final","final-repeat") else source
    require(binding["identity"]["code"]["window_writer.py"]==sha(source/"window_writer.py") and
            binding["identity"]["code"]["run_shadow.py"]==sha(runner_source/"run_shadow.py"),"method source differs")
    require(content_hash(binding["identity"])==binding["method_hash"] and
            binding["run_id"]==get("run_identity")["run_id"]==get("execution.owner")["run_id"],"binding")
    summary=get("summary")
    if path.name.startswith("ledger-"):
        require(binding["identity"]["code"]["ledger_snapshot.py"]==sha(HERE/"ledger_snapshot.py") and
                reconcile(path/"requests.sqlite.gz",binding["run_id"],binding["execution_identity"])==summary["cost"],
                "request ledger mismatch")
    freeze=get("freeze-capsule")
    raw=gzip.decompress((path/"preferences.sqlite.gz").read_bytes())
    require(hashlib.sha256(raw).hexdigest()==freeze["preference_store_sha256"] and summary["frozen_state_checks"]==300
            and summary["frozen_store_unchanged"] and summary["technical_complete"] and summary["source_frames"]==900,"freeze")
    qs=get("qualifications")
    inputs=get("window-inputs")
    require(len(qs)==len(inputs)==8,"opportunity count")
    semantic=[]
    for key,entry in inputs.items():
        cap=entry["capsule"]
        report=replay_window(cap,entry["window"],entry["feedback"],entry["owner"])
        proof=qs[key]
        require(proof["method_hash"]==binding["method_hash"] and proof["input_hash"]==content_hash(entry)
                and proof["result_hash"]==content_hash(report) and proof["result"]==report,"qualification changed")
        require(cap["run_id"]==binding["run_id"] and all(f["candidate"]==binding["method_hash"] for f in cap["frames"]),"frame namespace")
        semantic.append((key,report["status"],report["branch_hashes"],report["directional_response"]))
    db=database(path/"preferences.sqlite.gz")
    slow=database(path/"slow.sqlite.gz")
    tasks=[]
    commits=[]
    contexts=[]
    try:
        for row in slow.execute("SELECT * FROM tasks WHERE kind='preference' ORDER BY rowid"):
            body=json.loads(row["body"])
            task=body["payload"]
            output=json.loads(row["response"])
            require(content_hash(body)==row["body_hash"] and content_hash(output)==row["response_hash"] and
                    task["snapshot"]["user_id"]==USER and body["cache_context"]["candidate_method_hash"]==binding["method_hash"],"slow identity")
            proposal=validate_output(task,output)
            ids=proposal["feedback_ids"]
            require(all(c["selectability"]=="window_informative" and c["window_result_hash"]==qs[f]["result_hash"]
                        for c,f in zip(task["required_conclusions"]["constraints"],ids,strict=True)),"slow eligibility")
            result=json.loads(row["result"])
            tasks.append((task["snapshot"]["source_time_s"],len(ids),task["required_conclusions"]["eligibility"],result["status"]))
            if result["status"]=="committed":
                require(len(ids)==len(set(ids))==5 and result["persistent_changed"] and proposal["delta"]==.5,"unexpected commit")
                commits.append(ids)
                contexts=[e["original_snapshot"]["context_group_id"] for e in task["evidence"]]
        require(len(commits)==1 and len(set(contexts))==2 and len(tasks)==8 and sum(t[2]=="insufficient_independent_contexts" for t in tasks)==7,"hold or commit count")
        votes=[dict(r) for r in db.execute("SELECT feedback_id,status,consumed_version FROM feedback ORDER BY rowid")]
        require({r["feedback_id"] for r in votes if r["consumed_version"]==1}==set(commits[0])
                and sum(r["status"]=="pending" and r["consumed_version"] is None for r in votes)==3,"consumption")
        require(db.execute("SELECT count(*) FROM versions").fetchone()[0]==2,"multiple persistent changes")
        require([r[0] for r in db.execute("SELECT version FROM versions ORDER BY version")]==[0,1],"version sequence")
    finally:
        db.close()
        slow.close()
    p=get("probes")
    require(p["state_at_299"]["version"]==0 and p["state_at_599"]==freeze["state"] and
            p["retries"]["before"]==p["retries"]["after"] and p["retries"]["new_id"]["reason"]=="evidence_not_pending"
            and p["frozen_write"].startswith("Frozen evaluation"),"replay/authority")
    delivered=get("deliveries")
    require(len(delivered)==12 and sum(json.loads(r["result"])["status"]=="withheld_frozen_evaluation" for r in delivered)==4,"frozen feedback")
    require(summary["cost"]["unresolved_requests"]==0 and summary["cost"]["reserved_tokens"]==0,"unsettled")
    return dict(run_id=binding["run_id"],method_hash=binding["method_hash"],committed_ids=commits[0],votes=votes,
                stages=tasks,context_count=len(set(contexts)),consumed=len(commits[0]),pending=3,final_state=freeze["state"],
                cost=summary["cost"],factual_frames=900,frozen_checks=300,qualified_windows=len(qs),
                qualification_validations=p["input_validations"],branch_steps=len(qs)*60,external_calls=0,
                semantic_sha256=content_hash([semantic,tasks,votes,freeze["state"],summary["outcomes"],summary["cost"]]))


def main():
    prior=HERE.parent/"20261125_g6_decision_v1"
    pinned=read(prior/"input-integrity.json")["current_source_sha256"]
    require(sha(prior/"input-integrity.json")=="01a955c9a9b4fccab5861b8bf5f7dab1a0dea1df109c7a8f6b00ba61bed8af9f"
            and all(sha(ROOT/k)==v for k,v in pinned.items()),"production source changed")
    runs={name:inspect(HERE/"runs"/name) for name in ("first","repeat","final","final-repeat","ledger-verified","ledger-repeat")}
    require(len({r["semantic_sha256"] for r in runs.values()})==1 and len({r["run_id"] for r in runs.values()})==6
            and runs["first"]["method_hash"]==runs["repeat"]["method_hash"]!=runs["final"]["method_hash"]
            and runs["final"]["method_hash"]==runs["final-repeat"]["method_hash"]!=runs["ledger-verified"]["method_hash"]
            and runs["ledger-verified"]["method_hash"]==runs["ledger-repeat"]["method_hash"],"repeat mismatch")
    print(json.dumps(dict(pinned_sources=len(pinned),runs=runs,fully_reconciled_runs=["ledger-verified","ledger-repeat"]),indent=2))


if __name__=="__main__":
    main()
