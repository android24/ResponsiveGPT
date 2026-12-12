"""Independent readback with the original environment; no evaluator targets."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--archive",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    a=parser.parse_args()
    root=Path(__file__).resolve().parents[3]
    def read(path):
        return json.loads(path.read_bytes())
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    ev=read(a.output/"evaluation.json")
    for path,h in ev["sources"].items():
        assert digest(root/path)==h
    for f in ("packets","predictions"):
        assert digest(a.output/(f+".json"))==ev[f+"_sha256"]
    packets=read(a.output/"packets.json")
    predictions=read(a.output/"predictions.json")
    old=read(root/"runs/g6_dimension_query_v1/results.json")
    n=frames=frozen=proposals=0
    for unit,ps in packets.items():
        u=old["units"][unit]
        p1,dq=u["arms"]["P1"],u["arms"]["DQ1"]
        cfg_path,=(p for p in old["archive_inputs"] if p.endswith("/"+u["slot"]+"/config.json"))
        assert digest(a.archive/cfg_path)==old["archive_inputs"][cfg_path]
        cfg=read(a.archive/cfg_path)
        for p in ps:
            h=predictions[unit][p["key"]]
            assert h["range_s"]==[1.,3.5] and not p["gaps"]
            assert cfg["users"]==[p["user"]]
            by_context=defaultdict(list)
            for w,verified in zip(p["speed"],h["windows"],strict=True):
                assert w["start"]+16<=p["cutoff"]
                ep=w["start"]//300
                kwargs=dict(user_id=p["user"],episode_id=f"episode:{ep}",program=cfg["programs"][ep],
                            initial=cfg["initial"],source_offset=ep*300,state=w["frames"][0]["before"])
                pair=[]
                for step in (0,p["delta"]):
                    env=LongitudinalEnv(**kwargs)
                    assert env.context_group_id==w["context"]
                    heads=[]
                    for x in w["frames"]:
                        values=dict(x["values"])
                        values["progress_speed_mps"]+=step
                        c=controller(env.observation(),values,bias=x["bias"])
                        o=env.step(c["final_accel_mps2"])
                        v=o["after"]
                        assert not o["terminal"] and not o["collision"] and c["risk"]["feasibility"]=="known_feasible"
                        if not step:
                            assert v==x["after"]
                        heads.append((v["lead_x_m"]-v["ego_x_m"])/v["ego_speed_mps"])
                        frames+=1
                    pair.append(sum(heads)/len(heads))
                assert pair==[verified["before_s"],verified["proposed_s"]]
                by_context[w["context"]].append(pair)
                n+=1
            # Independent dense grid with all bends included; no target lookup.
            domain={1+i/1000 for i in range(2501)}
            domain.update(v for pairs in by_context.values() for pair in pairs for v in pair if 1<v<3.5)
            ds=[]
            for target in domain:
                separate=[sum(abs(b-target)-abs(a-target) for a,b in pairs)/len(pairs)
                          for pairs in by_context.values()]
                ds.append(sum(separate)/len(separate)/2.5)
            assert all(abs(x-y)<1e-12 for x,y in zip(h["loss_bounds"],[min(ds),max(ds)],strict=True))
            signal="warn" if min(ds)>1e-12 else "lower" if max(ds)<-1e-12 else (
                "neutral" if max(map(abs,ds))<=1e-12 else "abstain")
            assert signal==h["signal"]==ev["units"][unit]["signal"]
            proposals+=1
        diff=[]
        for x,y in zip(dq["score"]["windows"],p1["score"]["windows"],strict=True):
            assert x["window_s"]==y["window_s"] and x["status"]==y["status"]=="observed"
            diff.append(x["raw_behavior"]["losses"]["following_margin_s"]-y["raw_behavior"]["losses"]["following_margin_s"])
            frozen+=1
        assert diff==ev["units"][unit]["frozen_window_deltas"]
        assert sum(diff)/len(diff)==ev["units"][unit]["frozen_headway_loss_delta"]
        if not ps:
            assert ev["units"][unit]["signal"]=="no_proposal"
    print(json.dumps(dict(proposals=proposals,past_windows=n,independent_branch_steps=frames,paired_freeze_windows=frozen)))


if __name__=="__main__":
    main()
