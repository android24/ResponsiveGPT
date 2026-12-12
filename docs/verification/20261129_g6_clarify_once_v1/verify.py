"""Independent reconstruction of the query clock, responses, physics and frozen losses."""
import argparse
from collections import defaultdict
import gzip
import hashlib
import json
import math
from pathlib import Path

from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=json.loads((a.output/"results.json").read_bytes())
    root=Path(__file__).resolve().parents[3]
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    for base,key in ((root,"local_inputs"),(a.archive,"archive_inputs")):
        for path,sha in result[key].items():
            assert digest(base/path)==sha
    assert digest(a.output/"frames.jsonl.gz")==result["frames_sha256"]
    frames=defaultdict(list)
    with gzip.open(a.output/"frames.jsonl.gz","rt") as f:
        for r in map(json.loads,f):
            frames[r["unit"],r["arm"]].append(r)
    n=scored=answers=scans=0
    gap,speed,jerk="following_margin_s","progress_speed_mps","comfort_jerk_mps3"
    for uid,u in result["units"].items():
        def raw(name):
            path,=(s for s in result["archive_inputs"] if s.endswith("/"+u["slot"]+"/"+name))
            return json.loads((a.archive/path).read_bytes())
        cfg=raw("config.json")
        user,=cfg["users"]
        target=raw("evaluation/targets.json")["targets"][user]
        initial=raw("study.json")["evaluation_initial"]
        trajectories={}
        for arm,v in u["arms"].items():
            rows=frames.pop((uid,arm))
            assert [r["frame"] for r in rows]==list(range(900))
            vals=dict(rows[0]["snapshot"]["values"])
            version=0
            reviews=(v["reviews"] if arm!="DQ1" else [dict(frame=e["start"]+16,submitted=e["review"]["proposal"],
                     receipt=e["review"]["receipt"]) for e in v["events"] if e["review"]])
            updates=defaultdict(list)
            for rev in reviews:
                if rev["receipt"].get("persistent_changed"):
                    updates[rev["frame"]].append(rev["submitted"])
            asks=v["events"]
            assert len(asks)==8
            slots=(0,60,120,180,300,360,420,480)
            for e,due in zip(asks,slots,strict=True):
                start=e["start"]
                changed=e.get("clarification",False)
                assert start<=due and (start==due or changed) and e.get("reserved",start)==due
                dim=gap if changed else (gap,speed,jerk,speed)[slots.index(due)%4]
                o=[r["outcome"] for r in rows[start:start+15]]
                actual={speed:sum(x["after"]["ego_speed_mps"] for x in o)/15,
                        gap:sum((x["after"]["lead_x_m"]-x["after"]["ego_x_m"])/x["after"]["ego_speed_mps"] for x in o)/15,
                        jerk:math.sqrt(sum(x["actual_jerk_mps3"]**2 for x in o)/15)}[dim]
                diff=target[dim]-actual
                excess=(max(0,-diff) if dim==jerk else abs(diff))/(.5 if dim==speed else .1)
                direction=(1 if diff>0 else -1) if excess>1+1e-12 else 0
                f=e["event"]
                assert (f["direction"],f["dimension"],f["arrived_at_time_s"])==(direction,dim,(start+16)/5)
                answers+=1
                if changed:
                    locked=min(r["frame"] for r in reviews if r["signal"]=="abstain")
                    prior=max(other["start"] for other in asks if other["start"]<start)
                    ticks=list(range(5*((max(locked,prior+16)+4)//5),start+1,5))
                    assert [r["frame"] for r in v["scans"]]==ticks
                    for i in ticks:
                        rr=rows[i]
                        cv=[controller(rr["outcome"]["observation"],
                            dict(rr["snapshot"]["values"],following_margin_s=rr["snapshot"]["values"][gap]+d),
                            bias=rr["bias"]) for d in (-.1,0,.1)]
                        eligible=(all(c["risk"]["validity"]=="valid" and c["risk"]["feasibility"]=="known_feasible"
                            and "common_constraint_projection" not in c["intervention_reasons"] for c in cv)
                            and abs(cv[2]["final_accel_mps2"]-cv[0]["final_accel_mps2"])>=.01)
                        assert eligible==(i==start)
                        scans+=1
                    env=LongitudinalEnv(user_id=user,episode_id=f"episode:{start//300}",program=cfg["programs"][start//300],
                         initial=cfg["initial"],source_offset=start//300*300,state=o[0]["before"])
                    heads=[]
                    for rr in rows[start:start+15]:
                        values=rr["snapshot"]["values"]
                        c=controller(env.observation(),dict(values,following_margin_s=values[gap]+direction*.1),bias=rr["bias"])
                        after=env.step(c["final_accel_mps2"])["after"]
                        heads.append((after["lead_x_m"]-after["ego_x_m"])/after["ego_speed_mps"])
                    assert abs(sum(heads)/15-actual-e["qualification"]["delta_s"])<1e-12
            test=[]
            for i,row in enumerate(rows):
                if i%300==0:
                    env=LongitudinalEnv(user_id=user,episode_id=f"episode:{i//300}",program=cfg["programs"][i//300],
                        initial=cfg["initial"] if i<600 else initial,source_offset=i)
                for update in updates[i]:
                    vals[update["dimension"]]+=update["delta"]
                    version+=1
                assert vals==row["snapshot"]["values"] and version==row["snapshot"]["profile_version"]
                obs=env.observation()
                c=controller(obs,vals,bias=row["bias"])
                out=env.step(c["final_accel_mps2"])
                assert out==row["outcome"] and c["risk"]==row["risk"]
                if i>=600:
                    assert row["bias"]==0.
                    test.append(dict(source_frame=i,episode_id=row["episode"],execution=dict(risk=c["risk"],controller=c,
                        outcome=out,observation=obs,decision_result=dict(compliance=row["compliance"]))))
                n+=1
            score=score_frozen_phase(user,test,targets={user:target},initial_gap_m=initial["gap_m"])
            assert score==v["score"] and vals==v["values"]
            scored+=len(score["windows"])
            trajectories[arm]=[r["outcome"]["state_hash"] for r in rows]
        assert trajectories["ASK"]==trajectories["DEFER"]
        for a1,b1 in (("ASK","DQ1"),("ASK","DEFER"),("DEFER","DQ1")):
            assert u["comparisons"][a1+"_minus_"+b1]["delta"]==u["arms"][a1]["score"]["value"]-u["arms"][b1]["score"]["value"]
    assert not frames
    print(json.dumps(dict(physics_frames=n,validated_answers=answers,frozen_windows=scored,causal_candidate_ticks=scans)))


if __name__=="__main__":
    main()
