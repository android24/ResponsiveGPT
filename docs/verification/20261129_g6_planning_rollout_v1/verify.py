"""Independently count physical events and reconstruct qualified W0 losses from saved frames."""
from collections import defaultdict
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys


def verify(run, archive):
    data = json.loads((run/"analysis.json").read_bytes())
    trace = run/"frames.jsonl.gz"
    assert hashlib.sha256(trace.read_bytes()).hexdigest() == data["frames_sha256"]
    branches = defaultdict(list)
    with gzip.open(trace,"rt") as f:
        for row in map(json.loads,f):
            branches[row["key"],row["arm"]].append(row)
    checked_windows = censored_windows = 0
    for c in data["cases"]:
        for arm, result in c["arms"].items():
            rows = branches[c["key"],arm]
            assert [r["frame"] for r in rows] == list(range(c["fork"],c["fork"]+len(rows)))
            assert rows[0]["accel"] == result["first_command"] and all(r["bias"]==0 for r in rows[1:])
            assert result["safety"] == dict(frames=len(rows), collision_frames=sum(r["collision"] for r in rows),
                intervention_frames=sum("common_constraint_projection" in r["interventions"] for r in rows),
                hard_violation_frames=sum(r["compliance"]=="violation" for r in rows),
                unknown_risk_frames=sum(r["validity"]!="valid" for r in rows),
                infeasible_frames=sum(r["feasibility"]=="known_infeasible" for r in rows))
            name, = [n for n in data["archive_inputs"] if "/"+c["unit"]+"__full" in n and n.endswith("/evaluation/targets.json")]
            target_file = archive/name
            assert hashlib.sha256(target_file.read_bytes()).hexdigest() == data["archive_inputs"][name]
            target = json.loads(target_file.read_bytes())["targets"][rows[0]["observation"]["user_id"]]
            for w in result["score"]["windows"]:
                lo,hi = w["window_s"]
                selected = [r for r in rows if lo*5 <= r["after"]["local_frame"] < hi*5]
                if w["status"] != "observed":
                    assert w["value"] is None
                    if w["status"]=="censored":
                        assert len(selected)<(hi-lo)*5
                    censored_windows += 1
                    continue
                assert len(selected)==(hi-lo)*5
                v = [r["after"]["ego_speed_mps"] for r in selected]
                h = [(r["after"]["lead_x_m"]-r["after"]["ego_x_m"])/speed for r,speed in zip(selected,v)]
                losses = dict(following_margin_s=abs(statistics.mean(h)-target["following_margin_s"])/2.5,
                    comfort_jerk_mps3=max(0.,math.sqrt(statistics.mean(r["jerk"]**2 for r in selected))-target["comfort_jerk_mps3"])/2.5,
                    progress_speed_mps=abs(statistics.mean(v)-target["progress_speed_mps"])/20.)
                assert all(math.isclose(losses[k],v,abs_tol=1e-12) for k,v in w["raw_behavior"]["losses"].items())
                assert abs(statistics.mean(losses.values())-w["value"]) < 1e-12
                checked_windows += 1
    assert len(branches)==3*len(data["cases"])==39
    return dict(physical_steps=sum(map(len,branches.values())),branches=len(branches),
        qualified_losses_recomputed=checked_windows,non_point_windows_retained=censored_windows,
        safety_counts_reconciled=True,trace_sha256=data["frames_sha256"])


if __name__=="__main__":
    print(json.dumps(verify(Path(sys.argv[1]),Path(sys.argv[2])),indent=2))
