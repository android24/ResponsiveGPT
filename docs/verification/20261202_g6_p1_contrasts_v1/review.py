"""Reconstruct the preregistered comparisons from the four closed stores; no replay."""
import argparse
from collections import Counter
from contextlib import closing, ExitStack
import gzip
import json
from pathlib import Path
import sqlite3
from experiment import HERE, PIN, RAW, inputs, need, protocol, read, sha
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from responsivegpt.evaluation.staged_preference import score_frozen_phase


def database(stack, path):
    wal=Path(str(path)+"-wal")
    need(path.is_file() and not (wal.exists() and wal.stat().st_size),"missing DB or pending WAL")
    con=stack.enter_context(closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)))
    con.row_factory=sqlite3.Row
    return con


def verified(row):
    obj=json.loads(row["body"])
    need(content_hash(obj)==row["body_hash"],"corrupt record")
    return obj


def review_cell(p,c,stack):
    folder=RAW/c["id"];cfg,target=inputs(p,c);user=p["user"]
    config=read(folder/"config.json")
    need(all(config[k]==v for k,v in cfg.items()) and "cloud_binding" not in config,"config mismatch")
    need(read(folder/"evaluation/targets.json")["targets"]==target,"target mismatch")
    need(read(folder/"study.json")["evaluation_initial"]==p["evaluation_initial"],"evaluation initial")
    summary=read(folder/"summary.json");freeze=read(folder/"freeze-capsule.json")
    rid=summary["run_id"]
    binding=read(folder/"candidate-binding.json")
    qualifications=read(folder/"candidate-windows.json")
    need(binding["method_hash"]==qualifications["method_hash"]==p["method_hash"] and
         rid==binding["run_id"]==qualifications["run_id"]==freeze["run_id"],"wrong writer")
    need(summary["technical_complete"] and summary["source_frames"]==900 and summary["frozen_state_checks"]==300
         and summary["frozen_store_unchanged"] and freeze["writer_token_revoked"] and freeze["source_frame"]==600
         and sha(folder/"preferences.sqlite")==freeze["preference_store_sha256"],"incomplete freeze")
    models=Counter(json.loads(line)["request"]["model"] for line in (folder/"provider_calls.jsonl").read_text().splitlines())
    need(set(models)=={"contract-local-v1","contract-embedding-v1"} and
         sum(models.values())==summary["cost"]["attempts"] and not summary["cost"]["unresolved_requests"],"nonfixture or unresolved")
    ex,pr,sc=(database(stack,folder/n) for n in ("execution.sqlite","preferences.sqlite","evaluation/scores.sqlite"))
    rows=[]
    for r in ex.execute("SELECT * FROM phases WHERE phase='outcome' ORDER BY frame_id"):
        obj=unpack_body(r["body"])
        need(r["frame_id"]==len(rows)==obj["execution"]["observation"]["source_frame"] and
             content_hash(obj)==r["body_hash"],"frame identity")
        rows.append(dict(source_frame=r["frame_id"],**obj))
    need(len(rows)==900,"frame denominator")
    with gzip.open(folder/"trajectory.jsonl.gz","rt") as f:
        need(all(json.loads(line)==row for line,row in zip(f,rows,strict=True)),"trajectory export differs")
    versions={r["version"]:json.loads(r["body"]) for r in pr.execute("SELECT * FROM versions WHERE user_id=?",(user,))}
    final=freeze["state"]
    need(versions[0]==p["profile"] and versions[max(versions)]==final["values"] and
         max(versions)==final["version"] and final["user_id"]==user,"durable version")
    for row in rows:
        snap=row["execution"]["effective_snapshot"]
        need(snap["values"]==versions[snap["profile_version"]] and
             (row["source_frame"]<600 or snap["profile_version"]==final["version"]),"effective profile")
    evaluator=ControlledEvaluator(target,program="P1")
    feedback={r["feedback_id"]:r for r in pr.execute("SELECT * FROM feedback WHERE user_id=?",(user,))}
    events=[];withheld=[]
    for d in sc.execute("SELECT * FROM deliveries ORDER BY arrived_at"):
        event=verified(d);did=event["target_decision_id"];fid=event["feedback_id"]
        start=int(did.rsplit(":",1)[1])
        window=[r["execution"] for r in rows[start:start+15]]
        receipt=verified(sc.execute("SELECT * FROM receipts WHERE decision_id=?",(did,)).fetchone())
        score=evaluator.score(user,window,required_frames=15)
        snap=window[0]["effective_snapshot"]
        need(score==receipt["score"] and snap["effective_hash"]==receipt["source_snapshot_hash"] and
             event==evaluator.feedback(user_id=user,decision_id=did,source_snapshot=snap,window_score=score,
                                  observed_at_s=(start+15)/5,query_index=(start%300)//5),"feedback reconstruction")
        if start>=600:
            need(json.loads(d["result"])["status"]=="withheld_frozen_evaluation" and fid not in feedback,"frozen learning")
            withheld.append(start);continue
        r=feedback[fid];need(verified(r)==event,"delivery/learner mismatch")
        phys=lambda o:[o[k] for k in ("ego_speed_mps","lead_speed_mps","gap_m","previous_accel_mps2")]
        events.append(dict(id=fid,start=start,dim=event["dimension"],sign=event["direction"],observed=score["observed"],
                           local_window_hash=content_hash([phys(e["observation"]) for e in window]),
                           context=snap["context_group_id"],status=r["status"],reason=r["reason"],
                           consumed_version=r["consumed_version"]))
    need([e["start"] for e in events]==[0,60,120,180,300,360,420,480] and withheld==[600,660,720,780]
         and set(feedback)==set(freeze["feedback_ids"])=={e["id"] for e in events},"event denominator")
    commits=[]
    for r in pr.execute("SELECT body FROM audits WHERE action='proposal_committed' ORDER BY sequence"):
        rec=json.loads(r["body"]);prop=rec["proposal"];v=rec["result"]["profile_version"]
        need(all(feedback[k]["consumed_version"]==v for k in prop["evidence_ids"]) and
             versions[v]=={**versions[v-1],prop["dimension"]:versions[v-1][prop["dimension"]]+prop["delta"]},"commit mismatch")
        commits.append(dict(version=v,dim=prop["dimension"],delta=prop["delta"],ids=prop["evidence_ids"]))
    need(len(commits)==max(versions),"version count")
    score=score_frozen_phase(user,rows[600:],targets=target,initial_gap_m=p["evaluation_initial"]["gap_m"])
    return dict(run_id=rid,source_frames=len(rows),checks=summary["frozen_state_checks"],adaptation_events=events,
                evaluation_withheld=withheld,final=final["values"],version=final["version"],commits=commits,
                contract_requests=dict(models),frozen_score_status=score["status"],frozen_behavior_loss=score["value"],
                safety=score["safety"])


def contrasts(values):
    ref,slow,lo,hi=(values[k]["final"]["progress_speed_mps"] for k in ("env_reference","env_slow_lead","target_low","target_high"))
    tol=1e-9
    equal=abs(ref-slow)<=tol
    return dict(environment_equal=equal,environment_no_common_drift=all(abs(x-20)<=tol for x in (ref,slow)),
                environment_pass=equal and all(abs(x-20)<=tol for x in (ref,slow)),slow_minus_reference=slow-ref,
                target_ordered=hi-lo>tol,target_bidirectional_pass=lo<20-tol and hi>20+tol,high_minus_low=hi-lo)


def analyze():
    p=protocol();batch=read(RAW/"batch.json")
    ids=[c["id"] for c in p["cells"]]
    need(batch["protocol_sha256"]==PIN and batch["status"]=="COMPLETED" and
         batch["cells"]==dict.fromkeys(ids,"COMPLETED"),"incomplete or wrong batch")
    with ExitStack() as stack:
        cells={c["id"]:review_cell(p,c,stack) for c in p["cells"]}
    need(len({r["run_id"] for r in cells.values()})==4,"reused run")
    return dict(protocol_sha256=PIN,scope="synthetic deterministic G6 mechanism checks only",cells=cells,primary=contrasts(cells))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--emit",action="store_true")
    emit=cli.parse_args().emit
    result=analyze();out=HERE/"contrast-review.json"
    data=(json.dumps(result,indent=2,allow_nan=False)+"\n").encode()
    if emit:
        with out.open("xb") as f: f.write(data)
    else: need(out.read_bytes()==data,"nonreproducible review")
    print(json.dumps(result["primary"]))
