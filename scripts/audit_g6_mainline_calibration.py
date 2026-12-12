"""Reconcile sealed development evidence against the v3 design. No experiment runner."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import mean, stdev

from scipy.stats import beta, chi2, t


ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/verification"
DRAFT = "docs/plans/20261125_g6_decision_v1/protocol-draft-v3.json"
HIST = f"{DOCS}/20261125_g6_decision_v1"
R4 = f"{DOCS}/20261128_g6_r4_cloud_live_v2"
FRESH = f"{DOCS}/20261129_g6_clarify_fresh_v1"
PINS = {
    DRAFT: "bccf8d753bbecc060c5ae1416168ce9b41bc210847971c90de255490950eb81b",
    f"{HIST}/safety-frame-audit.json": "2d609be228a6dbc7702d5d8d4ac2cff2f39974ff1b7efbf7a8a1b7266d853b80",
    f"{R4}/manifest.json": "f81f32779ebf770b40e893c5593f3dae330d29622ba51cdb8ff91fe94c6fe410",
    f"{FRESH}/manifest.json": "0f3670f32e2bef6a4bf16537c2e3bdc63d0a9208e4d379454fe7d84b9526456d",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def group_units(rows, arms):
    units = defaultdict(dict)
    for row in rows:
        unit, arm = row["unit_id"], row["arm"]
        require(arm not in units[unit], f"duplicate {unit}/{arm}")
        lo, hi = row["loss_interval"]
        require(0 <= lo <= hi and math.isfinite(hi), "invalid loss interval")
        if row["observed"]:
            require(row["batch_status"] == "COMPLETED" and row["frames"] == 900
                    and lo == hi == row["frozen_loss"], "invalid observed loss")
        else:
            require(row["frozen_loss"] is None, "unobserved loss must remain unknown")
        units[unit][arm] = row
    require(units and all(set(u) == set(arms) for u in units.values()), "missing/extra slot")
    return units


def safety_event(row, event_slots):
    if row["slot_id"] in event_slots:
        return (1, 1)
    return (0, 0) if row["frames"] == 900 and row["batch_status"] == "COMPLETED" else (0, 1)


def risk_upper(possible10, certain01, n, tail):
    require(0 <= possible10 <= n - certain01 <= n, "invalid discordance counts")
    upper = 1.0 if possible10 == n else beta.isf(tail, possible10 + 1, n - possible10)
    lower = 0.0 if certain01 == 0 else beta.ppf(tail, certain01, n - certain01 + 1)
    return float(upper - lower)


def compare(units, arm, ref, event_slots, cap, alpha, sd_alpha, width):
    paired, bounds, censored_widths = [], [], []
    possible10 = certain01 = 0
    for u in units.values():
        f, c = u[ref], u[arm]
        fl, fu = f["loss_interval"]
        cl, cu = c["loss_interval"]
        lo, hi = fl - cu, fu - cl
        bounds.append((lo, hi))
        if f["observed"] and c["observed"]:
            paired.append(f["frozen_loss"] - c["frozen_loss"])
        else:
            censored_widths.append(hi - lo)
        fe, ce = safety_event(f, event_slots), safety_event(c, event_slots)
        possible10 += fe[1] == 1 and ce[0] == 0
        certain01 += fe[1] == 0 and ce[0] == 1
    n = len(paired)
    require(n >= 2, "no complete-pair variance estimate")
    sd = stdev(paired)
    sd_upper = sd * math.sqrt((n - 1) / chi2.ppf(sd_alpha, n - 1))
    half_cap = t.isf(alpha, cap - 1) * sd_upper / math.sqrt(cap)
    return {
        "complete_pairs": n, "mean_complete": mean(paired), "complete_sd": sd,
        "conditional_sd_upper": sd_upper, "conditional_halfwidth_at_capacity": half_cap,
        "conditional_precision_fits": bool(half_cap <= width),
        "identification_interval_all_declared": [mean(col) for col in zip(*bounds)],
        "censored_pair_widths": censored_widths,
        "single_censor_exceeds_total_width_budget": sum(w > 2 * width * cap for w in censored_widths),
        "possible_full_only": possible10, "certain_control_only": certain01,
        "conditional_safety_upper": risk_upper(possible10, certain01, len(units), alpha / 2),
    }


def reconcile(archive):
    inputs = {}

    def read(rel, pin, root=ROOT, *, parse=True):
        data = (root / rel).read_bytes()
        require(sha256(data).hexdigest() == pin, f"identity mismatch: {rel}")
        inputs[rel] = pin
        return json.loads(data) if parse else data

    def member(name):
        return read(name, PINS[name])

    draft = member(DRAFT)
    freeze = read(draft["active_freeze"]["path"], draft["active_freeze"]["sha256"])
    hist = read(draft["source"]["path"], draft["source"]["sha256"])
    fields = draft["fields"]
    family = fields["primary_comparisons_and_multiplicity"]["value"]
    arms, ref = family["main"], family["reference"]
    cap, alpha = draft["pool"]["capacity"], family["one_sided_alpha"]
    delta = fields["smallest_effect_delta_star_and_rationale"]["value"]["delta_star"]
    anchor = fields["smallest_effect_delta_star_and_rationale"]["value"]["source"]
    read(anchor["path"], anchor["sha256"], parse=False)
    scales = fields["primary_metric_formula_direction"]["value"]["normalization"]
    zones = {"following_margin_s": 0.1, "comfort_jerk_mps3": 0.1, "progress_speed_mps": 0.5}
    contributions = {k: z / scales[k] / len(zones) for k, z in zones.items()}
    width = delta / 2
    require(not freeze["formal_protocol_frozen"] and not draft["executable"]
            and draft["formal_N"] is None, "not a development-only draft")
    require(math.isclose(sum(contributions.values()), delta)
            and alpha == family["family_alpha"] / (2 * len(arms))
            and alpha / 2 == family["safety_internal_one_sided_alpha"], "design mismatch")
    units = group_units(hist["outcomes"], [*arms, ref])
    audit = member(f"{HIST}/safety-frame-audit.json")
    slots = {r["slot_id"] for r in hist["outcomes"]}
    events = {r["slot_id"] for r in audit["events"]}
    require(events <= slots and sum(r["frames"] for r in hist["outcomes"]) == audit["observed_physical_frames"],
            "safety coverage mismatch")
    result = {}
    for arm in arms:
        r = compare(units, arm, ref, events, cap, alpha, family["family_alpha"] / len(arms), width)
        old = hist["comparisons"][arm]
        require(r["complete_pairs"] == old["observed_pairs"]
                and math.isclose(r["mean_complete"], old["mean"])
                and all(math.isclose(a, b) for a, b in zip(r["identification_interval_all_declared"],
                                                           old["full_cohort_identification_interval"]))
                and math.isclose(r["conditional_halfwidth_at_capacity"],
                                 hist["precision"][arm]["halfwidth_at_256_using_sd_upper"])
                and math.isclose(r["conditional_safety_upper"],
                                 hist["safety"]["comparisons"][arm]["conditional_iid_paired_risk_difference_upper"]),
                f"reconciliation failed: {arm}")
        result[arm] = r
    r4_seal = member(f"{R4}/manifest.json")
    r4 = read(f"{R4}/candidate-review.json", r4_seal["files"]["candidate-review.json"], archive)
    fresh_seal = member(f"{FRESH}/manifest.json")
    fresh = read(f"{FRESH}/verification.json", fresh_seal["files"]["verification.json"])
    require(r4["full"]["status"] == "NOT_STARTED_BATCH_STOP"
            and [x["control"] for x in r4["paired_frozen_loss"]] == arms
            and all(not x["observed_pair"] for x in r4["paired_frozen_loss"])
            and r4["observed_pair_count"] == 0, "R4 classification changed")
    pairs = fresh["independent_result"]["paired_means"]
    require(set(pairs) == {"ASK_minus_DEFER", "ASK_minus_DQ1", "DEFER_minus_DQ1"},
            "unexpected mechanism comparison")
    tail = alpha / 2
    min_control_only = next((k for k in range(cap + 1) if risk_upper(0, k, cap, tail) <= 0), None)
    return {
        "status": "DEVELOPMENT_CALIBRATION_ONLY", "inputs_sha256": inputs,
        "scope": {"historical_full_version_units": len(units),
                  "historical_slots": dict(Counter(r["batch_status"] for r in hist["outcomes"])),
                  "r4_units": r4["independent_development_units"], "r4_observed_pairs": 0,
                  "mechanism_only_units": fresh["summary"]["enrolled"],
                  "mechanism_contrasts": list(pairs), "new_primary_pairs_from_these_two_bundles": 0},
        "candidate_effect": {"delta": delta, "dead_zone_contributions": contributions,
                             "equivalent_single_dimension_reduction": {k: 3 * delta * v for k, v in scales.items()}},
        "precision_design": {"capacity_not_formal_N": cap, "target_halfwidth": width,
                             "max_paired_sd_at_capacity": width * math.sqrt(cap) / t.isf(alpha, cap - 1),
                             "total_identification_width_budget": 2 * width * cap},
        "historical_matched": result,
        "safety_design": {"internal_tail_alpha": tail, "zero_discordance_upper_at_capacity": risk_upper(0, 0, cap, tail),
                          "minimum_control_only_at_capacity_if_no_possible_full_only_for_upper_le_zero": min_control_only,
                          "adopted_margin": None},
        "active_freeze_missing_required_fields": [k for k in freeze["required_before_G6_pass"] if freeze["fields"][k] is None],
        "decision": {"DEV-04": "HOLD", "DEV-05": "HOLD", "DEV-06": "HOLD", "formal_N": None,
                     "formal": "NO_GO", "new_external_calls": 0},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="read-only R4 archive root")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = reconcile(args.archive)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
