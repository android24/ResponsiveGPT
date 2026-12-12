"""Design-only reference calculation. No CLI for loading outcomes or dispatching runs."""
import json
import math
from statistics import mean, stdev
import sys

from scipy.stats import binom, t

from scripts.audit_g6_dev04_criteria import ARMS, DEV03, DRAFT, guard, paired_upper, require, sealed


POLICY = "docs/plans/20261205_g6_dev04_policy_v1/criteria.json"
PIN = "f3956768919ffab9740ab1f256d07294af57b3edb348e9f545a494f8b10b20e8"
PRIOR = "docs/verification/20261205_g6_dev04_criteria_v1/review.json"


def verdict(pref_upper, safety_upper, policy):
    for value in (pref_upper, safety_upper):
        require(value is None or (type(value) in (int, float) and math.isfinite(value)), "invalid bound")
    pref = pref_upper is not None and pref_upper < -policy["preference"]["delta"]
    safe = safety_upper is not None and safety_upper <= policy["safety"]["margin"]
    return {key: "SUPPORTED" if passes else "INCONCLUSIVE"
            for key, passes in (("preference", pref), ("safety", safe), ("joint", pref and safe))}


def interval(pair, binary):
    require(isinstance(pair, (list, tuple)) and len(pair) == 2, "expected compatible envelope")
    lo, hi = pair
    require(all(type(x) in (int, float) and math.isfinite(x) for x in pair) and 0 <= lo <= hi,
            "invalid envelope")
    require(not binary or all(x in (0, 1) for x in pair), "invalid event interval")
    return lo, hi


def contrast(policy, units, full, control, *, iid=False, t_justified=False):
    """Caller supplies identity-checked declared units; None = no compatible endpoint bound."""
    require(type(iid) is bool and type(t_justified) is bool, "invalid design assumptions")
    n = len(units)
    require(n and len(set(units)) == n and set(units) == set(full) == set(control), "denominator mismatch")
    lows, highs = [], []
    possible, certain, valid_safety = 0, 0, 0
    for unit in units:
        f, c = full[unit], control[unit]
        for name, binary in (("loss", False), ("event", True)):
            a, b = f[name], c[name]
            if a is not None:
                a = interval(a, binary)
            if b is not None:
                b = interval(b, binary)
            if a is None or b is None:
                continue
            if binary:
                possible += a[1] == 1 and b[0] == 0
                certain += a[1] == 0 and b[0] == 1
                valid_safety += 1
            else:
                lows.append(a[0] - b[1])
                highs.append(a[1] - b[0])
    identification = [mean(lows), mean(highs)] if len(highs) == n else None
    pref_u = safety_u = None
    if iid and t_justified and identification and n >= 2 and (sd := stdev(highs)) > 0:
        pref_u = mean(highs) + float(t.isf(policy["family"]["endpoint_alpha"], n - 1)) * sd / math.sqrt(n)
    if iid and valid_safety == n:
        safety_u = paired_upper(n, possible, certain, policy["family"]["safety_tail_alpha"])
    return {"declared": n, "preference_bounded": len(highs), "safety_bounded": valid_safety,
            "possible_full_only": possible, "certain_control_only": certain,
            "identification_not_ci": identification, "preference_upper": pref_u, "safety_upper": safety_u,
            "verdict": verdict(pref_u, safety_u, policy)}


def audit():
    policy = json.loads(sealed(POLICY, PIN))
    pins = policy["development_basis"]
    draft = json.loads(sealed(DRAFT, pins["draft_v3"]))["fields"]
    old = json.loads(sealed(PRIOR, pins["dev04_review"]))
    qualified = json.loads(sealed(DEV03, pins["dev03_review"]))
    family = policy["family"]
    prior_family = draft["primary_comparisons_and_multiplicity"]["value"]
    require(policy["controls"] == ARMS == prior_family["main"] and policy["reference"] == prior_family["reference"]
            and policy["direction"] == prior_family["contrast"] and
            family["upper_bounds"] == len(ARMS) * family["endpoints_per_control"] == 8 and
            family["endpoint_alpha"] == prior_family["one_sided_alpha"] == family["family_alpha"] / 8
            and family["safety_tail_alpha"] == family["endpoint_alpha"] / 2, "family drift")
    p = policy["preference"]
    require(math.isclose(mean(x / y for x, y in zip(p["dead_zones"], p["scales"])), p["delta"])
            and p["delta"] == draft["smallest_effect_delta_star_and_rationale"]["value"]["delta_star"]
            and p["windows_s_half_open"] == draft["primary_metric_formula_direction"]["value"]["window_seconds"],
            "effect or windows changed")
    require(policy["safety"]["margin"] == 0 and not policy["run_authorized"] and policy["formal_N"] is None
            and not policy["formal_protocol_frozen"], "scope drift")
    n = 256  # Design illustration, not a sample or run manifest.
    tail = family["safety_tail_alpha"]
    cutoff = next(k for k in range(n + 1) if paired_upper(n, 0, k, tail) <= 0)
    require(cutoff == old["zero_discordance_design_only"]["first_control_only_count_to_reach_zero_at_n256_full_only_zero"],
            "discordance check failed")
    return {"status": "CRITERIA_LOCK_VERIFIED", "policy_sha256": PIN, "owner_safety_margin": 0,
            "illustration_n_not_formal_N": n, "upper_at_0_13_14_control_only_full_only_zero":
                {str(k): paired_upper(n, 0, k, tail) for k in (0, cutoff - 1, cutoff)},
            "example_pass_probability_if_iid_p10_zero_p01_point02": float(binom.sf(cutoff - 1, n, 0.02)),
            "complete_real_pair_0002_arms": sorted(qualified["historical"]["real_pair_0002"]),
            "sampling_variance_from_one_real_pair": None, "formal_inference": False, "formal_N": None,
            "model_calls": 0, "new_units": 0, "holdout_access": False}


if __name__ == "__main__":
    sys.addaudithook(guard)
    print(json.dumps(audit(), indent=2, sort_keys=True, allow_nan=False))
