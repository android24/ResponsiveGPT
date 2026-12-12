"""Check design boundaries by CDF inversion and reconstruct widths from slot intervals."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from math import isclose, sqrt
from pathlib import Path
from statistics import mean, stdev

from scipy.stats import binom, chi2, t


def check(ok, message):
    if not ok:
        raise ValueError(message)


def verify(report):
    root = Path(__file__).resolve().parents[3]
    path = "docs/verification/20261125_g6_decision_v1/analysis.json"
    raw = (root / path).read_bytes()
    check(sha256(raw).hexdigest() == report["inputs_sha256"][path], "source identity")
    rows = json.loads(raw)["outcomes"]
    slots = {(r["unit_id"], r["arm"]): r for r in rows}
    users = sorted({k[0] for k in slots})
    design = report["precision_design"]
    cap, width = design["capacity_not_formal_N"], design["target_halfwidth"]
    max_sd = design["max_paired_sd_at_capacity"]
    check(isclose(t.sf(width * sqrt(cap) / max_sd, cap - 1), .00625), "capacity SD ceiling")
    scenarios, censored = {}, []
    for arm, observed in report["historical_matched"].items():
        differences, widths = [], []
        for user in users:
            f, c = slots[user, "full"], slots[user, arm]
            if all(r["batch_status"] == "COMPLETED" for r in (f, c)):
                differences.append(f["frozen_loss"] - c["frozen_loss"])
            else:
                widths.append(sum(r["loss_interval"][1] - r["loss_interval"][0] for r in (f, c)))
        check(sorted(widths) == sorted(observed["censored_pair_widths"])
              and isclose(mean(differences), observed["mean_complete"])
              and len(differences) == observed["complete_pairs"], arm)
        censored.extend(widths)
        # Assume future complete-pair sample SD equals the historical point SD exactly.
        # Invert the joint SD-upper criterion without using a chi-square quantile.
        sd = stdev(differences)
        passing = next((n for n in range(2, cap + 1)
                        if chi2.cdf((n - 1) * (sd / max_sd) ** 2, n - 1) <= .05 / 4), None)
        scenarios[arm] = {"complete_pairs_now": len(differences),
                          "minimum_complete_dev_pairs_if_sd_unchanged_within_capacity": passing}
    safety = report["safety_design"]
    risk = 1 - safety["internal_tail_alpha"] ** (1 / cap)
    first = next(k for k in range(1, cap + 1) if binom.sf(k - 1, cap, risk) <= safety["internal_tail_alpha"])
    check(isclose(risk, safety["zero_discordance_upper_at_capacity"])
          and first == safety["minimum_control_only_at_capacity_if_no_possible_full_only_for_upper_le_zero"],
          "binomial inversion")
    budget = 2 * width * cap
    check(isclose(budget, design["total_identification_width_budget"]), "width budget")
    return {
        "status": "OFFLINE_CHECKS_PASS_NOT_GATE_PASS",
        "conditional_variance_scenarios_not_a_sample_size_or_an_allocation": scenarios,
        "censored_comparison_unit_rows_not_independent_units": len(censored),
        "single_censor_exceeds_width_budget_count": sum(w > budget for w in censored),
        "zero_width_censored_pairs_still_not_completed": censored.count(0.0),
        "smallest_positive_censored_width_over_capacity": min(x for x in censored if x > 0) / cap,
        "capacity_control_only_boundary_confirmed_via_binomial_survival": first,
        "historical_noncomplete_slot_categories": dict(Counter(x["category"] for x in json.loads(raw)["failures"])),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = verify(json.loads(args.report.read_text()))
    with args.output.open("x") as out:
        json.dump(result, out, indent=2, allow_nan=False)
        out.write("\n")
