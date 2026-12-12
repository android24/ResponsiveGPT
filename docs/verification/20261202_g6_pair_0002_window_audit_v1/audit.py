"""Post-hoc arithmetic and trace diagnostics only. Never start an agent or simulator."""
import argparse
import csv
import hashlib
import io
import json
import math
from contextlib import closing
from pathlib import Path
import sqlite3
from statistics import fmean
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "src")]
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.infrastructure.execution_store import content_hash, unpack_body

LIVE = HERE.parent / "20261201_g6_pair_0002_live_v1"
DAY = ROOT / "docs/plans/20261201_g6_presend_real_pair_0002"
PARENT = "6f270a7da0c45f87d1768bb39c85aeea53bd6c40043f435eedd4fec49628a1f2"
PLAN = "c4d9e947a8d5683b1cee8f420c3fd54e88517c3e592db4e9cb0288221129f705"
DIMS = ("following_margin_s", "comfort_jerk_mps3", "progress_speed_mps")


def check(value, message):
    if not value:
        raise ValueError(message)


def near(a, b):
    check(math.isclose(a, b, rel_tol=0, abs_tol=1e-8), f"mismatch: {a} vs {b}")


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def trace(r):
    o, s, out, ctl = (r[k] for k in ("observation","effective_snapshot","outcome","controller"))
    v = s["values"]
    calc = controller(o, v, bias=r["bias_mps2"])
    check(calc == ctl, "controller reproduction")
    for a in (r["decision_result"]["final_accel_mps2"],out["executed_accel_mps2"]):
        near(a, calc["final_accel_mps2"])
    speed = .4 * (v["progress_speed_mps"] - o["ego_speed_mps"])
    gap_term = .2 * min(0, o["gap_m"] - 2 - o["ego_speed_mps"]*v["following_margin_s"])
    near(speed + gap_term, ctl["a_policy_mps2"])
    raw = speed + gap_term + ctl["bias_mps2"]
    clip = min(2, max(-3, raw))
    actual = out["actual_accel_mps2"]
    after = out["after"]
    gap = after["lead_x_m"] - after["ego_x_m"]
    return dict(frame=o["source_frame"], time=out["episode_time_s"],
                version=s["profile_version"], target_speed=v["progress_speed_mps"],
                speed_term=speed, gap_term=gap_term, bias=ctl["bias_mps2"],
                clipping=clip-raw, comfort=ctl["candidate_accel_mps2"]-clip,
                projection=ctl["final_accel_mps2"]-ctl["candidate_accel_mps2"],
                plant=actual-ctl["final_accel_mps2"], actual=actual, jerk=out["actual_jerk_mps3"],
                speed=after["ego_speed_mps"], gap=gap, headway=gap/after["ego_speed_mps"],
                lead_x=after["lead_x_m"], lead_v=after["lead_speed_mps"], before_gap=o["gap_m"])


def analyze():
    check(digest(LIVE/"manifest.json") == PARENT, "parent seal")
    seal = read(LIVE/"manifest.json")
    scope = {**{LIVE/k:h for k,h in seal["files"].items()},
             **{ROOT/k:h for k,h in seal["raw"].items()}}
    for path, expected in scope.items():
        check(digest(path) == expected, f"broken evidence: {path}")
    plan_file = DAY / "development-plan.json"
    check(scope[plan_file] == PLAN, "wrong plan")
    plan = read(plan_file)
    for path, expected in plan["source_sha256"].items():
        check(digest(ROOT/path) == expected, f"source drift: {path}")
    prior = read(LIVE/"terminal-review.json")
    check(prior["pair_contrast_eligible"] and prior["plan_sha256"] == PLAN, "unqualified pair")
    targets = read(DAY/plan["targets"])["targets_by_unit"]
    data, summary = {}, {}
    for slot in plan["slots"]:
        arm = slot["arm"]
        root = DAY/"runs"/slot["slot_id"]
        db = root/"execution.sqlite"
        wal = Path(str(db)+"-wal")
        check(db in scope and not (wal.exists() and wal.stat().st_size), "immutable mode requires checkpointed DB")
        with closing(sqlite3.connect(db.as_uri()+"?immutable=1&mode=ro",uri=True)) as conn:
            rows = []
            for i,body,h in conn.execute("SELECT frame_id,body,body_hash FROM phases WHERE phase='outcome' AND frame_id>=600 ORDER BY frame_id"):
                obj = unpack_body(body)
                check(content_hash(obj)==h, "corrupt outcome")
                rows.append(dict(source_frame=i,**obj))
        check([r["source_frame"] for r in rows]==list(range(600,900)), "incomplete frozen trajectory")
        user, = slot["public_execution"]["users"]
        score = score_frozen_phase(user,rows,targets=targets[slot["unit_id"]],initial_gap_m=slot["evaluation_initial"]["gap_m"])
        check(score==read(root/"g6-development-result.json")["frozen_evaluation"], "native rescore")
        check(score["status"]=="observed" and not score["integrity_errors"], "not observed")
        data[arm] = [trace(r["execution"]) for r in rows]
        summary[arm] = score
    full, fixed = data["full"], data["fixed_profile"]
    columns = ["target_speed","speed_term","gap_term","bias","clipping","comfort","projection","plant","actual","jerk","speed","gap","headway"]
    buf = io.StringIO()
    writer = csv.writer(buf,lineterminator="\n")
    writer.writerow(["frame","episode_time_s"]+[f"{a}_{k}" for a in ("full","fixed") for k in columns])
    for a,b in zip(full,fixed,strict=True):
        check(a["frame"]==b["frame"] and a["time"]==b["time"],"unmatched clocks")
        near(a["lead_x"],b["lead_x"]); near(a["lead_v"],b["lead_v"])
        for row in (a,b):
            near(sum(row[k] for k in columns[1:8]),row["actual"])
        writer.writerow([a["frame"],a["time"]]+[r[k] for r in (a,b) for k in columns])
    windows=[]
    for fa,fb in zip(summary["full"]["windows"],summary["fixed_profile"]["windows"],strict=True):
        lo,hi=fa["window_s"]
        check(fa["window_s"]==fb["window_s"], "unmatched windows")
        arms = {}
        for name,w in (("full",fa),("fixed_profile",fb)):
            rows=[r for r in data[name] if lo<=r["time"]<hi]
            obs={k:fmean(r[k] for r in rows) for k in columns}
            check(len(rows)==w["valid_count"]==w["total_count"], "missing rows")
            near(obs["headway"],w["raw_behavior"]["observed"][DIMS[0]])
            near(math.sqrt(fmean(r["jerk"]**2 for r in rows)),w["raw_behavior"]["observed"][DIMS[1]])
            near(obs["speed"],w["raw_behavior"]["observed"][DIMS[2]])
            arms[name]=dict(n=len(rows),span=[rows[0]["frame"],rows[-1]["frame"]],value=w["value"],
                observed=w["raw_behavior"]["observed"],losses=w["raw_behavior"]["losses"],means=obs,
                gap_at_entry=rows[0]["before_gap"], comfort_limited=sum(abs(r["comfort"])>1e-9 for r in rows),
                hard_projected=sum(abs(r["projection"])>1e-9 for r in rows))
        contribution={k:(fb["raw_behavior"]["losses"][k]-fa["raw_behavior"]["losses"][k])/3 for k in DIMS}
        diff=fb["value"]-fa["value"]
        near(sum(contribution.values()),diff)
        windows.append(dict(window_s=[lo,hi],arms=arms,fixed_minus_full=diff,weighted_components=contribution))
    d=fmean(w["fixed_minus_full"] for w in windows)
    near(d,prior["descriptive_loss_fixed_minus_full"])
    result=dict(scope="post hoc diagnostic of one G6 unit, no causal contrast or new calls",
        plan_sha256=PLAN,parent_manifest_sha256=PARENT,verified_files=len(scope),
        verified_execution_sources=len(plan["source_sha256"]),matched_frames=len(full),
        control_sign="native arm-specific means, units m/s^2 for acceleration terms",
        score_sign="fixed minus full, each dimension divided by three; windows weighted equally",
        windows=windows,fixed_minus_full=d)
    return {"analysis.json":json.dumps(result,indent=2,allow_nan=False)+"\n","controls.csv":buf.getvalue()}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--emit",action="store_true",help="create new artifacts once; default verifies bytes")
    emit=p.parse_args().emit
    outputs=analyze()
    for name,body in outputs.items():
        if emit:
            with (HERE/name).open("xb") as f:
                f.write(body.encode())
        else:
            check((HERE/name).read_bytes()==body.encode(),name+" not reproducible")
    print("PASS: both frozen scores, all 300 matched control frames and two window decompositions")
