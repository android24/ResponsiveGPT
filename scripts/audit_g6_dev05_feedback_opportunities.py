"""Read-only, as-of attribution for the sealed first-unit five-arm fixture."""
from collections import Counter
from contextlib import closing
import gzip
import io
import json
from pathlib import Path
import sqlite3
import sys
import tarfile
from tempfile import TemporaryDirectory

from responsivegpt.domain.preference_state import content_hash
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from scripts.audit_g6_dev04_criteria import require, sealed
from scripts.audit_g6_dev05_evaluator_handoff import guard

BASE = "docs/verification/20261206_g6_dev05_five_arm_export_v1/"
ARCHIVE = "363cdad65c4a190c056995f7901c6342170aa60630799c5a9f6dea89c42097b1"
MATRIX = "609ce30fff1896e69ea1f16b2d260e6d28efb19f9c05d7c589810c779a3c108f"
FRAMES = (0,60,120,180,300,360,420,480)
ARMS = ("fixed_profile","full_history_direct","transparent_update","respond_pattern_plus_transparent","full")
MEMBERS = ("preferences.sqlite","slow.sqlite","evaluation/scores.sqlite","evaluation/targets.json",
           "freeze-capsule.json","slow.sqlite.owner.json","disclosed-bound-export.json","disclosed-score.json",
           "trajectory.jsonl.gz")


def db(path):
    con = sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)
    con.row_factory = sqlite3.Row
    return closing(con)


def read(root,name):
    return json.loads((root/name).read_bytes())


def checked(row, key="body", digest="body_hash"):
    value = json.loads(row[key])
    require(content_hash(value)==row[digest],"stored row hash mismatch")
    return value


def unique(items, key):
    result = {}
    for item in items:
        k = item[key]
        require(k not in result,"duplicate "+key)
        result[k] = item
    return result


def task_evidence(task, fid, seen, decision, signal, when):
    body = checked(task); payload = body["payload"]; response = checked(task,"response","response_hash")
    evidence = payload["evidence"]
    ids = [e["feedback"]["feedback_id"] for e in evidence]
    permitted = payload["permitted_proposal"]
    require(fid in ids and len(ids)==len(set(ids)) and set(ids)<=seen and
            ids==permitted["feedback_ids"]==response["conclusions"]["feedback_ids"],"missing, duplicate or future evidence")
    for e in evidence:
        k=e["feedback"]["feedback_id"]; d=decision[signal[k]["target_decision_id"]]
        require(e["feedback_hash"]==content_hash(signal[k]) and
                e["original_snapshot"]==d["snapshot"] and e["risk"]==d["risk_context"] and
                signal[k]["arrived_at_time_s"]<=when and d["snapshot"]["profile_version"]==permitted["source_profile_version"],
                "foreign or stale evidence")
    require(task["status"]=="collected" and task["task_id"]==body["task_id"]==response["task_id"] and
            payload["snapshot"]["source_time_s"]==when and response["conclusions"]==payload["required_conclusions"]
            and response["input_sha256"]==content_hash(payload) and response["proposal"]==permitted,
            "task, fixture response or gate discrepancy")
    return dict(task_id=task["task_id"],eligibility=response["conclusions"]["eligibility"],evidence_ids=ids,
                contexts=sorted({e["original_snapshot"]["context_group_id"] for e in evidence}),
                source_version=permitted["source_profile_version"],dimension=permitted["dimension"],delta=permitted["delta"],
                proposed=permitted["update_decision"],result=json.loads(task["result"])["status"]), permitted


def study(root, ref):
    run,arm=ref["run_id"],ref["arm"]
    cap=read(root,"freeze-capsule.json"); goal=read(root,"evaluation/targets.json")
    user,=goal["targets"]; target=goal["targets"][user]
    evaluator=ControlledEvaluator(goal["targets"],program="P1")
    score=read(root,"disclosed-score.json"); bound=read(root,"disclosed-bound-export.json")
    require(cap["source_time_s"]==120 and cap["writer_token_revoked"] and
            run==score["run_id"]==bound["run_id"]==cap["run_id"]==read(root,"slow.sqlite.owner.json")["run_id"] and
            ref["target_identity"]==score["target_identity"]==content_hash(dict(targets=goal["targets"],program="P1"))
            and ref["loss"]==score["preference_loss"] and bound["frozen_score_sha256"]==content_hash(score),"foreign study")
    with db(root/"preferences.sqlite") as pref, db(root/"slow.sqlite") as slow, db(root/"evaluation/scores.sqlite") as ev:
        require(dict(pref.execute("SELECT key,value FROM meta"))["run_id"]==run and
                json.loads(ev.execute("SELECT body FROM owner").fetchone()[0])["run_id"]==run,"foreign database")
        delivered=list(ev.execute("SELECT * FROM deliveries ORDER BY arrived_at"))
        events=unique(pref.execute("SELECT * FROM feedback"),"feedback_id")
        decisions={r["decision_id"]:checked(r) for r in pref.execute("SELECT * FROM decisions")}
        versions={r["version"]:json.loads(r["body"]) for r in pref.execute("SELECT * FROM versions")}
        tasks=unique(slow.execute("SELECT * FROM tasks WHERE kind='preference'"),"task_id")
        proposals=unique(pref.execute("SELECT * FROM proposals"),"proposal_id")
        receipts=unique(ev.execute("SELECT * FROM receipts"),"decision_id")
        audits=[(r["sequence"],r["action"],json.loads(r["body"])) for r in pref.execute("SELECT * FROM audits ORDER BY sequence")]
    ingest={b["feedback_id"]:(s,a,b) for s,a,b in audits if a in ("feedback_held","feedback_pending")}
    proposal_seq={b["proposal"]["proposal_id"]:(s,a,b) for s,a,b in audits if a in ("proposal_held","proposal_committed")}
    signals={k:checked(r) for k,r in events.items()}
    require(len(delivered)==12 and all(json.loads(r["result"])["status"]=="withheld_frozen_evaluation" for r in delivered[8:])
            and set(signals)==set(ingest)==set(cap["feedback_ids"])=={r["feedback_id"] for r in delivered[:8]}
            and not set(signals).intersection(r["feedback_id"] for r in delivered[8:]),"feedback denominator/freeze drift")
    with gzip.open(root/"trajectory.jsonl.gz","rt") as trace:
        frames=[json.loads(line) for line in trace]
    require([r["source_frame"] for r in frames]==list(range(900)),"trajectory clock drift")
    first={}
    for r in frames:
        v=r["execution"]["effective_snapshot"]["profile_version"]
        first.setdefault(v,r["source_frame"])
    require(set(first)==set(versions)==set(range(cap["state"]["version"]+1)) and
            versions[max(versions)]==cap["state"]["values"] and
            all(r["execution"]["effective_snapshot"]["profile_version"]==max(versions) for r in frames[600:]),"version drift")
    qual=read(root,"candidate-windows.json") if arm=="full" else None
    if qual is not None:
        require(qual["run_id"]==run and set(qual["inputs"])==set(qual["qualifications"])==set(signals),"foreign R4 receipts")
    seen=set(); used_tasks=set(); used_proposals=set(); writes={}; consumed={}; rows=[]
    for start,delivery in zip(FRAMES,delivered[:8],strict=True):
        did=f"episode:{start//300}:frame:{start}"; fid="P1:"+did
        e=checked(delivery); seen.add(fid); record=events[fid]; d=decisions[did]; snap=d["snapshot"]
        w=checked(receipts[did]); seq,act,ing=ingest[fid]; dispatch=json.loads(delivery["result"])
        require(e==signals[fid]==evaluator.feedback(user_id=user,decision_id=did,source_snapshot=snap,
                window_score=w["score"],observed_at_s=(start+15)/5,query_index=(start%300)//5)
                and e["feedback_id"]==delivery["feedback_id"]==fid and
                did==e["target_decision_id"]==d["decision_id"]==w["decision_id"] and
                d["run_id"]==run and e["user_id"]==d["user_id"]==user and snap["source_time_s"]==start/5 and
                snap["effective_hash"]==w["source_snapshot_hash"] and w["scored_at_time_s"]==e["observed_at_time_s"]==(start+15)/5
                and e["arrived_at_time_s"]==delivery["arrived_at"]==(start+16)/5,"feedback owner or clock drift")
        window=frames[start:start+15]; risk=d["risk_context"]
        require(risk==window[0]["execution"]["risk"] and snap==window[0]["execution"]["effective_snapshot"],
                "decision and factual window differ")
        infeasible=[r["source_frame"] for r in window if r["execution"]["risk"]["feasibility"]=="known_infeasible"]
        window_details=None
        if qual is not None:
            inp,q=qual["inputs"][fid],qual["qualifications"][fid]; res=q["result"]
            require(inp["feedback"]==e and q["input_hash"]==content_hash(inp) and q["result_hash"]==content_hash(res)
                    and res["coordinate"]==e["dimension"] and res["direction"]==e["direction"] and
                    len(inp["window"])==res["exact_frames"]==15 and
                    all(x["source_frame"]==y["source_frame"] and x["execution"]["controller"]==y["execution"]["controller"]
                        for x,y in zip(inp["window"],window,strict=True)), "R4 window linkage")
            window_details=dict(status=res["status"],directional_response=res.get("directional_response"),
                                instantaneous_contrast=q["instantaneous_contrast"])
        task_id=dispatch.get("task_id"); detail=None
        if task_id:
            require(task_id not in used_tasks and task_id in tasks and dispatch["status"]=="queued","task join")
            used_tasks.add(task_id)
            detail,p=task_evidence(tasks[task_id],fid,seen,decisions,signals,e["arrived_at_time_s"])
            require(detail["source_version"]==ing["profile_version"]==snap["profile_version"] and
                    detail["source_version"]==frames[start+16]["execution"]["effective_snapshot"]["profile_version"],
                    "source version at feedback arrival drift")
            pid=p["proposal_id"]; s,a,b=proposal_seq[pid]; result=json.loads(tasks[task_id]["result"])
            require(pid not in used_proposals and proposals[pid]["body_hash"]==content_hash(p) and
                    json.loads(proposals[pid]["result"])==result and seq<s and b["proposal"]==p,"terminal proposal mismatch")
            used_proposals.add(pid)
            if result["persistent_changed"]:
                v=result["profile_version"]; dim=p["dimension"]
                require(a=="proposal_committed" and b["result"]==result and result["feedback_ids"]==p["feedback_ids"]
                        and v==p["source_profile_version"]+1 and v not in writes and
                        first[v]/5 >= e["arrived_at_time_s"] and abs(versions[v][dim]-versions[v-1][dim]-p["delta"])<1e-10 and
                        all(versions[v][k]==value for k,value in versions[v-1].items() if k!=dim), "commit/version mismatch")
                writes[v]=task_id
                for k in result["feedback_ids"]:
                    require(k not in consumed,"evidence consumed twice")
                    consumed[k]=v
                detail.update(committed_version=v,first_effective_frame=first[v])
            else:
                require(a=="proposal_held" and result["status"]=="held","unexpected non-writing task")
        else:
            require(dispatch["status"] in ("pending","held"),"unmatched queue record")
        rows.append(dict(start_frame=start,decision_id=did,feedback_id=fid,observed_s=e["observed_at_time_s"],
                    arrival_s=e["arrived_at_time_s"],dimension=e["dimension"],direction=e["direction"],scope=e["scope"],
                    risk_at_decision=risk["risk_level"],feasibility_at_decision=risk["feasibility"],
                    risk_counts=dict(Counter(r["execution"]["risk"]["risk_level"] for r in window)),
                    infeasible_window_frames=infeasible,observed=w["score"]["observed"],context=snap["context_group_id"],
                    start_profile_version=snap["profile_version"],ingest_action=act,ingest_reason=ing["reason"],
                    dispatch=dispatch["status"],task=detail,window_gate=window_details,final_status=record["status"],
                    consumed_version=record["consumed_version"]))
    require(used_tasks==set(tasks) and used_proposals==set(proposals)==set(proposal_seq)
            and set(writes)==set(versions)-{0} and all(consumed.get(k)==events[k]["consumed_version"]
            and (k in consumed)==(events[k]["status"]=="committed") for k in events),"unreconciled tasks, evidence or writes")
    return dict(arm=arm,run_id=run,rows=rows,versions=versions,first_effective_frames=first,target=target,
                frozen_loss=score["preference_loss"],frozen_safety=score["safety"],
                frozen_windows=[dict(window=w["window_s"],status=w["status"],loss=w["preference_loss"],
                                     raw_behavior=w["raw_behavior"]) for w in score["windows"]])


def report():
    matrix=json.loads(sealed(BASE+"matrix.json",MATRIX))
    raw=sealed(BASE+"public-five-arm.tar.gz",ARCHIVE)
    require(tuple(r["arm"] for r in matrix["rows"])==ARMS and matrix["verified_arms"]==5,"wrong fixture")
    studies={}
    with TemporaryDirectory() as tmp, tarfile.open(fileobj=io.BytesIO(raw),mode="r:gz") as tar:
        members=unique([dict(name=m.name,member=m) for m in tar.getmembers()],"name")
        for ref in matrix["rows"]:
            root=Path(tmp)/ref["arm"]
            for name in (*MEMBERS, *(("candidate-windows.json",) if ref["arm"]=="full" else ())):
                m=members["runs/"+ref["slot"]+"/"+name]["member"]
                require(m.isfile(),"not a regular fixture member")
                dest=root/name; dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(tar.extractfile(m).read())
            studies[ref["arm"]]=study(root,ref)
    comparison=[]
    for i,start in enumerate(FRAMES):
        same_clock=[studies[a]["rows"][i] for a in ARMS]
        require(all(r["start_frame"]==start for r in same_clock),"unaligned opportunity")
        comparison.append(dict(ordinal=i+1,start_frame=start,arrival_s=same_clock[0]["arrival_s"],
                               same_signal=len({(r["dimension"],r["direction"],r["scope"]) for r in same_clock})==1))
    full,transparent=(studies[k] for k in ("full","transparent_update"))
    def parts(arm):
        windows=arm["frozen_windows"]
        require(len(windows)==2 and all(w["status"]=="observed" and w["loss"]==w["raw_behavior"]["value"]
                for w in windows),"cannot decompose constrained or missing score as raw behavior")
        return {dim:sum(w["raw_behavior"]["losses"][dim] for w in windows)/6 for dim in arm["target"]}
    a,b=parts(full),parts(transparent)
    gap={dim:v-b[dim] for dim,v in a.items()}
    delta=full["frozen_loss"]-transparent["frozen_loss"]
    require(abs(sum(gap.values())-delta)<1e-12,"frozen loss decomposition mismatch")
    return dict(scope="disclosed_first_unit_descriptive_only",archive_sha256=ARCHIVE,matrix_sha256=MATRIX,
                descriptive_full_minus_transparent=dict(loss=delta,weighted_components=gap),
                matched_clocks=comparison,arms=studies,new_model_calls=0,research_units=0,
                scientific_support="NOT_EVALUATED")


if __name__=="__main__":
    sys.addaudithook(guard)
    print(json.dumps(report(),ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False))
