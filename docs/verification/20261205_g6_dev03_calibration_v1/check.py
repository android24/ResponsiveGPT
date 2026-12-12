"""Reconcile sealed development scores and challenge their interpretation, without dispatch."""
import argparse
from copy import deepcopy
import gzip
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from scripts.audit_g6_development_exposure import guard
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv

WINDOWS = ((3, 12), (42, 57))
H, J, V = "following_margin_s", "comfort_jerk_mps3", "progress_speed_mps"
BASE = {H: 2., J: 1.5, V: 20.}
VFY = ROOT / "docs/verification"
WRITE = ROOT / "runs/g6_write_context_dev_v1"
PAIR = ROOT / "docs/plans/20261201_g6_presend_real_pair_0002"
PUBLIC = ROOT / "runs/g6_public_fixture_admission_v1"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def near(a, b):
    return math.isclose(a, b, rel_tol=0., abs_tol=1e-10)


def data(p, expected=None):
    raw = p.read_bytes()
    if expected:
        require(hashlib.sha256(raw).hexdigest() == expected, "changed member: " + str(p))
    return raw


def read(p, expected=None):
    return json.loads(data(p, expected))


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def windows(rows):
    return [[r["execution"] for r in rows if 600 <= r["source_frame"] < 900 and
             lo <= r["execution"]["outcome"]["episode_time_s"] < hi] for lo, hi in WINDOWS]


def oracle(window, z):
    # Compute jerk from changes in executed velocity, not the cached loss/jerk or profile.
    h, j, v = [], [], []
    for r in window:
        o = r["outcome"]
        s, b = o["after"], o["before"]
        v.append(s["ego_speed_mps"])
        h.append((s["lead_x_m"] - s["ego_x_m"]) / v[-1])
        j.append(((v[-1] - b["ego_speed_mps"]) / .2 - b["previous_accel_mps2"]) / .2)
    mean = lambda xs: math.fsum(xs) / len(xs)
    obs = {H: mean(h), J: math.sqrt(mean([x*x for x in j])), V: mean(v)}
    loss = {H: abs(obs[H]-z[H])/2.5, J: max(0., obs[J]-z[J])/2.5, V: abs(obs[V]-z[V])/20.}
    return obs, loss, mean(loss.values())


def phase(rows, z, gap, user="audit"):
    return score_frozen_phase(user, rows, targets={user:z}, initial_gap_m=gap)


def physical(initial, *, oscillate=False):
    speed, lead, gap = initial
    env = LongitudinalEnv(user_id="audit", episode_id="episode:2", program="constant", source_offset=600,
                          initial=dict(ego_speed_mps=speed, lead_speed_mps=lead, gap_m=gap, previous_accel_mps2=0.))
    rows = []
    while not env.state.terminal:
        obs = env.observation()
        profile = {H:1.5, J:3., V:20.} if oscillate or initial == (20,20,40) else BASE
        bias = (1. if (len(rows)//5)%2 else -1.) if oscillate else 0.
        c = controller(obs, profile, bias=bias)
        out = env.step(c["final_accel_mps2"])
        rows.append(dict(source_frame=obs["source_frame"], episode_id=env.episode_id,
                         execution=dict(observation=obs, controller=c, risk=c["risk"], outcome=out,
                                        decision_result={"compliance":"compliant" if c["risk"]["feasibility"] ==
                                                         "known_feasible" else "unknown"})))
    require(len(rows) == 300, "engineering example ended early")
    return rows


def challenges(reducer):
    flat = physical((20,20,40))
    require(phase(flat, BASE, 40)["value"] == 0., "hand-calculated zero control")
    axis = {}
    for key, offsets, scale in ((H, [-.5,.5],2.5),(V,[-2.,2.],20.)):
        for delta in offsets:
            z = dict(BASE); z[key] += delta
            s = phase(flat, z, 40)
            require(near(s["value"],abs(delta)/scale/3.), "signed target sensitivity")
            axis[f"{key}:{delta:+g}"] = s["value"]
    rough = physical((20,22,120), oscillate=True)
    js = []
    for cap in (.5, 1.5, 3.):
        z = dict(BASE, comfort_jerk_mps3=cap)
        s = phase(rough, z, 120)
        ref = [oracle(w,z)[1][J] for w in windows(rough)]
        require(s["status"] == "observed" and
                all(near(r,w["raw_behavior"]["losses"][J]) for r,w in zip(ref,s["windows"])), "jerk units/direction")
        js.append(sum(ref)/2)
    require(js[0] > js[1] > js[2] and near(js[2],0), "comfort sensitivity not excited")
    altered = deepcopy(flat)
    for r in altered:
        r["execution"]["effective_snapshot"] = {"values":{k:999. for k in BASE}}
    require(phase(altered,BASE,40) == phase(flat,BASE,40), "profile contamination")

    missing = deepcopy(flat); missing[20]["execution"]["risk"]["validity"] = "unknown"
    q = phase(missing,BASE,40)
    tail = phase(flat[:-40],BASE,40)
    duplicate = phase([flat[0],*flat],BASE,40)
    require(q["value"] is None and q["status"] == "partially_identified" and
            q["windows"][0]["status"] == "unknown" and q["windows"][0]["valid_count"] == 44 and
            q["safety"]["unknown_risk_frames"] == 1 and q["identification_interval"][1] > 0, "missing risk erased")
    require(tail["status"] == "censored" and tail["value"] is None and tail["window_count"] == 2 and
            duplicate["status"] == "invalid" and duplicate["identification_interval"] is None, "clock/denominator")

    forced = physical((20,12,58))
    qualified = phase(forced,BASE,58)
    raw = []
    for period, win in zip(WINDOWS, windows(forced)):
        raw.append(dict(episode_id="episode:2",window_s=period,score=ControlledEvaluator({"audit":BASE}).score(
            "audit",win,required_frames=5*(period[1]-period[0]))))
    unsafe_scalar = reducer(raw)
    w = qualified["windows"][0]
    require(w["status"] == "constraint_limited" and w["constraint_limited_frame_count"] > 0 and
            qualified["value"] is None and qualified["safety"]["intervention_frames"] > 0
            and qualified["safety"]["observed_frames"] == 300, "forced actions counted as preference error")
    mixed = physical((20,8,60))
    raw_window = windows(mixed)[0]
    eligible = sum(r["risk"]["validity"] == "valid" and r["outcome"]["after"]["ego_speed_mps"] > 1
                   for r in raw_window)
    mw = phase(mixed,BASE,60)["windows"][0]
    require(0 < eligible < len(raw_window) == 45 and mw["value"] is None, "mixed-speed control not informative")
    return dict(signed_target_losses=axis, mean_jerk_losses_at_caps_05_15_30=js, profile_invariant=True,
                missing_risk={"status":q["windows"][0]["status"],"valid":44,"expected":45},
                tail=tail["status"],duplicate=duplicate["status"],
                forced=dict(projected_window_frames=w["constraint_limited_frame_count"], qualified_value=qualified["value"],
                            qualified_interval=qualified["identification_interval"], raw_development_reducer_value=unsafe_scalar),
                mixed_speed=dict(physically_valid=eligible, reported_valid=mw["valid_count"],
                                 expected_frames=len(raw_window), raw_status=mw["raw_behavior"]["status"]))


def historical():
    bridge = module("dev01_review", VFY / "20261205_g6_fixture_admission_v1/review.py")
    prev = read(VFY / "20261205_g6_fixture_admission_v1/review.json",
                "13060409f1502ab4115028cf610cbb10bf04c803187a789bdaef899f8fb73394")
    require(bridge.inventory(PUBLIC) == prev["raw_inventory"], "public run tree drift")
    pair = read(VFY / "20261201_g6_pair_0002_live_v1/manifest.json",
                "6f270a7da0c45f87d1768bb39c85aeea53bd6c40043f435eedd4fec49628a1f2")["raw"]
    sums = data(VFY / "20261205_g6_write_context_registered_v1/SHA256SUMS",
                "01370c474f19e31b7c5bd5dccdb4df0d29324a03847a7881a7dd433d6256e08f")
    checks = {p:h for h,p in (l.split("  ",1) for l in sums.decode().splitlines())}
    result = {}
    for name, parent, slots in (("public_five",PUBLIC/"runs",sorted((PUBLIC/"runs").iterdir())),
                                ("real_pair_0002",PAIR/"runs",sorted((PAIR/"runs").iterdir())),
                                ("write_eight",WRITE,[WRITE/f"s{i:02d}" for i in range(1,9)])):
        result[name] = {}
        for slot in slots:
            if name == "write_eight":
                receipt = parent/(slot.name+"-review.json")
                review = read(receipt,checks[str(receipt.relative_to(ROOT))])
                pin = review["raw"].__getitem__
            elif name == "real_pair_0002":
                pin = lambda member: pair[str((slot/member).relative_to(ROOT))]
            else:
                pin = lambda member: None  # all files under PUBLIC checked above
            get = lambda member: read(slot/member, pin(member))
            user, = get("config.json")["users"]
            target = get("evaluation/targets.json")["targets"][user]
            gap = get("study.json")["evaluation_initial"]["gap_m"]
            rows = list(map(json.loads,gzip.decompress(data(slot/"trajectory.jsonl.gz",pin("trajectory.jsonl.gz"))).splitlines()))
            s = phase(rows,target,gap,user)
            require([r["source_frame"] for r in rows] == list(range(900)) and s["status"] == "observed", "development coverage drift")
            if name == "write_eight":
                rep = review["report"]
                require([w["raw_behavior"] for w in s["windows"]] == [w["score"] for w in rep["frozen_windows"]]
                        and near(rep["frozen_loss"],s["value"]), "reported raw score differs")
            else:
                original = get("offline-frozen-score.json") if name == "public_five" else get("g6-development-result.json")["frozen_evaluation"]
                require(original == s,"reported qualified score differs")
            scores = []
            for wr, win in zip(s["windows"], windows(rows)):
                obs,loss,value = oracle(win,target)
                r = wr["raw_behavior"]
                require(near(value,wr["value"]) and all(near(obs[k],r["observed"][k]) and near(loss[k],r["losses"][k]) for k in target),
                        "independent calculation differs")
                scores.append(dict(window=wr["window_s"], qualified=wr["status"], frames=wr["total_count"],loss=value,
                                   comfort_loss=loss[J], constraint_frames=wr["constraint_limited_frame_count"]))
            result[name][slot.name] = scores
    require([len(r) for r in result.values()] == [5,2,8], "slot denominator changed")
    return result


def run():
    reducer = module("permission_score", ROOT/"docs/plans/20261205_g6_commit_permission_speed_v1/score.py").frozen_loss
    probes = challenges(reducer)
    issues = []
    if probes["forced"]["raw_development_reducer_value"] is not None:
        issues.append("RAW_REPORT_ACCEPTS_CONSTRAINT_LIMITED_PREFERENCE")
    if probes["mixed_speed"]["physically_valid"] != probes["mixed_speed"]["reported_valid"]:
        issues.append("MIXED_LOW_SPEED_COVERAGE_UNDERCOUNT")
    return dict(criterion="DEV-03",assessment="HOLD" if issues else "REVIEW",issues=issues,
                challenges=probes, sealed_development=historical(), new_research_units=0,
                model_calls=0,scientific_claims="NOT_EVALUATED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-pass", action="store_true")
    args = parser.parse_args()
    sys.addaudithook(guard)
    result = run()
    print(json.dumps(result,indent=2,allow_nan=False))
    sys.exit(2 if args.require_pass and result["issues"] else 0)
