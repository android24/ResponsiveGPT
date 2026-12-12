"""Inspect sealed s01/s02 only. Never instantiate an agent, simulator or responder."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean

from responsivegpt.domain.preference_state import content_hash
from responsivegpt.evaluation.g6_sc1_batch import body, read, rows
from responsivegpt.simulation.feedback_evaluator import DEADZONES
from scripts.audit_g6_sc1_admission import check_member, require, sha

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PARENT = ROOT/"docs/verification/20261205_g6_commit_permission_registered_v1"
BATCH = ROOT/"runs/g6_commit_permission_speed_v1"
H, J, V = "following_margin_s", "comfort_jerk_mps3", "progress_speed_mps"
STARTS = (0,60,120,180,300,360,420,480)


def differences(obs, target):
    # Positive means the observed quantity is above the evaluator target.
    residual = {k:obs[k]-target[k] for k in (H,J,V)}
    normalized = {k:(max(0,d) if k==J else abs(d))/DEADZONES[k] for k,d in residual.items()}
    return residual, normalized


def inspect_arm(slot):
    root = BATCH/slot
    report = read(BATCH/(slot+"-review.json"))
    for name in ("evaluation/targets.json","config.json","execution.sqlite","evaluation/scores.sqlite",
                 "slow.sqlite","preferences.sqlite","cw1.json","candidate-windows.json","run_identity.json"):
        check_member(root,name,report["raw"][name])
    user, = read(root/"config.json")["users"]
    profile = read(root/"config.json")["initial_preferences"][user]
    target = read(root/"evaluation/targets.json")["targets"][user]
    gate = read(root/"cw1.json")
    request, answer = gate["request"],gate["answer"]
    require(request["run_id"]==report["run_id"] and report["prefix"]["cut"]==900 and
            report["first_proposal"] is None and report["frozen_state"]["version"]==0,"not the owned no-write pair")
    def phases(phase):
        return {r["frame_id"]:body(r) for r in rows(root/"execution.sqlite",
                f"SELECT * FROM phases WHERE frame_id<600 AND phase='{phase}' ORDER BY frame_id")}
    outcomes, checks = phases("outcome"), phases("checked")
    scores = {r["decision_id"]:body(r) for r in rows(root/"evaluation/scores.sqlite","SELECT * FROM receipts")}
    events = {r["feedback_id"]:body(r) for r in rows(root/"evaluation/scores.sqlite","SELECT * FROM deliveries")}
    ledger = {r["feedback_id"]:r for r in rows(root/"preferences.sqlite","SELECT * FROM feedback")}
    qualification = read(root/"candidate-windows.json")["qualifications"]
    windows = []
    for f in STARTS:
        did=f"episode:{f//300}:frame:{f}"
        is_p2 = f == request["slot"]
        fid = ("P2:" if is_p2 else "P1:")+did
        snap = checks[f]["effective_snapshot"]
        event = events[fid]
        physical = [outcomes[i]["execution"]["outcome"] for i in range(f,f+15)]
        require(all(r["user_id"]==user and r["episode_id"]==did.rsplit(":frame:",1)[0] and
                    r["outcome_time_s"]==(i+1)/5 for i,r in enumerate(physical,f)), "foreign or incomplete window")
        observed = {
            H:mean((r["after"]["lead_x_m"]-r["after"]["ego_x_m"])/r["after"]["ego_speed_mps"] for r in physical),
            V:mean(r["after"]["ego_speed_mps"] for r in physical),
            J:math.sqrt(mean(r["actual_jerk_mps3"]**2 for r in physical))}
        receipt = scores[did]
        score = receipt["score"]
        require(score["total_count"]==score["valid_count"]==15 and score["status"]=="observed" and
                all(math.isclose(observed[k],score["observed"][k],rel_tol=0,abs_tol=1e-12) for k in observed)
                and receipt["source_snapshot_hash"]==snap["effective_hash"] and snap["values"]==profile,
                "source outcome/score mismatch")
        require(body(ledger[fid])==event and event["arrived_at_time_s"]==(f+16)/5 and
                event["observed_at_time_s"]==(f+15)/5 and event["target_decision_id"]==did, "delivery mismatch")
        residual,norm=differences(observed,target)
        row=dict(frame=f,feedback_id=fid,arrival_s=event["arrived_at_time_s"],
                 available_at_reservation=event["arrived_at_time_s"]<=request["at_s"],
                 context=snap["context_group_id"],observed=observed,evaluator_only_observed_minus_target=residual,
                 physical_signature=content_hash([[r["before"],r["after"],r["actual_accel_mps2"],r["actual_jerk_mps3"],
                                                   r["lead_actual_accel_mps2"]] for r in physical]),
                 delivered_dimension=event["dimension"],delivered_direction=event["direction"],
                 ledger_status=ledger[fid]["status"],ledger_reason=ledger[fid]["reason"])
        if not is_p2:
            order=sorted(norm,key=lambda k:(-norm[k],k))
            k=order[0]
            direction=0 if norm[k]<=1+1e-12 else -1 if k==J or residual[k]>0 else 1
            q=qualification[fid]
            require((k,direction)==(event["dimension"],event["direction"]) and content_hash(q["result"])==q["result_hash"]
                    and q["result"]["coordinate"]==k and q["result"]["direction"]==direction,"P1 selection/qualification")
            row.update(evaluator_only_normalized=norm,ranking=order,winner_gap=norm[k]-norm[order[1]],
                       qualification=q["result"]["status"],in_request=fid in request["evidence"])
        else:
            k=request["dimension"]
            diff=target[k]-profile[k]
            direction=0 if abs(diff)<=DEADZONES[k]+1e-12 else 1 if diff>0 else -1
            require(answer["digest"]==content_hash(event) and answer["id"]==fid and
                    (k,direction)==(event["dimension"],event["direction"]) and answer["sign"]==direction,"P2 setting vs actual")
        windows.append(row)
    require(set(ledger)=={w["feedback_id"] for w in windows},"wrong enrollment")

    tasks=[]
    for row in rows(root/"slow.sqlite","SELECT * FROM tasks WHERE kind='preference'"):
        task=body(row)
        p=task["payload"]
        t=task["snapshot"]["source_time_s"]
        ids=[]
        for item in p["evidence"]:
            signal=item["feedback"]
            fid=signal["feedback_id"]
            # The task uses a projection of the delivered event, not the full evaluator receipt.
            require(signal=={k:events[fid][k] for k in signal} and
                    item["feedback_hash"]==content_hash(events[fid]) and
                    item["window_qualification"]["result_hash"]==qualification[fid]["result_hash"] and
                    signal["arrived_at_time_s"]<=t,"foreign/future slow evidence")
            ids.append(fid)
        reason=p["required_conclusions"]
        require(reason["feedback_ids"]==ids, "unbound eligibility reason")
        tasks.append(dict(at_s=t,ids=ids,contexts=sorted({i["original_snapshot"]["context_group_id"] for i in p["evidence"]}),
                          eligibility=reason["eligibility"],permitted=p["permitted_proposal"]["update_decision"],
                          collected=json.loads(row["result"])["status"]))
    tasks.sort(key=lambda r:r["at_s"])
    at, = [r for r in tasks if r["at_s"]==request["at_s"]]
    require(sorted(at["ids"])==request["evidence"] and len(at["contexts"])>=2 and
            at["eligibility"]=="long_term_setting_not_confirmed" and at["permitted"]=="hold","request not bound to task")
    return dict(profile=profile,target_evaluator_only=target,windows=windows,slow_tasks=tasks,
                request={k:v for k,v in request.items() if k!="run_id"},answer=answer)


def run():
    inventory=PARENT/"SHA256SUMS"
    require(sha(inventory)=="5536c55f03f6e4ca4295a4f2dad1cae0cecc6b1c94a61b75f98640a821647d6c","changed parent")
    for line in inventory.read_text().splitlines():
        h,name=line.split(None,1)
        check_member(ROOT,name,h)
    a,b=map(inspect_arm,("s01","s02"))
    require(a==b,"low-goal arms disagree; not two independent samples")
    pre=[w for w in a["windows"] if w["available_at_reservation"]]
    p1=[w for w in a["windows"] if w["feedback_id"].startswith("P1:")]
    physical={}
    for w in p1:
        physical.setdefault(w["physical_signature"],[]).append(w["frame"])
    return dict(scope="post-hoc read-only low-goal source audit",parent_manifest_sha256=sha(inventory),
                verified_slots=["s01","s02"],p1_windows=len(p1),p1_at_reservation=len(pre),
                speed_feedback_at_reservation=sum(w["delivered_dimension"]==V for w in pre),
                p1_windows_above_speed_target=sum(w["evaluator_only_observed_minus_target"][V]>0 for w in p1),
                repeated_physical_windows=[v for v in physical.values() if len(v)>1],**a)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("record","check"))
    args=p.parse_args()
    result=run()
    path=HERE/"audit.json"
    if args.mode=="record":
        with path.open("x") as out:
            json.dump(result,out,sort_keys=True,indent=2,allow_nan=False)
            out.write("\n")
    else:
        require(read(path)==result,"audit drift")
    print("Low goal:", result["p1_windows"], "P1;",result["p1_at_reservation"],"at reservation;",
          result["speed_feedback_at_reservation"],"speed messages then; physical duplicates:",result["repeated_physical_windows"])
