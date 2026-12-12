"""Independently integrate frames, reconstruct signs and re-score the frozen arms."""
import argparse
from collections import defaultdict
import gzip
import hashlib
import json
import math
from pathlib import Path

from responsivegpt.application.longitudinal_risk import controller, local_contrasts
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    record=json.loads((a.output/"results.json").read_bytes())
    trace=a.output/"frames.jsonl.gz"
    assert hashlib.sha256(trace.read_bytes()).hexdigest()==record["frames_sha256"]
    root=Path(__file__).resolve().parents[3]
    for base,key in ((root,"local_inputs"),(a.archive,"archive_inputs")):
        for rel,sha in record[key].items():
            assert hashlib.sha256((base/rel).read_bytes()).hexdigest()==sha
    groups=defaultdict(list)
    with gzip.open(trace,"rt") as f:
        for row in map(json.loads,f):
            groups[row["unit"],row["arm"]].append(row)
    n=answers=changes=windows=0
    gap,speed,jerk="following_margin_s","progress_speed_mps","comfort_jerk_mps3"
    for uid,r in record["units"].items():
        def source(name):
            rel,=(p for p in record["archive_inputs"] if p.endswith("/"+r["slot"]+"/"+name))
            return json.loads((a.archive/rel).read_bytes())
        cfg=source("config.json")
        user,=cfg["users"]
        target=source("evaluation/targets.json")["targets"][user]
        test_initial=source("study.json")["evaluation_initial"]
        for arm,arm_result in r["arms"].items():
            rows=groups.pop((uid,arm))
            assert len(rows)==900
            start_profile=dict(rows[0]["snapshot"]["values"])
            updates={}
            for idx,e in enumerate(arm_result["events"]):
                start=e["start"]
                assert start==(0,60,120,180,300,360,420,480)[idx]
                outs=[v["outcome"] for v in rows[start:start+15]]
                v=[o["after"]["ego_speed_mps"] for o in outs]
                obs={speed:sum(v)/15,jerk:math.sqrt(sum(o["actual_jerk_mps3"]**2 for o in outs)/15),
                     gap:sum((o["after"]["lead_x_m"]-o["after"]["ego_x_m"])/vel for o,vel in zip(outs,v))/15}
                signed={k:target[k]-val for k,val in obs.items()}
                mag={k:(max(0,-d) if k==jerk else abs(d))/(.5 if k==speed else .1) for k,d in signed.items()}
                dim=min(mag,key=lambda k:(-mag[k],k)) if arm=="P1" else (gap,speed,jerk,speed)[idx%4]
                sign=(1 if signed[dim]>0 else -1) if mag[dim]>1+1e-12 else 0
                f=e["event"]
                assert (dim,sign,(start+16)/5)==(f["dimension"],f["direction"],f["arrived_at_time_s"])
                first=rows[start]
                contrast=local_contrasts(first["outcome"]["observation"],first["snapshot"]["values"],bias=first["bias"])[dim]
                assert e["ingress"]["status"]==("no_change" if not sign else "held" if contrast is None or contrast<.01 else "pending")
                proposal=e["review"]
                if proposal and proposal["receipt"].get("persistent_changed"):
                    ids=proposal["proposal"]["feedback_ids"]
                    support=[v for v in arm_result["events"][:idx+1] if v["event"]["feedback_id"] in ids]
                    assert len(support)==len(ids) and len(set(v["context"] for v in support))>=2
                    assert all(v["event"]["dimension"]==dim and v["source_version"]==e["source_version"] for v in support)
                    delta=(.5 if dim==speed else .1)*sum(v["event"]["direction"] for v in support)/len(support)
                    assert delta==proposal["proposal"]["delta"]
                    updates[start+16]=(dim,delta)
                    changes+=1
                answers+=1
            freeze_rows=[]
            version=0
            for i,row in enumerate(rows):
                if i%300==0:
                    env=LongitudinalEnv(user_id=user,episode_id=f"episode:{i//300}",program=cfg["programs"][i//300],
                        source_offset=i,initial=cfg["initial"] if i<600 else test_initial)
                if i in updates:
                    dim,delta=updates[i]
                    start_profile[dim]+=delta
                    version+=1
                snap=row["snapshot"]
                assert (row["frame"],snap["values"],snap["profile_version"],snap["context_group_id"])==(i,start_profile,version,env.context_group_id)
                c=controller(env.observation(),start_profile,bias=row["bias"])
                out=env.step(c["final_accel_mps2"])
                assert out==row["outcome"] and c["risk"]==row["risk"]
                if i>=600:
                    assert row["bias"]==0.
                    freeze_rows.append(dict(source_frame=i,episode_id=row["episode"],execution=dict(
                        risk=c["risk"],controller=c,outcome=out,observation=out["observation"],
                        decision_result=dict(compliance=row["compliance"]))))
                n+=1
            score=score_frozen_phase(user,freeze_rows,targets={user:target},initial_gap_m=test_initial["gap_m"])
            assert score==arm_result["score"] and arm_result["values"]==start_profile
            windows+=len(score["windows"])
        assert r["dq1_minus_p1"]["delta"]==r["arms"]["DQ1"]["score"]["value"]-r["arms"]["P1"]["score"]["value"]
    assert not groups
    print(json.dumps(dict(physics_frames=n,simulated_answers=answers,profile_updates=changes,frozen_scoring_windows=windows)))


if __name__=="__main__":
    main()
