"""Post-exit audit of the two signed, disclosed engineering runs. No launch or model calls."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

from responsivegpt.application.longitudinal_risk import controller
from scripts import g6_dev05_research_entry as entry

require, read = entry.require, entry.owner.receipt.read


def record(path):
    return json.loads(read(path))


def inspect(root, *, workload=entry.supervisor.ADAPTIVE_ENTRY):
    opening = record(root/"evaluator-opening.json")
    run = opening["run_id"]
    require(opening["purpose"]==workload and root.name in entry.supervisor.isolated_slots(workload) and opening["slot"]==root.name and
            opening["commitment"]==entry.frame.SUBSTITUTES[entry.ports.UNIT], "wrong workload")
    packet = record(root.parent.parent/(root.name+".sdk-probe.json"))
    key = bytes.fromhex(opening["key"])
    entry.owner.check_signature(bytes.fromhex(packet["anchors"]["authority_key"]),entry.DOMAIN+entry.owner.encode(opening),
                                read(root/"evaluator-opening.sig"))
    summary = entry.loop.reconcile(root,entry.private_folder(root,run),opening,key)
    capsule = record(root/"freeze-capsule.json")
    require(capsule["run_id"]==run and capsule["writer_token_revoked"] and capsule["source_frame"]==600 and
            capsule["preference_store_sha256"]==entry.loop.sha(root/"preferences.sqlite") and
            summary["frozen_checks"]==300, "freeze mismatch")
    uid = opening["user"]
    with entry.supervisor.connection(root/"preferences.sqlite") as db:
        versions = {v:(json.loads(b),h) for v,b,h in db.execute(
            "SELECT version,body,content_hash FROM versions WHERE user_id=?",(uid,))}
        feedback = {fid:dict(status=s,reason=r,version=v,arrival=json.loads(b)["arrived_at_time_s"])
                    for fid,s,r,v,b in db.execute("SELECT feedback_id,status,reason,consumed_version,body "
                    "FROM feedback WHERE user_id=?",(uid,))}
        commits = [json.loads(b) for b, in db.execute("SELECT body FROM audits WHERE user_id=? "
                   "AND action='proposal_committed' ORDER BY sequence",(uid,))]
    require({x["feedback_id"] for x in summary["arrivals"]}==set(feedback), "unmatched feedback")
    transitions = {}
    for c in commits:
        p,r = c["proposal"],c["result"]
        if not r.get("persistent_changed"):
            continue
        v,ids = r["profile_version"],r["feedback_ids"]
        old,new = versions[v-1][0],versions[v][0]
        dim = p["dimension"]
        require(v not in transitions and p["source_profile_version"]==v-1 and ids==p["feedback_ids"] and ids and
                all(feedback[i]["version"]==v and feedback[i]["status"]=="committed" for i in ids) and
                {k for k in old if old[k]!=new[k]}=={dim} and abs(new[dim]-old[dim]-p["delta"])<1e-9,
                "unmatched preference write")
        transitions[v] = dict(version=v,dimension=dim,before=old[dim],after=new[dim],feedback_ids=ids,
                              first_used_frame=None)
    require(set(versions)=={0,*transitions}, "version without a committed transition")
    by_phase = {name:Counter() for name in ("adaptation","frozen")}
    examples,actions,frozen = {},[],[]
    with gzip.open(root/"trajectory.jsonl.gz","rt") as trace:
        for i,line in enumerate(trace):
            row = json.loads(line)
            ex = row["execution"]
            snap = ex["effective_snapshot"]
            v = snap["profile_version"]
            require(snap["user_id"]==uid and snap["profile_hash"]==versions[v][1] and
                    ex["decision_result"]["snapshot_hash"]==snap["effective_hash"], "foreign action snapshot")
            actions.append(ex["outcome"]["actual_accel_mps2"])
            if i>=600:
                require(v==max(versions),"frozen profile changed")
                frozen.append(row)
            phase = "frozen" if i>=600 else "adaptation"
            if v==0:
                continue
            step = transitions[v]
            if step["first_used_frame"] is None:
                step["first_used_frame"]=i
            require(all(feedback[f]["arrival"]<=snap["source_time_s"] for f in step["feedback_ids"]),
                    "action used future feedback")
            counts = by_phase[phase]
            counts["uses_updated_version"]+=1
            if snap["values"]!=versions[v][0] or ex["risk"]["validity"]!="valid":
                counts["not_comparable"]+=1
                continue
            obs,bias = ex["observation"],ex["bias_mps2"]
            actual = controller(obs,snap["values"],bias=bias)
            prior = controller(obs,versions[v-1][0],bias=bias)
            require(abs(actual["final_accel_mps2"]-ex["outcome"]["executed_accel_mps2"])<1e-9,
                    "recomputed command differs from executed command")
            counts["comparable"]+=1
            changed = abs(actual["final_accel_mps2"]-prior["final_accel_mps2"])>1e-9
            counts["changed_executed_command"]+=int(changed)
            if changed and phase not in examples:
                examples[phase]=dict(frame=i,previous_version_same_state=prior["final_accel_mps2"],
                    executed=actual["final_accel_mps2"],observed_accel=actions[-1])
    export = entry.frame.verify(key,record(entry.private_folder(root,run)/"frozen.json"))
    goal = {uid:dict(following_margin_s=3.123456,comfort_jerk_mps3=1.234567,progress_speed_mps=20.123456)}
    study = record(root/"study.json")
    require(export["score"]==entry.frame.report_phase(uid,frozen,goal,study["evaluation_initial"]["gap_m"]),
            "independent frozen windows differ")
    return dict(run_id=run,source_frames=len(actions),feedback=feedback,updates=list(transitions.values()),
                phase_counts=by_phase,examples=examples,frozen_feedback_withheld=export["frozen_feedback_withheld"],
                comparable_input=[opening["user"],opening["commitment"],study["phases"],study["evaluation_initial"],
                                  {k:record(root/"config.json")[k] for k in ("initial","programs","run_limits")}]), actions


def report(batch):
    rows = record(batch/"batch-status.json")["runs"]
    require(len(rows)==10 and [r["status"] for r in rows]==["COMPLETED"]*5+["NOT_STARTED_OUT_OF_SCOPE"]*5 and
            [r["local_workload"] for r in rows[:5]]==["isolated_study"]+["transport_check_only"]*3+
            ["isolated_study"], "incomplete disclosed test batch")
    (fixed,a),(full,b) = [inspect(batch/"runs"/rows[i]["slot_id"]) for i in (0,4)]
    require(fixed.pop("comparable_input")==full.pop("comparable_input") and not fixed["updates"],
            "unmatched control")
    diffs = [i for i,(x,y) in enumerate(zip(a,b,strict=True)) if abs(x-y)>1e-9]
    return dict(fixed=fixed,full=full,paired_actual_accel_different_frames=len(diffs),
                paired_first_actual_difference=next(iter(diffs),None),external_requests=0,research_slots=0,
                scientific_support="NOT_EVALUATED")


if __name__=="__main__":
    print(json.dumps(report(Path(sys.argv[1]).resolve()),indent=2,sort_keys=True))
