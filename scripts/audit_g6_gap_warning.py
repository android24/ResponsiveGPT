"""Read-only pre-commit cross-dimension diagnostic for the sealed DQ1 pilot."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import socket
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_g6_planning_rollout import checked, probe
from responsivegpt.application.longitudinal_risk import controller, local_contrasts, DT
from responsivegpt.domain.preference_state import PARAMETERS
from responsivegpt.simulation.feedback_evaluator import DEADZONES
from responsivegpt.simulation.longitudinal_env import bounded_travel

SOURCE = Path("docs/verification/20261129_g6_dimension_query_v1/manifest.json")
SOURCE_SHA = "e09534d09863dab79cef636f7d37d747c38c01d8c4d80bb9278e725bd2b60d94"
DESIGN = Path("docs/verification/20261129_g6_gap_warning_v1/design.md")
DESIGN_SHA = "2af6cf3f623b35dd0d1cbc97277349b48ecdaafbd388d7f04581b254c9354993"
SPEED, GAP = "progress_speed_mps", "following_margin_s"
EPS = 1e-12
STARTS = (0,60,120,180,300,360,420,480)
check = probe.check


def observed_window(e, frame, cutoff, user, version):
    f=e["event"]
    start=e["start"]
    check(start+16<=cutoff and f["user_id"]==user and e["source_version"]==version and
          f["arrived_at_time_s"]==(start+16)/5 and f["observed_at_time_s"]==(start+15)/5 and
          f["target_decision_id"]==f"episode:{start//300}:frame:{start}" and
          (f["scope"],f["kind"],f["source"])==("persistent","behavior_comparison","controlled_simulation") and
          f["direction"] in (-1,1), "bad timed evidence")
    frames=[]
    for i in range(start,start+15):
        x=frame(i)
        s,o=x["snapshot"],x["outcome"]
        check(x["frame"]==i and x["episode"]==f"episode:{start//300}" and
              s["profile_version"]==version and s["source_time_s"]==i/5 and
              s["user_id"]==o["user_id"]==user and s["context_group_id"]==e["context"] and
              o["outcome_time_s"]==(i+1)/5, "foreign or discontinuous observation")
        frames.append(dict(i=i,bias=x["bias"],before=o["before"],after=o["after"],
                           accel=o["executed_accel_mps2"],values=s["values"]))
    return dict(id=f["feedback_id"],dimension=f["dimension"],direction=f["direction"],
                context=e["context"],start=start,frames=frames)


def project(events, frame):
    """Trusted demultiplexer; never forward a score, receipt, held sign, or future sample."""
    check(tuple(e["start"] for e in events)==STARTS,"not the complete DQ1 query schedule")
    admitted={}
    packets=[]
    for e in events:
        f=e["event"]
        if not f or e["ingress"]["status"]!="pending":
            continue
        check(e["ingress"]["reason"]=="validated" and f["feedback_id"] not in admitted,"invalid ingress")
        admitted[f["feedback_id"]]=e
        p=e["review"]["proposal"]
        if p["update_decision"]!="propose_persistent_update" or p["dimension"]!=SPEED:
            continue
        cutoff=e["start"]+16
        user,ver=p["user_id"],p["source_profile_version"]
        ids=p["feedback_ids"]
        check(len(ids)==len(set(ids)) and ids==p["evidence_ids"] and f["feedback_id"] in ids,"proposal references")
        same={k:v for k,v in admitted.items() if v["source_version"]==ver}
        speed=[observed_window(same[k],frame,cutoff,user,ver) for k in ids]
        gaps=[observed_window(v,frame,cutoff,user,ver) for v in same.values() if v["event"]["dimension"]==GAP]
        check(all(w["dimension"]==SPEED for w in speed) and len({w["context"] for w in speed})>=2 and
              p["delta"]==PARAMETERS[SPEED][3]*sum(w["direction"] for w in speed)/len(speed),
              "not a gate-supported speed proposal")
        packets.append(dict(key=p["proposal_id"],user=user,cutoff=cutoff,version=ver,
                            delta=p["delta"],speed=speed,gaps=gaps))
    return packets


def physical(w,user,step):
    """Advance ego only; the lead positions and numeric biases are past observations."""
    seq=w["frames"]
    check(len(seq)==15 and [r["i"] for r in seq]==list(range(w["start"],w["start"]+15)), "incomplete source window")
    first=seq[0]["before"]
    x,v,a=first["ego_x_m"],first["ego_speed_mps"],first["previous_accel_mps2"]
    headways=[]
    safe=True
    prev=None
    for index,r in enumerate(seq):
        b,end=r["before"],r["after"]
        check(prev is None or b==prev,"source state discontinuity")
        prev=end
        vals=dict(r["values"])
        check(vals==seq[0]["values"],"profile changed within evidence window")
        vals[SPEED]+=step
        check(PARAMETERS[SPEED][0]<=vals[SPEED]<=PARAMETERS[SPEED][1], "out-of-range speed")
        obs=dict(user_id=user,source_frame=r["i"],source_time_s=r["i"]/5,gap_m=b["lead_x_m"]-x,
                 ego_speed_mps=v,previous_accel_mps2=a,lead_speed_mps=b["lead_speed_mps"])
        c=controller(obs,vals,bias=r["bias"])
        acc=c["final_accel_mps2"]
        dx,v2=bounded_travel(v,acc)
        a2=(v2-v)/DT
        jerk=(a2-a)/DT
        x,v,a=x+dx,v2,round(a2,12)
        if step==0:
            check((x,v,a,acc)==(end["ego_x_m"],end["ego_speed_mps"],end["previous_accel_mps2"],r["accel"]),
                  "factual integration mismatch")
            if index==0:
                contrast=local_contrasts(obs,vals,bias=r["bias"])[w["dimension"]]
                check(contrast is not None and contrast>=.01,"non-admissible local contrast")
        safe &= (c["risk"]["feasibility"]=="known_feasible" and c["risk"]["validity"]=="valid" and
                 "common_constraint_projection" not in c["intervention_reasons"] and abs(jerk)<=8+1e-9 and
                 end["lead_x_m"]>x and 1<v<=30 and end["terminal"] is None)
        if not safe and step!=0:
            return None
        if v>1:
            headways.append((end["lead_x_m"]-x)/v)
    return sum(headways)/15 if safe else None


def bounds(windows,lo,hi):
    check(lo<=hi and bool(windows),"empty loss domain")
    groups=defaultdict(list)
    points={lo,hi}
    for ctx,old,new in windows:
        groups[ctx].append((old,new))
        points.update(h for h in (old,new) if lo<h<hi)
    # Each absolute loss is linear between its two headway breakpoints.
    vals=[sum(sum((abs(new-t)-abs(old-t))/2.5 for old,new in pairs)/len(pairs)
              for pairs in groups.values())/len(groups) for t in sorted(points)]
    return min(vals),max(vals)


def classify(low,high):
    if low>EPS:
        return "warn"
    if high < -EPS:
        return "lower"
    return "neutral" if low>=-EPS and high<=EPS else "abstain"


def predict(p):
    check(all(w["start"]+16<=p["cutoff"] for w in p["speed"]+p["gaps"]),"future evidence")
    lo,hi=PARAMETERS[GAP][:2]
    rows=[]
    def abstain(reason):
        return dict(signal="abstain",reason=reason,windows=rows,range_s=[lo,hi],loss_bounds=None)
    for w in p["gaps"]:
        h=physical(w,p["user"],0.)
        if h is None:
            return abstain("unqualified_headway_window")
        if w["direction"]>0:
            lo=max(lo,h+DEADZONES[GAP])
        else:
            hi=min(hi,h-DEADZONES[GAP])
    if lo>hi:
        return abstain("inconsistent_headway_evidence")
    for w in p["speed"]:
        base,alt=[physical(w,p["user"],d) for d in (0.,p["delta"])]
        rows.append(dict(start=w["start"],context=w["context"],before_s=base,proposed_s=alt,
                         change_s=alt-base if None not in (base,alt) else None))
    if any(r["change_s"] is None for r in rows):
        return abstain("unqualified_physical_window")
    low,high=bounds([(r["context"],r["before_s"],r["proposed_s"]) for r in rows],lo,hi)
    signal=classify(low,high)
    return dict(signal=signal,reason="target_ambiguous" if signal=="abstain" else "uniform_over_target_interval",
                windows=rows,range_s=[lo,hi],loss_bounds=[low,high])


def readback(record,predictions):
    rows={}
    for unit,u in record["units"].items():
        dq,p1=u["arms"]["DQ1"],u["arms"]["P1"]
        commits=[e["review"]["proposal"] for e in dq["events"] if e["review"] and e["review"]["receipt"].get("persistent_changed")]
        pred=predictions[unit]
        check(set(pred)=={p["proposal_id"] for p in commits} and p1["version"]==0 and
              dq["version"]==len(commits)<=1,"freeze not attributable to a single proposal")
        check(all(p["dimension"]==SPEED for p in commits) and dq["values"]==dict(p1["values"],
              progress_speed_mps=p1["values"][SPEED]+sum(p["delta"] for p in commits)), "confounded profile")
        windows=[]
        for l,r in zip(dq["score"]["windows"],p1["score"]["windows"],strict=True):
            check(l["window_s"]==r["window_s"] and l["status"]==r["status"]=="observed","unpaired freeze window")
            windows.append(l["raw_behavior"]["losses"][GAP]-r["raw_behavior"]["losses"][GAP])
        change=sum(windows)/len(windows)
        check(len(windows)==2 and change==u["dq1_minus_p1"]["dimension_delta"][GAP],"freeze readback differs")
        signal=next(iter(pred.values()))["signal"] if pred else "no_proposal"
        rows[unit]=dict(signal=signal,frozen_window_deltas=windows,frozen_headway_loss_delta=change,
                        actual="higher" if change>EPS else "lower" if change < -EPS else "neutral")
    active=[r for r in rows.values() if r["signal"]!="no_proposal"]
    decisive=[r for r in active if r["signal"]!="abstain"]
    harm=[r for r in active if r["actual"]=="higher"]
    return dict(units=rows,proposals=len(active),warnings=sum(r["signal"]=="warn" for r in active),
                abstentions=len(active)-len(decisive),decisive_accuracy=(
                    sum(("higher" if r["signal"]=="warn" else r["signal"])==r["actual"] for r in decisive)/len(decisive)
                    if decisive else None),actual_harms=len(harm),warned_harms=sum(r["signal"]=="warn" for r in harm))


def run(out):
    sources={}
    tree={str(p.relative_to(probe.ROOT)):probe.digest(p) for p in (probe.ROOT/"src/responsivegpt").rglob("*.py")}
    check(probe.content_hash(tree)==probe.SOURCE_SHA,"physics implementation changed")
    checked(probe.ROOT,DESIGN,DESIGN_SHA,sources)
    m=json.loads(checked(probe.ROOT,SOURCE,SOURCE_SHA,sources).read_bytes())
    def member(name):
        path="runs/g6_dimension_query_v1/"+name
        return checked(probe.ROOT,Path(path),m["raw"][path],sources)
    source=member("results.json")
    events={k:u["arms"]["DQ1"]["events"] for k,u in json.loads(source.read_bytes())["units"].items()}
    frames=defaultdict(dict)
    with gzip.open(member("frames.jsonl.gz"),"rt") as stream:
        for x in map(json.loads,stream):
            if x["arm"]=="DQ1" and x["frame"]<600:
                check(x["frame"] not in frames[x["unit"]],"duplicate adaptation frame")
                frames[x["unit"]][x["frame"]]=x
    check(set(frames)==set(events)=={"0002","0003","0007"},"unexpected cohort")
    packets={u:project(es,frames[u].__getitem__) for u,es in events.items()}
    probe.save_new(out/"packets.json",packets)
    serialized=json.loads((out/"packets.json").read_bytes())
    predictions={u:{p["key"]:dict(cutoff=p["cutoff"],delta=p["delta"],admitted_headway=len(p["gaps"]),
                                  **predict(p)) for p in ps} for u,ps in serialized.items()}
    probe.save_new(out/"predictions.json",predictions)
    result=readback(json.loads(source.read_bytes()),json.loads((out/"predictions.json").read_bytes()))
    result.update(sources=sources,source_tree=probe.SOURCE_SHA,model_calls=0,additional_feedback=0,
                  predictions_sha256=probe.digest(out/"predictions.json"),packets_sha256=probe.digest(out/"packets.json"))
    probe.save_new(out/"evaluation.json",result)
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    out=parser.parse_args(argv).output.resolve()
    for folder in ("docs/verification","runs/g6_dimension_query_v1"):
        check(probe.ROOT/folder not in (out,*out.parents),"cannot write into sealed input")
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    with patch.object(socket,"socket",side_effect=AssertionError("offline only")) as guard:
        r=run(out)
        guard.assert_not_called()
    print(json.dumps({k:v for k,v in r.items() if k not in ("sources","source_tree")},sort_keys=True))


if __name__=="__main__":
    main()
