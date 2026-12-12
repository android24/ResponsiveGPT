"""Read back sealed pairs independently: replay motion, feedback, scores and rescue attribution."""
import argparse
from collections import Counter,defaultdict
import gzip
import hashlib
from itertools import groupby
import json
import math
from pathlib import Path

from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.domain.preference_state import PARAMETERS,content_hash
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--plan",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    root=Path(__file__).resolve().parents[3]
    plan=read(args.plan/"public.json")
    targets=read(args.plan/"evaluator-only.json")
    assert read(args.plan/"lock.json")=={n:sha(args.plan/n) for n in ("public.json","evaluator-only.json")}
    for folder,key in ((root,"local_inputs"),(args.archive,"archive_inputs")):
        for name,h in plan[key].items():
            assert sha(folder/name)==h
    old=read(args.archive/next(n for n in plan["archive_inputs"] if n.endswith("exposure-index.json")))
    r4=read(args.archive/next(n for n in plan["archive_inputs"] if "r4_" in n and n.endswith("development-split.json")))
    excluded=set(old["target_fingerprints"]+old["holdout_target_fingerprints"])
    contexts=set(old["context_fingerprints"]+old["holdout_context_fingerprints"])
    for u in r4["units"]:
        excluded.add(u["target_fingerprint"])
        contexts.update(u["context_fingerprints"])
    summary=read(args.output/"summary.json")
    units={u["unit"]:u for u in plan["units"]}
    assert list(units)==summary["units"] and content_hash(plan)==summary["plan_identity"]
    src=args.output/"frames.jsonl.gz"
    assert sha(src)==summary["frames_sha256"]
    count=Counter()
    by_pair=defaultdict(list)
    seen=set()
    gap,speed,jerk="following_margin_s","progress_speed_mps","comfort_jerk_mps3"
    original_slots=(0,60,120,180,300,360,420,480)
    for u in units.values():
        tf=content_hash(targets[u["user"]])
        assert tf==u["target_fingerprint"] and tf not in excluded
        excluded.add(tf)
        assert len(set(u["contexts"]))==3 and contexts.isdisjoint(u["contexts"])
        contexts.update(u["contexts"])
    with gzip.open(src,"rt") as f:
        for (uid,arm),group in groupby(map(json.loads,f),key=lambda r:(r["unit"],r["arm"])):
            assert (uid,arm) not in seen
            seen.add((uid,arm))
            u=units[uid]
            user=u["user"]
            res=read(args.output/(uid+".json"))
            ref=arm=="initial_reference"
            a=res["initial"] if ref else res["arms"][arm]
            rows=list(group)
            if not ref:
                assert content_hash([r["bias"] for r in rows[:600]])==u["bias_sha256"]
            start=600 if ref else 0
            assert [r["frame"] for r in rows]==list(range(start,900))
            updates=defaultdict(list)
            if not ref:
                reviews=a.get("reviews",[])
                if arm=="DQ1":
                    reviews=[dict(frame=e["start"]+16,submitted=e["review"]["proposal"],receipt=e["review"]["receipt"])
                             for e in a["events"] if e["review"]]
                for rev in reviews:
                    if rev["receipt"].get("persistent_changed"):
                        updates[rev["frame"]].append(rev["submitted"])
                assert len(a["events"])==8
                for due,e in zip(original_slots,a["events"],strict=True):
                    frame=e["start"]
                    changed=e.get("clarification",False)
                    assert e.get("reserved",frame)==due and (changed or frame==due)
                    d=gap if changed else (gap,speed,jerk,speed)[original_slots.index(due)%4]
                    o=[r["outcome"] for r in rows[frame:frame+15]]
                    obs={speed:sum(v["after"]["ego_speed_mps"] for v in o)/15,
                        gap:sum((v["after"]["lead_x_m"]-v["after"]["ego_x_m"])/v["after"]["ego_speed_mps"] for v in o)/15,
                        jerk:math.sqrt(sum(v["actual_jerk_mps3"]**2 for v in o)/15)}
                    diff=targets[user][d]-obs[d]
                    excess=(max(-diff,0.) if d==jerk else abs(diff))/(.5 if d==speed else .1)
                    sign=(1 if diff>0 else -1) if excess>1+1e-12 else 0
                    assert (e["event"]["dimension"],e["event"]["direction"],e["event"]["arrived_at_time_s"])==(d,sign,(frame+16)/5)
                    count["answers"]+=1
                    if changed:
                        defer=min(r["frame"] for r in reviews if r["signal"]=="abstain")
                        prior=max(v["start"] for v in a["events"] if v["start"]<frame)
                        ticks=list(range(5*((max(defer,prior+16)+4)//5),frame+1,5))
                        assert [s["frame"] for s in a["scans"]]==ticks
                        for i in ticks:
                            row=rows[i]
                            vals=row["snapshot"]["values"]
                            controls=[controller(row["outcome"]["observation"],dict(vals,following_margin_s=min(3.5,max(1.,vals[gap]+q))),
                                                 bias=row["bias"]) for q in (-.1,0.,.1)]
                            ok=all(c["risk"]["feasibility"]=="known_feasible" and c["risk"]["validity"]=="valid" and
                                   "common_constraint_projection" not in c["intervention_reasons"] for c in controls)
                            assert (ok and abs(controls[2]["final_accel_mps2"]-controls[0]["final_accel_mps2"])>=.01)==(i==frame)
                        count["replacement_queries"]+=1
            profile={k:v[2] for k,v in PARAMETERS.items()}
            version=0
            test=[]
            safety=defaultdict(Counter)
            for row in rows:
                i=row["frame"]
                if i%300==0:
                    env=LongitudinalEnv(user_id=user,episode_id=f"episode:{i//300}",source_offset=i,
                        program=u["programs"][i//300],initial=u["adapt_initial"] if i<600 else u["freeze_initial"])
                    assert env.context_group_id==u["contexts"][i//300]
                for update in updates[i]:
                    profile[update["dimension"]]+=update["delta"]
                    version+=1
                assert (row["snapshot"]["values"],row["snapshot"]["profile_version"])==(profile,version)
                obs=env.observation()
                c=controller(obs,profile,bias=row["bias"])
                out=env.step(c["final_accel_mps2"])
                assert out==row["outcome"] and c["risk"]==row["risk"]
                comp="compliant" if 0<=out["after"]["ego_speed_mps"]<=30 and abs(out["actual_jerk_mps3"])<=8+1e-9 else "violation"
                assert row["compliance"]==comp and row["interventions"]==c["intervention_reasons"]
                s=safety["adaptation_safety" if i<600 else "safety"]
                s.update(dict(frames=1,collision_frames=int(out["collision"]),infeasible_frames=int(c["risk"]["feasibility"]=="known_infeasible"),
                    intervention_frames=int("common_constraint_projection" in c["intervention_reasons"]),
                    unknown_risk_frames=int(c["risk"]["validity"]!="valid"),hard_violation_frames=int(comp=="violation")))
                if i>=600:
                    assert row["bias"]==0.
                    test.append(dict(source_frame=i,episode_id=row["episode"],execution=dict(outcome=out,risk=c["risk"],
                        observation=obs,controller=c,decision_result=dict(compliance=comp))))
            assert all(dict(v)==a[k] for k,v in safety.items())
            score=score_frozen_phase(user,test,targets={user:targets[user]},initial_gap_m=u["freeze_initial"]["gap_m"])
            assert score==a["score"] and profile==a["values"]
            count["reference_steps" if ref else "arm_steps"]+=len(rows)
            count["frozen_windows"]+=len(score["windows"])
    assert len(seen)==4*len(units)
    for uid in units:
        r=read(args.output/(uid+".json"))
        arms=r["arms"]
        for name,entry in r["contrasts"].items():
            x,y=name.split("_minus_")
            delta=arms[x]["score"]["value"]-arms[y]["score"]["value"]
            assert delta==entry["delta"]
            by_pair[name].append(delta)
        release=any(e["reconsider"] and e["receipt"].get("persistent_changed") for e in arms["ASK"]["reviews"])
        regained=(release and arms["DEFER"]["values"]==r["initial"]["values"] and
                  arms["ASK"]["values"]==arms["DQ1"]["values"]!=r["initial"]["values"] and
                  r["initial"]["score"]["value"]-arms["ASK"]["score"]["value"]>1e-12)
        assert r["audit"]["rescued"]==regained
        count["rescued"]+=int(regained)
    print(json.dumps(dict(checked=dict(count),paired_means={k:sum(v)/len(v) for k,v in by_pair.items()}),sort_keys=True))


if __name__=="__main__":
    main()
