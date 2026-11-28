"""Read frozen development artifacts, replay whole windows, never open evaluator stores."""
from collections import Counter
import gzip
import hashlib
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.domain.preference_state import content_hash, PARAMETERS
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv

R0 = ROOT / "docs/verification/20261125_g6_decision_v1"


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metric(outcomes):
    speeds = [o["after"]["ego_speed_mps"] for o in outcomes]
    if len(speeds) != 15 or min(speeds) <= 1:
        return None
    headways = [(o["after"]["lead_x_m"] - o["after"]["ego_x_m"]) / v for o, v in zip(outcomes, speeds)]
    return dict(progress_speed_mps=sum(speeds) / 15, following_margin_s=sum(headways) / 15,
                comfort_jerk_mps3=math.sqrt(sum(o["actual_jerk_mps3"]**2 for o in outcomes) / 15))


def branch(window, program, initial, values):
    first = window[0]
    start = first["source_frame"]
    first_out = first["execution"]["outcome"]
    env = LongitudinalEnv(user_id=first_out["user_id"], episode_id=first["episode_id"], program=program,
                          initial=initial, source_offset=start-first_out["before"]["local_frame"], state=first_out["before"])
    details = []
    for offset, row in enumerate(window):
        assert row["source_frame"] == start+offset and row["episode_id"] == first["episode_id"]
        frame_values = values[offset] if isinstance(values, list) else values
        check = controller(env.observation(), frame_values, bias=row["execution"]["bias_mps2"])
        outcome = env.step(check["final_accel_mps2"])
        details.append(dict(controller=check, outcome=outcome))
        if outcome["terminal"]:
            break
    return details


def compare(window, actual):
    mismatches = []
    for row, predicted in zip(window, actual):
        factual = row["execution"]
        if any(content_hash(predicted[k]) != content_hash(factual[k]) for k in predicted):
            mismatches.append(dict(frame=row["source_frame"], baseline_accel=predicted["outcome"]["executed_accel_mps2"],
                                   factual_accel=factual["outcome"]["executed_accel_mps2"],
                                   baseline_state=predicted["outcome"]["state_hash"], factual_state=factual["outcome"]["state_hash"]))
    return dict(frame_count=len(actual), mismatches=mismatches, baseline_metric=metric([r["outcome"] for r in actual]),
                factual_metric=metric([r["execution"]["outcome"] for r in window]))


def main():
    sealed = read(R0/"manifest.json")["files"]
    assert sha(R0/"manifest.json") == "9f1a59a48a46081218c088630c876a8b396cc72598d9291fbf106a1501d5c400"
    for f in ("analysis.json","feedback-chain-diagnostic.json","input-integrity.json"):
        assert sha(R0/f) == sealed[f]
    diagnostic = read(R0/"feedback-chain-diagnostic.json")["rows"]
    archives = {r["manifest"]["path"]:r["manifest"]["sha256"] for r in read(R0/"input-integrity.json")["archives"]}
    details, inputs = [], {}
    for run in read(R0/"analysis.json")["outcomes"]:
        if run["arm"] != "full":
            continue
        path = ROOT/run["raw_run"]
        archive = path.parents[2]
        mf = archive/"manifest.json"
        assert sha(mf) == archives[str(mf.relative_to(ROOT))]
        members = read(mf)["files"]
        for f in ("config.json","trajectory.jsonl.gz"):
            p = path/f
            inputs[str(p.relative_to(ROOT))] = sha(p)
            assert sha(p) == members[str(p.relative_to(archive))]
        cfg = read(path/"config.json")
        with gzip.open(path/"trajectory.jsonl.gz","rt") as file:
            frames = {r["source_frame"]:r for r in map(json.loads,file)}
        for event in (e for e in diagnostic if e["slot_id"] == run["slot_id"]):
            start = event["source_frame"]
            window = [frames[i] for i in range(start,start+15)]
            first = window[0]["execution"]
            values = first["effective_snapshot"]["values"]
            assert values == event["profile_values"] and first["decision_result"]["decision_id"] == event["target_decision_id"]
            program = cfg["programs"][int(window[0]["episode_id"].split(":")[1])]
            args = window,program,cfg["initial"]
            base = branch(*args,values)
            check = compare(window,base)
            row = dict(slot=run["slot_id"], feedback_id=event["feedback_id"], source_frame=start, v1_reason=event["reason"],
                       direction=event["direction"],dimension=event["dimension"],**check)
            row["baseline_sha256"] = content_hash(base)
            row["factual_sha256"] = content_hash([{k:r["execution"][k] for k in ("controller","outcome")} for r in window])
            if check["mismatches"] or len(base)!=15:
                row["qualification"]="baseline_mismatch"
            elif event["direction"] == 0:
                row["qualification"]="zero_direction"
            else:
                key = event["dimension"]
                q = event["direction"]
                lo,hi,_,step = PARAMETERS[key]
                nearby = dict(values)
                nearby[key] = max(lo,min(hi,values[key]+q*step))
                duplicate, alternate, alt_duplicate = branch(*args,values),branch(*args,nearby),branch(*args,nearby)
                assert base == duplicate and alternate == alt_duplicate
                row["branch_sha256"] = [content_hash(r) for r in (base,duplicate,alternate,alt_duplicate)]
                row["branch_issues"] = {name:[dict(frame=start+i,feasibility=v["controller"]["risk"]["feasibility"],
                    reasons=v["controller"]["risk"]["reasons"],terminal=v["outcome"]["terminal"],speed=v["outcome"]["after"]["ego_speed_mps"])
                    for i,v in enumerate(result) if v["controller"]["risk"]["feasibility"]!="known_feasible" or v["outcome"]["terminal"] or v["outcome"]["after"]["ego_speed_mps"]<=1]
                    for name,result in (("base",base),("direction",alternate))}
                metrics = []
                for result in (base, duplicate, alternate, alt_duplicate):
                    m = metric([r["outcome"] for r in result])
                    if m is None or any(r["controller"]["risk"]["feasibility"]!="known_feasible" or r["outcome"]["terminal"] for r in result):
                        break
                    metrics.append(m[key])
                if len(metrics)!=4:
                    row["qualification"]="unknown"
                else:
                    a,b,c,d=metrics
                    eps=max(abs(a-b),abs(c-d),8*math.ulp(max(map(abs,metrics))))
                    signed=q*((c+d)/2-(a+b)/2)
                    assert eps < {"following_margin_s":.1,"comfort_jerk_mps3":.1,"progress_speed_mps":.5}[key]
                    row.update(epsilon=eps,signed_response=signed,
                               qualification="informative" if signed>eps else "direction_inconsistent" if signed < -eps else "below_resolution")
            details.append(row)
    assert len(details) == len(diagnostic) == 49
    output = dict(inputs=inputs, windows=details, qualification_counts=dict(Counter(r["qualification"] for r in details)))
    print(json.dumps(output,indent=2,allow_nan=False))


if __name__ == "__main__":
    main()
