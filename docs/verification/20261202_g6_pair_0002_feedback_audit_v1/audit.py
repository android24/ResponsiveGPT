"""Offline event-to-freeze trace for G6 unit 0002. No runner or remote client."""
import argparse
from contextlib import closing, ExitStack
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.application.preference_reasoning import validate_output
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator

LIVE = HERE.parent / "20261201_g6_pair_0002_live_v1"
WINDOWS = HERE.parent / "20261202_g6_pair_0002_window_audit_v1"
DAY = ROOT / "docs/plans/20261201_g6_presend_real_pair_0002"
LIVE_SHA = "6f270a7da0c45f87d1768bb39c85aeea53bd6c40043f435eedd4fec49628a1f2"
WINDOW_SHA = "06e88b2b4a8b5654e4bb62cdf0e700b003c4ee899c8fc04f631bb067d5a8090f"
PLAN = "c4d9e947a8d5683b1cee8f420c3fd54e88517c3e592db4e9cb0288221129f705"


def need(condition, why):
    if not condition:
        raise ValueError(why)


def read(p):
    return json.loads(p.read_bytes())


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def db(path, stack):
    wal = Path(str(path)+"-wal")
    need(path.is_file() and not (wal.exists() and wal.stat().st_size), "DB missing or needs WAL")
    con = stack.enter_context(closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)))
    con.row_factory = sqlite3.Row
    return con


def body(row, key="body"):
    obj=json.loads(row[key])
    need(content_hash(obj)==row[key+"_hash"],"stored "+key+" hash")
    return obj


def rederive(ev, user, frame, rows, decision, receipt, event):
    src=rows[0]["effective_snapshot"]
    need(len(rows)==15 and [r["observation"]["source_frame"] for r in rows]==list(range(frame,frame+15)),
         "feedback window frames")
    did=f"episode:{frame//300}:frame:{frame}"
    end=(frame+15)/5
    need(decision["snapshot"]==src and decision["decision_id"]==did and
         receipt["source_snapshot_hash"]==src["effective_hash"] and
         receipt["decision_id"]==did and receipt["user_id"]==src["user_id"]==user and
         receipt["scored_at_time_s"]==receipt["window_end_time_s"]==decision["score_recorded_at_s"]==end and
         all(r["outcome"]["episode_id"]==receipt["episode_id"]==did.rsplit(":frame:",1)[0] for r in rows),
         "feedback source / clock join")
    score=ev.score(user,rows,required_frames=15)
    need(score==receipt["score"] and score["valid_count"]==15 and score["status"]=="observed","behavior score")
    derived=ev.feedback(user_id=user,decision_id=did,source_snapshot=src,window_score=score,
                        observed_at_s=end,query_index=(frame%300)//5)
    need(derived==event, "P1 feedback differs from observed window")
    return score


def arm_trace(slot,target,stack):
    arm=slot["arm"]; folder=DAY/"runs"/slot["slot_id"]
    user,=slot["public_execution"]["users"]
    ev=ControlledEvaluator({user:target},program=slot["public_execution"]["feedback_program"])
    pref,exe,sc,slow=(db(folder/n,stack) for n in ("preferences.sqlite","execution.sqlite","evaluation/scores.sqlite","slow.sqlite"))
    capsule=read(folder/"freeze-capsule.json")
    q=read(folder/"candidate-windows.json")["qualifications"] if arm=="full" else {}
    decisions={r["decision_id"]:body(r) for r in pref.execute("SELECT * FROM decisions WHERE user_id=?",(user,))}
    stored={r["feedback_id"]:r for r in pref.execute("SELECT * FROM feedback WHERE user_id=?",(user,))}
    versions={r["version"]:json.loads(r["body"]) for r in pref.execute("SELECT * FROM versions WHERE user_id=?",(user,))}
    active=capsule["state"]
    need(capsule["source_frame"]==600 and capsule["writer_token_revoked"] and active["user_id"]==user and
         versions[max(versions)]==active["values"] and max(versions)==active["version"], "freeze mismatch")
    outcomes={}
    for r in exe.execute("SELECT * FROM phases WHERE phase='outcome' ORDER BY frame_id"):
        obj=unpack_body(r["body"])
        need(content_hash(obj)==r["body_hash"],"outcome hash")
        outcomes[r["frame_id"]]=obj["execution"]
    need(list(outcomes)==list(range(900)), "trajectory coverage")
    change_frames=[]
    for i,r in outcomes.items():
        s=r["effective_snapshot"]; v=s["profile_version"]
        need(v in versions and s["values"]==versions[v] and (i<600 or v==active["version"]), "effective state")
        if not i or v!=outcomes[i-1]["effective_snapshot"]["profile_version"]:
            change_frames.append([i,v])
    records=[]; withheld=[]; task_ids=set(); committed=[]
    for delivery in sc.execute("SELECT * FROM deliveries ORDER BY arrived_at"):
        event=body(delivery); fid=event["feedback_id"]; did=event["target_decision_id"]
        frame=int(did.rsplit(":",1)[1]); arrived=json.loads(delivery["result"])
        need(delivery["feedback_id"]==fid and delivery["decision_id"]==did and
             event["user_id"]==delivery["user_id"]==user and
             delivery["arrived_at"]==event["arrived_at_time_s"],"delivery identity")
        if frame>=600:
            need(arrived=={"persistent_changed":False,"status":"withheld_frozen_evaluation"} and fid not in stored,
                 "frozen event entered learner")
            withheld.append(fid); continue
        row=stored[fid]; decision=decisions[did]; src=decision["snapshot"]
        need(body(row)==event,"learner event differs")
        receipt=body(sc.execute("SELECT * FROM receipts WHERE decision_id=?",(did,)).fetchone())
        rows=[outcomes[i] for i in range(frame,frame+15)]
        score=rederive(ev,user,frame,rows,decision,receipt,event)
        dim=event["dimension"]
        item=dict(id=fid,source_frames=[frame,frame+14],episode=receipt["episode_id"],
                  program=slot["public_execution"]["programs"][frame//300],context=src["context_group_id"],
                  snapshot_hash=src["effective_hash"],source_version=src["profile_version"],
                  observed=score["observed"],dimension=dim,direction=event["direction"],scope=event["scope"],
                  kind=event["kind"],at_s=event["observed_at_time_s"],arrival_s=delivery["arrived_at"],
                  source_setting=src["values"][dim],evaluator_only_target=target[dim],
                  initial_observation=rows[0]["observation"],lead_speed_series=[r["observation"]["lead_speed_mps"] for r in rows],
                  immediate=arrived["status"],final_status=row["status"],final_reason=row["reason"],
                  consumed_version=row["consumed_version"])
        if arrived["status"]=="queued":
            tid=arrived["task_id"]; task_ids.add(tid)
            t=slow.execute("SELECT * FROM tasks WHERE task_id=?",(tid,)).fetchone()
            need(t["kind"]=="preference" and t["status"]=="collected" and t["user_id"]==user,"task link")
            task=body(t)["payload"]; resp=body(t,"response"); validate_output(task,resp)
            result=json.loads(t["result"]); prop=resp["proposal"]; facts=task["required_conclusions"]
            pr=pref.execute("SELECT * FROM proposals WHERE user_id=? AND proposal_id=?",(user,prop["proposal_id"])).fetchone()
            need(tid==resp["task_id"]==task["task_id"] and fid in prop["evidence_ids"] and
                 pr["body_hash"]==content_hash(prop) and json.loads(pr["result"])==result, "proposal/commit linkage")
            contexts=set()
            for e,link in zip(task["evidence"],facts["constraints"],strict=True):
                k=e["feedback"]["feedback_id"]; orig=decisions[e["decision_id"]]["snapshot"]; qual=q[k]
                need(e["original_snapshot"]==orig and e["feedback_hash"]==stored[k]["body_hash"] and
                     link["window_result_hash"]==qual["result_hash"]==content_hash(qual["result"]) and
                     link["decision_id"]==e["decision_id"] and qual["result"]["status"]=="informative",
                     "qualified evidence mismatch")
                contexts.add(orig["context_group_id"])
            item.update(task_id=tid, eligibility=facts["eligibility"],context_count=len(contexts),
                        evidence=prop["evidence_ids"],allowed_delta=task["permitted_proposal"]["delta"],
                        proposed_delta=prop["delta"],proposal_result=result["status"])
            if result.get("persistent_changed"):
                v=result["profile_version"]
                need(result["feedback_ids"]==prop["evidence_ids"] and
                     all(stored[k]["consumed_version"]==v for k in result["feedback_ids"]) and
                     versions[v]=={**versions[v-1],dim:versions[v-1][dim]+prop["delta"]},"unmatched version change")
                committed.extend(result["feedback_ids"])
        records.append(item)
    need([r["source_frames"][0] for r in records]==[0,60,120,180,300,360,420,480] and len(withheld)==4
         and set(capsule["feedback_ids"])==set(stored)=={r["id"] for r in records}, "feedback denominator")
    need(task_ids=={r[0] for r in slow.execute("SELECT task_id FROM tasks WHERE kind='preference'")} and
         len(task_ids)==pref.execute("SELECT count(*) FROM proposals").fetchone()[0],"unmatched preference task")
    need(sorted(committed)==sorted(k for k,r in stored.items() if r["status"]=="committed"),"unmatched commit")
    return dict(records=records, withheld_frozen=withheld, versions=versions,first_frame_by_state=change_frames)


def analyze():
    for folder,pin in ((LIVE,LIVE_SHA),(WINDOWS,WINDOW_SHA)):
        need(digest(folder/"manifest.json")==pin,"parent manifest")
        m=read(folder/"manifest.json")
        for base,entries in ((folder,m["files"]),(ROOT,m.get("raw",{}))):
            for rel,h in entries.items():
                need(digest(base/rel)==h,"upstream changed: "+rel)
    need(digest(DAY/"development-plan.json")==PLAN,"plan")
    plan=read(DAY/"development-plan.json")
    for rel,h in plan["source_sha256"].items():
        need(digest(ROOT/rel)==h,"source changed: "+rel)
    targets=read(DAY/plan["targets"])["targets_by_unit"]
    with ExitStack() as stack:
        arms={s["arm"]:arm_trace(s,targets[s["unit_id"]][s["public_execution"]["users"][0]],stack) for s in plan["slots"]}
    return dict(plan_sha256=PLAN,source_seals=[LIVE_SHA,WINDOW_SHA],scope="G6 development only; no dispatch",arms=arms)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--emit",action="store_true")
    args=parser.parse_args()
    out=HERE/"feedback-trace.json"
    data=(json.dumps(analyze(),indent=2,allow_nan=False)+"\n").encode()
    if args.emit:
        with out.open("xb") as f: f.write(data)
    else: need(data==out.read_bytes(),"nonreproducible trace")
    print("PASS: two arms, all 16 adaptation events, scores, proposals, versions and withheld evaluation records")
