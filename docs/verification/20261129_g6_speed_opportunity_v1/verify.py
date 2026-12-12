"""Independent readback using the public controller and simulator, not R3 or the scan."""
import argparse
import gzip
import hashlib
import json
import math
from itertools import islice
from pathlib import Path

from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    data=json.loads((args.output/"windows.json").read_bytes())
    root=Path(__file__).resolve().parents[3]
    for base,key in ((root,"local_inputs"),(args.archive,"archive_inputs")):
        for rel,digest in data[key].items():
            assert hashlib.sha256((base/rel).read_bytes()).hexdigest()==digest
    old=json.loads((root/"runs/g6_hold_evidence_v1/as-of.json").read_bytes())["units"]
    total=checked=asked_margin=0
    for user,r in data["units"].items():
        cfg_path,=(args.archive/p for p in data["archive_inputs"] if p.endswith("/"+r["slot"]+"/config.json"))
        cfg=json.loads(cfg_path.read_bytes())
        with gzip.open(cfg_path.with_name("trajectory.jsonl.gz"),"rt") as f:
            frames=list(map(json.loads,islice(f,600)))
        history={int(e["decision_id"].split(":")[-1]):e for e in old[user]["timeline"]}
        eligible=[]
        for tick,w in enumerate(r["windows"]):
            start=5*tick
            total+=1
            source=frames[start]["execution"]
            e=history.get(start,{})
            assert (start,w["observed_dimension"],w["observed_direction"])==(w["frame"],e.get("dimension"),e.get("direction"))
            if start%300>=285:
                assert w["status"]==("delivery_outside_episode" if start%300==285 else "incomplete")
                continue
            checked+=1
            values=source["effective_snapshot"]["values"]
            def controls(amount):
                return dict(values,progress_speed_mps=values["progress_speed_mps"]+amount)
            def first(amount):
                return controller(source["observation"],controls(amount),bias=source["bias_mps2"])
            left,right=first(-.5),first(.5)
            assert left["risk"]["feasibility"]==right["risk"]["feasibility"]=="known_feasible"
            contrast=abs(right["final_accel_mps2"]-left["final_accel_mps2"])
            means=[]
            safe=True
            for amount in (0,.5):
                env=LongitudinalEnv(user_id=cfg["users"][0],initial=cfg["initial"],episode_id=frames[start]["episode_id"],
                    program=cfg["programs"][start//300],source_offset=start//300*300,state=source["outcome"]["before"])
                speeds=[]
                for row in frames[start:start+15]:
                    x=row["execution"]
                    c=controller(env.observation(),controls(amount),bias=x["bias_mps2"])
                    out=env.step(c["final_accel_mps2"])
                    if not amount:
                        assert (c,out)==(x["controller"],x["outcome"])
                    speeds.append(out["after"]["ego_speed_mps"])
                    safe &= (c["risk"]["feasibility"]=="known_feasible" and c["risk"]["validity"]=="valid"
                             and "common_constraint_projection" not in c["intervention_reasons"] and
                             not out["collision"] and not out["terminal"] and 1<speeds[-1]<=30 and
                             abs(out["actual_jerk_mps3"])<=8+1e-9)
                    if out["terminal"]:
                        break
                means.append(sum(speeds)/len(speeds))
            delta=means[1]-means[0]
            eps=8*math.ulp(max(map(abs,means)))
            status=("unsafe_or_unobservable" if not safe else "below_resolution" if abs(delta)<=eps else
                    "wrong_direction" if delta<0 else "window_only" if contrast<.01 else "qualifies")
            assert status==w["status"] and contrast==w["first_tick_contrast_mps2"]
            if safe:
                assert delta==w["response_mps"] and eps==w["epsilon_mps"]
            if status=="qualifies" and w["context"]!=history[r["positive_frame"]]["context"]:
                eligible.append(start)
                if start in history:
                    asked_margin+=e["dimension"]=="following_margin_s"
        assert sorted(eligible)==sorted(r["other_context_scheduled_eligible"]+r["other_context_unscheduled_eligible"])
        swap=r["single_swap"]
        assert swap["add"] in eligible and swap["add"] not in history and swap["remove"] in history
        assert set(swap["schedule"])==set(history)-{swap["remove"]}|{swap["add"]}
        assert r["positive_frame"] in swap["schedule"] and all(b-a>=15 for a,b in zip(swap["schedule"],swap["schedule"][1:]))
    print(json.dumps(dict(ticks=total,paired_windows=checked,other_context_eligible_asked_margin=asked_margin)))


if __name__=="__main__":
    main()
