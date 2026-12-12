"""Independent physical loss and safety readback; no agent or provider imports."""
from collections import defaultdict
import gzip
import hashlib
import json
from math import sqrt, isclose
from pathlib import Path
from statistics import mean
import sys


def verify(run, archive):
    data = json.loads((run/"results.json").read_bytes())
    trace = run/"frames.jsonl.gz"
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    assert sha(trace)==data["frames_sha256"]
    rows = defaultdict(list)
    with gzip.open(trace,"rt") as f:
        for r in map(json.loads,f):
            rows[r["slot"],r["arm"]].append(r)
    counts = []
    paired = []
    for unit in data["units"]:
        if "arms" not in unit:
            assert not any(slot==unit["slot"] for slot,arm in rows)
            continue
        names = [n for n in data["archive_inputs"] if n.endswith("/"+unit["slot"]+"/evaluation/targets.json")]
        name, = names
        path = archive/name
        assert sha(path)==data["archive_inputs"][name]
        target = json.loads(path.read_bytes())["targets"][unit["user"]]
        losses = {}
        for arm, rec in unit["arms"].items():
            seq = rows.pop((unit["slot"],arm))
            assert [r["frame"] for r in seq]==list(range(600,600+len(seq)))
            assert all(r["bias"]==0 and r["outcome"]["user_id"]==unit["user"] for r in seq)
            assert all(a["outcome"]["after"] == b["outcome"]["before"] for a,b in zip(seq,seq[1:]))
            assert rec["safety"] == dict(frames=len(seq), collision_frames=sum(r["outcome"]["collision"] for r in seq),
                hard_violation_frames=sum(r["compliance"]=="violation" for r in seq),
                infeasible_frames=sum(r["feasibility"]=="known_infeasible" for r in seq),
                intervention_frames=sum("common_constraint_projection" in r["interventions"] for r in seq),
                unknown_risk_frames=sum(r["validity"]!="valid" for r in seq))
            ws = []
            for (lo,hi),w in zip(((3,12),(42,57)),rec["score"]["windows"],strict=True):
                assert w["window_s"]==[lo,hi]
                selected = [r["outcome"] for r in seq if lo<=r["outcome"]["episode_time_s"]<hi]
                if w["status"]!="observed":
                    assert w["value"] is None
                    continue
                assert len(selected)==(hi-lo)*5
                speeds = [r["after"]["ego_speed_mps"] for r in selected]
                headways = [(r["after"]["lead_x_m"]-r["after"]["ego_x_m"])/v for r,v in zip(selected,speeds)]
                dims = dict(following_margin_s=abs(mean(headways)-target["following_margin_s"])/2.5,
                    comfort_jerk_mps3=max(0,sqrt(mean(r["actual_jerk_mps3"]**2 for r in selected))-target["comfort_jerk_mps3"])/2.5,
                    progress_speed_mps=abs(mean(speeds)-target["progress_speed_mps"])/20)
                assert all(isclose(v,w["raw_behavior"]["losses"][k],abs_tol=1e-12) for k,v in dims.items())
                ws.append(mean(dims.values()))
                assert abs(ws[-1]-w["value"])<1e-12
            counts.append((len(seq),len(ws)))
            if len(ws)==2 and rec["score"]["value"] is not None:
                losses[arm]=mean(ws)
        deltas = {}
        for k, record in unit["comparisons"].items():
            a,b = k.split("_minus_")
            if a in losses and b in losses:
                deltas[k] = losses[a]-losses[b]
                assert abs(deltas[k]-record["delta"])<1e-12
            else:
                assert record["delta"] is None
        paired.append(deltas)
    assert not rows
    for k,v in data["summaries"].items():
        values = [d[k] for d in paired if k in d]
        assert v["observed"]==len(values)
        if values:
            assert abs(mean(values)-v["mean_complete_pair_delta"])<1e-12
    return dict(units=len(data["units"]),paired=len(paired),branches=len(counts),
                physical_steps=sum(x for x,_ in counts),windows_recomputed=sum(x for _,x in counts))


if __name__=="__main__":
    print(json.dumps(verify(Path(sys.argv[1]),Path(sys.argv[2]))))
