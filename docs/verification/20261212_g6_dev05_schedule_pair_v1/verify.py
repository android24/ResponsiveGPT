"""Reconstruct exposures, version transitions, typed P1 feedback and frozen scores from raw frames."""
from collections import Counter,defaultdict
import csv
import json
from math import isclose,sqrt
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from run import HERE,PIN,compare,require,run,sha
from responsivegpt.application.longitudinal_risk import context_group_id


def close(a,b):
    require(isclose(a,b,rel_tol=0,abs_tol=1e-9),"independent numeric check")


def behavior(rows):
    return dict(progress_speed_mps=mean(float(r["speed"]) for r in rows),
                following_margin_s=mean(float(r["gap"])/float(r["speed"]) for r in rows),
                comfort_jerk_mps3=sqrt(mean(float(r["jerk"])**2 for r in rows)))


def hashes(spec):
    v,gap=spec
    return context_group_id("constant",dict(ego_speed_mps=v,lead_speed_mps=v,gap_m=gap,previous_accel_mps2=0))


def verify():
    out=HERE/"output"
    p=json.loads((HERE/"protocol.json").read_text())
    runs=json.loads((out/"runs.json").read_text())
    summary=json.loads((out/"summary.json").read_text())
    require(sha(HERE/"protocol.json")==summary["protocol_sha256"]==PIN and
            all(sha(out/k)==v for k,v in summary["outputs"].items()),"source artifacts")
    frames=defaultdict(list)
    with (out/"frames.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            frames[int(r["unit"]),r["order"],r["phase"]].append(r)
            require(r["valid"]=="valid" and r["feasible"]=="known_feasible" and
                    r["compliance"]=="compliant" and r["collision"]=="False","physical failure")
    require(len(runs)==16 and len(frames)==48,"roster")
    values={}
    signals={}
    second={}
    for run_record in runs:
        unit,order=run_record["unit"],run_record["order"]
        k,v=p["evaluator_only_targets"][unit]
        target={**p["neutral"],k:v}
        adapt=frames[unit,order,"adapt"]
        require([int(r["source_frame"]) for r in adapt]==list(range(600)),"adaptation clock")
        for i,g in enumerate(order):
            block=adapt[i*150:(i+1)*150]
            require([int(r["local_step"]) for r in block]==list(range(1,151)) and
                    {r["context"] for r in block}=={hashes(p["contexts"][g])},"context reset or relabel")
        events=run_record["events"]
        require([r["start"] for r in events]==[b*150+q for b in range(4) for q in (0,60)],"query clock")
        commits={}
        question_ids={}
        for e in events:
            start=e["start"]
            event=e["event"]
            require(e["arrival"]==start+16 and event["observed_at_time_s"]==(start+15)/5 and
                    event["arrived_at_time_s"]==(start+16)/5,"feedback time")
            o=behavior(adapt[start:start+15])
            j="comfort_jerk_mps3"
            normalized={d:(max(0,x-target[d]) if d==j else abs(x-target[d]))/
                          (.5 if d=="progress_speed_mps" else .1) for d,x in o.items()}
            dim=min(normalized,key=lambda d:(-normalized[d],d))
            direction=(1 if o[dim]<target[dim] and dim!=j else -1) if normalized[dim]>1+1e-12 else 0
            require((event["dimension"],event["direction"])==(dim,direction),"typed P1 disagreement")
            question_ids[event["feedback_id"]]=e
            if e["permitted"]:
                votes=[question_ids[fid] for fid in e["ids"]]
                require(len({w["context"] for w in votes})>=2 and
                        all(w["origin_version"]==e["origin_version"] and w["event"]["dimension"]==dim
                            and w["window_status"]=="informative" for w in votes)
                        and abs(mean(w["event"]["direction"] for w in votes))>=.5,"unqualified permission")
                require(e["committed"] and e["receipt"]["persistent_changed"],"uncommitted proposal")
                commits[e["arrival"]]=e
        version=0
        for frame,r in enumerate(adapt):
            version+=int(frame in commits)
            require(int(r["version"])==version,"new version not executed")
        second[unit,order]=version>=2
        signals[unit,order]=[e["event"] for e in events]
        for label,spec in p["frozen"].items():
            rows=frames[unit,order,label]
            require([(int(r["source_frame"]),int(r["local_step"])) for r in rows]==
                    [(600+i,i+1) for i in range(300)] and all(r["context"]==hashes(spec) and
                    int(r["version"])==version and r["profile_hash"]==run_record["final"]["content_hash"]
                    for r in rows),"freeze leakage or clock drift")
            losses=[]
            for (lo,hi),w in zip(((3,12),(42,57)),run_record["scores"][label]["windows"],strict=True):
                window=[r for r in rows if lo*5<=int(r["local_step"])<hi*5]
                require(len(window)==(hi-lo)*5 and all(r["projected"]=="False" for r in window),
                        "unobservable frozen window")
                data=behavior(window)
                loss={d:(max(0,x-target[d]) if d==j else abs(x-target[d]))/
                      (20 if d=="progress_speed_mps" else 2.5) for d,x in data.items()}
                for d in data:
                    close(data[d],w["raw_behavior"]["observed"][d])
                    close(loss[d],w["raw_behavior"]["losses"][d])
                losses.append(mean(loss.values()))
                close(losses[-1],w["preference_loss"])
            values[unit,order,label]=mean(losses)
            close(mean(losses),run_record["scores"][label]["preference_loss"])
    d=[]
    for pair in summary["pairs"]:
        u,a,b=pair["unit"],pair["blocked"],pair["interleaved"]
        require(pair["new_second"]==(second[u,b] and not second[u,a]),"opportunity count")
        for label in p["frozen"]:
            diff=values[u,b,label]-values[u,a,label]
            close(diff,pair["loss_delta"][label])
            d.append(diff)
    close(mean(d),summary["mean_delta"])
    orders=[s for pair in p["matched_orders"] for s in pair]
    equivalences=[(a,b) for a in range(4) for b in range(a+1,4)
                  if all(signals[a,s]==signals[b,s] for s in orders)]
    print("Identical complete P1 event streams in all four orders (target indices):",equivalences)
    for altered in (runs[:-1],runs+[runs[0]],[{**runs[0],"error":"injected incomplete"},*runs[1:]]):
        require(compare(p,altered)["status"]=="INCONCLUSIVE","invalid sample accepted")
    with TemporaryDirectory() as tmp:
        replica=Path(tmp)/"replica"
        run(replica)
        require(all(sha(replica/k)==sha(out/k) for k in (*summary["outputs"],"summary.json")),
                "nonidentical replay")
    print("PASS: paired exposure, physical scores, P1, version changes and byte-identical offline replay")


if __name__=="__main__":
    verify()
