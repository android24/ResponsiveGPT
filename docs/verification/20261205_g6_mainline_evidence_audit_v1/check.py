"""Read only public development summaries and version receipts; never dispatch a job."""
import hashlib
import json
from math import isclose
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PLAN = ROOT / "docs/plans/20261028_execution"
DEV = ROOT / "docs/verification"


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, label):
    if not condition:
        raise ValueError(label)


def main():
    registry = read(PLAN / "acceptance-registry.json")
    g6 = next(stage for stage in registry["stages"] if stage["id"] == "G6")
    ids = {f"DEV-{n:02}" for n in range(1, 8)}
    records = g6["evidence_records"]
    require(len(records) == 7 and {r["criterion_id"] for r in records} == ids
            and all(r["result"] == "HOLD" for r in records), "live DEV statuses changed")
    require(g6["status"] == "IN_PROGRESS" and g6["current_development_decision"]["formal_N"] is None
            and registry["scientific_claims"] == {f"C{i}": "NOT_EVALUATED" for i in range(1, 6)},
            "formal status changed")
    freeze = read(PLAN / "protocol-freeze.json")
    empty = [k for k in freeze["required_before_G6_pass"] if freeze["fields"][k] is None]
    require(not freeze["formal_protocol_frozen"] and len(empty) == 15, "active freeze changed")

    prior = read(DEV / "20261129_g6_r4_unit2_unstarted_v1/prior-pass-records.json")
    require({r["criterion_id"] for r in prior} == {"DEV-01", "DEV-02", "DEV-03", "DEV-07"}
            and all(r["result"] == "PASS" for r in prior), "archived records")
    bound = prior[0]["code_sha256"]
    require(len(bound) == 298 and all(r["code_sha256"] == bound for r in prior), "bound source set")
    changed = {p: digest(ROOT / p) for p, old in bound.items() if digest(ROOT / p) != old}
    require(set(changed) == {"src/responsivegpt/application/g6_cloud_contract.py",
                             "src/responsivegpt/application/g6_cloud_runtime.py",
                             "src/responsivegpt/interface/g6_cloud_development.py",
                             "tests/test_g6_r4_dispatch_budget.py"}, "source delta changed")

    cohort = read(DEV / "20261125_g6_decision_v1/analysis.json")
    arms = ("fixed_profile", "full_history_direct", "transparent_update", "respond_pattern_plus_transparent")
    comp = [cohort["comparisons"][a] for a in arms]
    pairs = [c["observed_pairs"] for c in comp]
    require(cohort["independent_declared_units"] == 7 and len(cohort["complete_five_arm_units"]) == 1
            and cohort["cohort_statuses"] == {"COMPLETED": 22, "FAILED": 10, "INTERRUPTED_OR_LAUNCH_FAILED": 3}
            and pairs == [4, 3, 2, 5], "legacy cohort denominator")
    require(all(lo < 0 < hi for lo, hi in (c["full_cohort_identification_interval"] for c in comp)),
            "legacy cohort identification bounds")

    pair = read(DEV / "20261201_g6_pair_0002_live_v1/terminal-review.json")
    losses = {a["arm"]: a["frozen_value"] for a in pair["arms"]}
    gain = losses["fixed_profile"] - losses["full"]
    require(pair["technical_pair_pass"] and pair["pair_contrast_eligible"] and len(losses) == 2
            and all(a["frames"] == 900 and a["frozen_checks"] == 300 for a in pair["arms"])
            and isclose(gain, pair["descriptive_loss_fixed_minus_full"]) and round(gain, 8) == 0.00084460,
            "real pair or contrast sign")

    sc = read(DEV / "20261205_g6_sc1_registered_results_v2/results.json")
    require(sc["totals"]["slots"] == 12 and all(sc["verdicts"][k]["status"] ==
            "PERSONAL_DIRECTION_SUPPORTED_IN_FIXTURE" for k in ("following_margin_s", "progress_speed_mps")),
            "short-term fixture verdict")
    wc = read(DEV / "20261205_g6_write_context_registered_v1/result.json")
    diffs = {k: round(v["allow"] - v["block"], 6) for k, v in wc["cells"].items()}
    require(diffs == {"low:limited": 0.005864, "low:room": 0.106943, "high:limited": -0.012371,
                      "high:room": -0.116479} and wc["summary"]["joint"] == "PREDICTION_NOT_MET"
            and all(v["exercise"] == "EXPECTED_SPEED_DIRECTION" for v in wc["cells"].values()),
            "write mechanism or primary behavioral verdict")
    print(json.dumps(dict(held=sorted(ids), empty_fields=empty, changed_since_prior_pass=changed,
                          legacy_complete_pairs=dict(zip(arms, pairs)), fixed_minus_full=gain,
                          write_allow_minus_block=diffs), indent=2))


if __name__ == "__main__":
    main()
