"""Deterministic G6 controller diagnostic. Run from the project root with PYTHONPATH=src."""
import argparse
import csv
import hashlib
import json
import platform
from pathlib import Path
from statistics import mean

from responsivegpt.application import longitudinal_risk as risk
from responsivegpt.domain import preference_state
from responsivegpt.simulation import longitudinal_env as sim

PROTOCOL = Path(__file__).with_name("protocol.json")
PIN = "beecf0e77ab3346e1426b00021a48180701dee365b252f68a8b90032efc1a3b4"
EPS = 1e-9
SPEED, HEAD = "progress_speed_mps", "following_margin_s"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def simulate(p, lead, regime, arm):
    case = f"v{lead}_{regime}_{arm}"
    profile = p["base_profile"].copy()
    for k, delta in p["interventions"][arm].items():
        profile[k] += delta
    initial = dict(ego_speed_mps=lead, lead_speed_mps=lead, gap_m=p["initial_gap_m"][regime],
                   previous_accel_mps2=p["initial_accel_mps2"])
    env = sim.LongitudinalEnv(user_id="public-regime-fixture", episode_id=case,
                              program=p["program"], initial=initial)
    trace, error = [], None
    try:
        for i in range(p["frames"]):
            obs = env.observation()
            c = risk.controller(obs, profile, bias=p["bias_mps2"])
            out = env.step(c["final_accel_mps2"])
            s = out["after"]
            gap, v = s["lead_x_m"] - s["ego_x_m"], s["ego_speed_mps"]
            raw = c["a_policy_mps2"] + c["bias_mps2"]
            clipped = min(2., max(-3., raw))
            trace.append(dict(case=case, step=i+1, t=s["local_frame"]*risk.DT,
                # Use the native episode clock for half-open score window membership.
                outcome_s=out["episode_time_s"], ego_mps=v, lead_mps=s["lead_speed_mps"],
                gap_m=gap, headway_s=gap/v if v>1 else None, requested_speed=profile[SPEED],
                requested_headway=profile[HEAD], gap_penalty_active=obs["gap_m"]-2-obs["ego_speed_mps"]*profile[HEAD]<0,
                raw_accel=raw, candidate_accel=c["candidate_accel_mps2"], final_accel=c["final_accel_mps2"],
                valid_feasible=c["risk"]["validity"]=="valid" and c["risk"]["feasibility"]=="known_feasible",
                projected="common_constraint_projection" in c["intervention_reasons"],
                clipped=abs(clipped-raw)>EPS, rate_limited=abs(c["candidate_accel_mps2"]-clipped)>EPS,
                speed_ceiling=v>=30-EPS, collision=out["collision"]))
            if out["terminal"]:
                break
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        error = f"{type(exc).__name__}: {exc}"
    windows = {}
    issues = []
    if error or len(trace)!=p["frames"] or env.state.terminal!="time_limit_survival":
        issues.append("incomplete_or_invalid")
    if any(not r["valid_feasible"] or r["collision"] for r in trace):
        issues.append("invalid_risk_infeasible_or_collision")
    for name,(lo,hi) in p["windows_after_s"].items():
        rr = [r for r in trace if lo<=r["outcome_s"]<hi]
        valid = len(rr)==round((hi-lo)/risk.DT) and all(r["headway_s"] is not None for r in rr)
        windows[name] = dict(n=len(rr), speed=mean(r["ego_mps"] for r in rr) if valid else None,
            headway=mean(r["headway_s"] for r in rr) if valid else None,
            max_lead_error=max((abs(r["ego_mps"]-r["lead_mps"]) for r in rr),default=None),
            **{k:sum(r[k] for r in rr) for k in ("gap_penalty_active","projected","clipped","rate_limited","speed_ceiling")})
        if name=="primary":
            if not valid:
                issues.append("incomplete_primary_window")
            if any(r["gap_penalty_active"]!=(regime=="following") for r in rr):
                issues.append("regime_not_attained")
            if any(r["projected"] or r["clipped"] or r["rate_limited"] or r["speed_ceiling"] for r in rr):
                issues.append("constrained_primary_window")
    return dict(case=case, lead=lead, regime=regime, arm=arm, initial=initial, profile=profile,
                frames=len(trace), terminal=env.state.terminal, error=error, issues=issues, windows=windows), trace


def compare(p, lead, cases):
    expected = {(g,a) for g in p["initial_gap_m"] for a in p["interventions"]}
    records = {(r["regime"],r["arm"]):r for r in cases}
    if (len(records)!=len(cases) or set(records)!=expected or
            any(r["issues"] or r["lead"]!=lead for r in cases)):
        return dict(lead=lead, status="INCONCLUSIVE", primary=None, specificity=None)
    def w(g,a):
        return records[g,a]["windows"]["primary"]
    def delta(g,a,k):
        return w(g,a)[k]-w(g,"base")[k]
    limits = p["thresholds"]
    dv = p["interventions"]["speed_plus"][SPEED]
    dh = p["interventions"]["headway_plus"][HEAD]
    gain = delta("free","speed_plus","speed")-delta("following","speed_plus","speed")
    expected_h = -2*dv/lead
    actual_h = delta("following","speed_plus","headway")
    primary = dict(free_speed=abs(delta("free","speed_plus","speed")-dv)<=limits["free_speed_increment_tolerance_mps"],
                   following_speed=abs(delta("following","speed_plus","speed"))<=limits["following_max_abs_speed_increment_mps"],
                   lead_lock=all(w("following",a)["max_lead_error"]<=limits["following_max_abs_speed_minus_lead_mps"] for a in p["interventions"]),
                   following_headway=actual_h<0 and abs(actual_h-expected_h)<=limits["following_headway_delta_tolerance_s"],
                   speed_interaction=gain>=limits["min_difference_of_speed_increments_mps"])
    specificity = dict(free_speed=abs(delta("free","headway_plus","speed"))<=limits["headway_control_free_max_abs_change_speed_mps"],
                       free_headway=abs(delta("free","headway_plus","headway"))<=limits["headway_control_free_max_abs_change_headway_s"],
                       following_headway=abs(delta("following","headway_plus","headway")-dh)<=limits["headway_control_following_tolerance_s"],
                       following_speed=abs(delta("following","headway_plus","speed"))<=limits["following_max_abs_speed_increment_mps"])
    return dict(lead=lead,status="REPRODUCED" if all(primary.values()) and all(specificity.values()) else "CONTRADICTED",
                primary=primary,specificity=specificity,expected_following_delta_h=expected_h,
                speed_interaction_mps=gain,deltas={g:{a:{k:delta(g,a,k) for k in ("speed","headway")}
                    for a in ("speed_plus","headway_plus")} for g in p["initial_gap_m"]})


def run(dest):
    if sha(PROTOCOL)!=PIN:
        raise ValueError("Protocol differs from the pre-run pin")
    p = json.loads(PROTOCOL.read_bytes())
    if p["dt_s"]!=risk.DT:
        raise ValueError("Unexpected controller time step")
    dest.mkdir(parents=True,exist_ok=False)
    cases, writer = [], None
    with (dest/"frames.csv").open("x",newline="") as f:
        for lead in p["blocks_lead_mps"]:
            for regime in p["initial_gap_m"]:
                for arm in p["interventions"]:
                    row,trace = simulate(p,lead,regime,arm)
                    cases.append(row)
                    if trace and writer is None:
                        writer = csv.DictWriter(f,list(trace[0]))
                        writer.writeheader()
                    if trace:
                        writer.writerows(trace)
    blocks = [compare(p,l,[r for r in cases if r["lead"]==l]) for l in p["blocks_lead_mps"]]
    states = {b["status"] for b in blocks}
    result = dict(status="INCONCLUSIVE" if "INCONCLUSIVE" in states else "CONTRADICTED" if "CONTRADICTED" in states else "REPRODUCED",
                  scope=p["scope"], protocol_sha256=PIN, source_sha256={
                      Path(x).name:sha(x) for x in (__file__,sim.__file__,risk.__file__,preference_state.__file__)},
                  python=platform.python_version(),frames_sha256=sha(dest/"frames.csv"),cases=cases,blocks=blocks)
    (dest/"result.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print(result["status"], len(cases), "cases,", sum(r["frames"] for r in cases), "frames")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    run(parser.parse_args().out)
