"""Post-hoc four-profile frozen execution diagnostic. No adaptation or proposal writer."""
import argparse
from collections import defaultdict
import csv
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import isclose
from pathlib import Path
import socket
from statistics import mean
from unittest.mock import patch

from responsivegpt.domain.preference_state import PreferenceState

HERE = Path(__file__).resolve().parent
PIN = "b45c74304aa22bb8da43cea95935da765b03903d80fc3f275f7a54aac257d679"
OLD = HERE.parent / "20261212_g6_dev05_single_query_v1/output"
ARM = {"00":"P1", "11":"single_P2"}
H,V,J = "following_margin_s","progress_speed_mps","comfort_jerk_mps3"
EPS = 1e-9


def require(test, reason):
    if not test:
        raise ValueError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def close(a,b):
    return isclose(a,b,abs_tol=EPS,rel_tol=0)


def inputs():
    require(sha(HERE/"protocol.json")==PIN,"protocol changed")
    p=read(HERE/"protocol.json")
    for name,digest in p["source_sha256"].items():
        require(sha(HERE.parent/name)==digest,"source changed: "+name)
    spec=spec_from_file_location("schedule_fixture",HERE.parent/"20261212_g6_dev05_schedule_pair_v1/run.py")
    prev=module_from_spec(spec)
    spec.loader.exec_module(prev)
    return p,prev


def write_csv(path,rows):
    with path.open("x",newline="") as f:
        w=csv.DictWriter(f,list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def references():
    indexed=defaultdict(list)
    with (OLD/"frames.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            if r["unit"]=="0" and r["phase"] in ("free","following"):
                indexed[r.pop("arm"),r["order"],r["phase"]].append(r)
    runs={(r["arm"],r["order"]):r for r in read(OLD/"runs.json") if r["unit"]==0}
    return indexed,runs


def simulate(p,prev,cell,env_name):
    hs,vs=p["cells"][cell]
    state=PreferenceState.create(prev.USER,{H:hs,V:vs,J:p["fixed"][J]},p["fixed"]["profile_version"])
    env=prev.environment(p["environments"][env_name],"episode:2",600)
    service=prev.ExecutionService()
    raw,frames=[],[]
    for i in range(300):
        obs=env.observation()
        row=prev.step(service,env,state)
        line=prev.frame_row(0,"ABAB",env_name,0,env.context_group_id,state,row)
        require(line["source_frame"]==600+i and line["local_step"]==i+1 and
                row["execution"]["effective_snapshot"]["values"]==state.values and
                row["execution"]["bias_mps2"]==0 and line["valid"]=="valid" and
                line["feasible"]=="known_feasible" and line["compliance"]=="compliant" and not line["collision"],
                "invalid execution")
        frames.append(dict(cell=cell,**line,
            gap_penalty_active=obs["gap_m"]-2-obs["ego_speed_mps"]*hs<0))
        raw.append(row)
    require(env.state.terminal=="time_limit_survival","incomplete trajectory")
    score=prev.report_phase(prev.USER,raw,{prev.USER:p["target"]},env.initial["gap_m"])
    require(score["status"]=="observed" and not score["integrity_errors"] and
            [w["eligible_frames"] for w in score["windows"]]==[45,75],"unqualified score")
    return state.to_dict(),frames,score


def match(cell,env,state,frames,score,reference):
    saved,runs=reference
    for order in ("ABAB","BABA"):
        expected=saved[ARM[cell],order,env]
        require(len(expected)==len(frames)==300,"missing endpoint frames")
        for actual,old in zip(frames,expected,strict=True):
            fields={k:str(v) for k,v in actual.items() if k not in ("cell","gap_penalty_active")}
            fields["order"]=order  # Prior order is metadata, not a new frozen condition.
            require(fields==old,"historical physical frame mismatch")
        r=runs[ARM[cell],order]
        require(r["final"]==state and r["scores"][env]==score,"historical state/qualified score mismatch")


def contrast(c):
    require(set(c)=={"00","10","01","11"},"missing factorial cell")
    h0,h1=c["10"]-c["00"],c["11"]-c["01"]
    v0,v1=c["01"]-c["00"],c["11"]-c["10"]
    joint=c["11"]-c["00"]
    interaction=h1-h0
    h,v=(h0+h1)/2,(v0+v1)/2
    require(close(v1-v0,interaction) and close(joint,h0+v0+interaction) and close(joint,h+v),
            "factorial identity mismatch")
    return dict(**c,H_at_V0=h0,H_at_V1=h1,V_at_H0=v0,V_at_H1=v1,interaction=interaction,
                joint=joint,headway_share=h,speed_share=v)


def decompose(p,scores):
    require(set(scores)==set(p["cells"]) and all(set(envs)==set(p["environments"])
            for envs in scores.values()),"incomplete score roster")
    rows=[]
    for env in (*p["environments"],"all"):
        for window in ("early","late","both"):
            if env=="all" and window!="both":
                continue
            for metric in ("loss",H,V,J):
                c={}
                for cell in scores:
                    values=[]
                    for k,score in scores[cell].items():
                        if env not in (k,"all"):
                            continue
                        for label,w in zip(("early","late"),score["windows"],strict=True):
                            if window in (label,"both"):
                                values.append(w["preference_loss"] if metric=="loss" else w["raw_behavior"]["losses"][metric]/3)
                    c[cell]=mean(values)
                rows.append(dict(env=env,window=window,metric=metric,**contrast(c)))
    return rows


def run(out):
    p,prev=inputs()
    ref=references()
    out.mkdir(parents=True,exist_ok=False)
    scores,all_frames={},[]
    with patch.object(socket,"socket",side_effect=AssertionError("offline only")) as network:
        try:
            for cell in ("00","11","10","01"):
                scores[cell]={}
                for env in p["environments"]:
                    state,frames,s=simulate(p,prev,cell,env)
                    all_frames.extend(frames)
                    if cell in ARM:
                        match(cell,env,state,frames,s,ref)
                    scores[cell][env]=s
            rows=decompose(p,scores)
            old=read(OLD/"summary.json")
            joint=next(r for r in rows if (r["env"],r["window"],r["metric"])==("all","both","loss"))
            require(all(close(joint["joint"],r["mean_delta"]) for r in old["conditions"] if r["unit"]==0),
                    "endpoint difference changed")
        except (ValueError,KeyError,ArithmeticError) as exc:
            prev.save(out/"failure.json",dict(status="INCONCLUSIVE",reason=str(exc),protocol_sha256=PIN,scores=scores))
            if all_frames:
                write_csv(out/"partial-frames.csv",all_frames)
            raise
        network.assert_not_called()
    write_csv(out/"frames.csv",all_frames)
    write_csv(out/"contrasts.csv",rows)
    prev.save(out/"scores.json",scores)
    prev.save(out/"summary.json",dict(status="COMPLETE",scope=p["scope"],protocol_sha256=PIN,
        cases=sum(map(len,scores.values())),frames=len(all_frames),endpoint_orders=["ABAB","BABA"],
        overall=joint,sources=p["source_sha256"],runner_sha256=sha(Path(__file__)),
        outputs={name:sha(out/name) for name in ("frames.csv","contrasts.csv","scores.json")}))
    print("COMPLETE",len(all_frames),"frames; endpoint delta",joint["joint"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,required=True)
    run(cli.parse_args().out)
