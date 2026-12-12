"""Recheck candidate DEV-04 criteria using only explicitly sealed development inputs."""
from collections import Counter
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import sys

from scipy.stats import beta

from scripts.audit_g6_development_exposure import guard


ROOT = Path(__file__).resolve().parents[1]
DEV03 = "docs/verification/20261205_g6_dev03_qualified_report_v2/review.json"
DRAFT = "docs/plans/20261125_g6_decision_v1/protocol-draft-v3.json"
OLD = "docs/verification/20261125_g6_decision_v1/analysis.json"
OLD_FRAMES = "docs/verification/20261125_g6_decision_v1/safety-frame-audit.json"
WRITE = "docs/verification/20261205_g6_write_context_registered_v1/result.json"
PINS = {
    DEV03: "d56c2b498f95a6b5c2f41e5c0180260401fbb88a9f0da6064984fb8e2ddb7259",
    DRAFT: "bccf8d753bbecc060c5ae1416168ce9b41bc210847971c90de255490950eb81b",
    OLD: "eaae8178f451c1d2a8117b7b7be7f23756f734e321cfac4d2b2c8428baf617cf",
    OLD_FRAMES: "2d609be228a6dbc7702d5d8d4ac2cff2f39974ff1b7efbf7a8a1b7266d853b80",
    WRITE: "2396b785b667fdd6002bea31a477c2ab02fbcec16a64fafc0970351503f40de8",
}
BASES = {
    "public_five": "runs/g6_public_fixture_admission_v1/runs",
    "real_pair_0002": "docs/plans/20261201_g6_presend_real_pair_0002/runs",
    "write_eight": "runs/g6_write_context_dev_v1",
}
ARMS = ["fixed_profile", "full_history_direct", "transparent_update", "respond_pattern_plus_transparent"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, digest):
    p = ROOT / path
    require(p.resolve() == p and p.is_relative_to(ROOT), "untrusted path")
    data = p.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, f"seal mismatch: {path}")
    return data


def clock(value, expected):
    return type(value) in (int, float) and math.isclose(value, expected, abs_tol=1e-8, rel_tol=0)


def safety(rows, user):
    counts = Counter(dict.fromkeys(("observed", "collision", "hard_violation", "unknown",
                                    "infeasible", "intervention"), 0))
    positive_by_episode = [0, 0, 0]
    previous = -1
    for row in rows:
        i, ex = row["source_frame"], row["execution"]
        require(type(i) is int and previous < i < 900, "duplicate, unordered or out-of-scope frame")
        previous = i
        obs, out, risk, d = (ex[k] for k in ("observation", "outcome", "risk", "decision_result"))
        episode = f"episode:{i // 300}"
        require(row["episode_id"] == out["episode_id"] == episode
                and all(v.get("user_id") == user for v in (obs, out, risk, d))
                and obs == out["observation"] and obs["source_frame"] == risk["source_frame"] == i
                and d["decision_id"] == f"{episode}:frame:{i}"
                and clock(obs["source_time_s"], i / 5) and clock(d["source_time_s"], i / 5)
                and clock(out["outcome_time_s"], (i + 1) / 5)
                and clock(out["episode_time_s"], (i % 300 + 1) / 5), "owner or clock mismatch")
        collision, compliance = out.get("collision"), d.get("compliance")
        valid_risk = risk.get("validity") == "valid"
        hard = valid_risk and compliance == "violation"
        unknown = type(collision) is not bool or not valid_risk or compliance not in ("compliant", "violation")
        counts.update(dict(observed=1, collision=collision is True, hard_violation=hard, unknown=unknown,
                           infeasible=risk["feasibility"] == "known_infeasible",
                           intervention="common_constraint_projection" in ex["controller"]["intervention_reasons"]))
        positive_by_episode[i // 300] += collision is True or hard
    any_event = bool(sum(positive_by_episode))
    certified = counts["observed"] == 900 and not counts["unknown"]
    return {"frames": dict(counts), "positive_frames_by_episode": positive_by_episode,
            "event_interval": [int(any_event), int(any_event or not certified)]}


def paired_upper(n, possible_full_only, certain_control_only, tail):
    require(n > 0 and 0 <= possible_full_only <= n and 0 <= certain_control_only <= n
            and 0 < tail < 0.5, "invalid paired inputs")
    a, b = possible_full_only, certain_control_only
    upper = 1 if a == n else beta.isf(tail, a + 1, n - a)
    lower = 0 if b == 0 else beta.ppf(tail, b, n - b + 1)
    return float(upper - lower)


def audit():
    raw = {p: json.loads(sealed(p, h)) for p, h in PINS.items()}
    draft = raw[DRAFT]["fields"]
    family = draft["primary_comparisons_and_multiplicity"]["value"]
    tail = family["safety_internal_one_sided_alpha"]
    delta = (0.1 / 2.5 + 0.1 / 2.5 + 0.5 / 20) / 3
    require(math.isclose(delta, draft["smallest_effect_delta_star_and_rationale"]["value"]["delta_star"])
            and family["main"] == ARMS and family["contrast"] == "full_minus_control"
            and family["reference"] == "full" and not family["formal_adoption"]
            and family["preference_and_safety_joint_upper_bounds"] == 8
            and family["one_sided_alpha"] == family["family_alpha"] / 8 == 2 * tail
            and draft["safety_margin_and_rationale"]["value"] is None, "criteria drift")
    review = raw[DEV03]
    groups = {}
    for group, base in BASES.items():
        results = {}
        for slot, item in review["historical"][group].items():
            require(Path(slot).name == slot, "invalid slot")
            directory = Path(base) / slot
            hashes = item["input_sha256"]
            config = json.loads(sealed(directory / "config.json", hashes["config.json"]))
            users = config["users"]
            require(len(users) == 1 and isinstance(users[0], str) and users[0], "ambiguous owner")
            blob = sealed(directory / "trajectory.jsonl.gz", hashes["trajectory.jsonl.gz"])
            with gzip.open(io.BytesIO(blob), "rt") as f:
                result = safety(map(json.loads, f), users[0])
            results[slot] = dict(result, trajectory_sha256=hashes["trajectory.jsonl.gz"])
        groups[group] = results
    require([len(v) for v in groups.values()] == [5, 2, 8], "unexpected inventory")
    totals = {g: dict(sum((Counter(s["frames"]) for s in slots.values()), Counter()))
              for g, slots in groups.items()}
    require(Counter(totals["write_eight"]) == Counter(raw[WRITE]["safety_over_verified_frames"]),
            "registered safety counts differ")
    pair = {k.split("__")[-1]: v["preference_loss"] for k, v in review["historical"]["real_pair_0002"].items()}
    old = raw[OLD]
    older = {}
    for arm in ARMS:
        s, p = old["safety"]["comparisons"][arm], old["comparisons"][arm]
        u = paired_upper(s["declared_units"], s["possible_full_only"], s["certain_control_only"], tail)
        require(math.isclose(u, s["conditional_iid_paired_risk_difference_upper"]), "old safety bound mismatch")
        rows = {(r["unit_id"], r["arm"]): r for r in old["outcomes"]}
        diffs = []
        for unit in sorted({u for u, _ in rows}):
            f, c = (rows[unit, a]["loss_interval"] for a in ("full", arm))
            diffs.append([f[0] - c[1], f[1] - c[0]])
        require(len(diffs) == p["declared_units"], "missing declared unit")
        bounds = [sum(x[j] for x in diffs) / len(diffs) for j in (0, 1)]
        require(all(math.isclose(x, y) for x, y in zip(bounds, p["full_cohort_identification_interval"])),
                "old preference identification interval mismatch")
        older[arm] = {"all_declared_preference_interval": bounds, "complete_pairs": p["observed_pairs"],
                      "conditional_paired_safety_upper_not_inferential": u}
    return {"status": "REVIEW_COMPLETE_DEV04_HOLD", "inputs_sha256": PINS, "slots": groups,
            "frame_totals_nonzero_counts": totals, "candidate_family": family,
            "operational_delta": delta, "formal_safety_margin": None, "formal_inference": False,
            "pair_0002_descriptive_full_minus_fixed": pair["full"] - pair["fixed_profile"],
            "write_mechanism_allow_minus_block_not_baseline_pairs": review["sealed_pairs"],
            "older_seven_declared_units_separate": older, "older_run_statuses": old["cohort_statuses"],
            "older_frame_counts": {k: v for k, v in raw[OLD_FRAMES].items() if k.startswith("observed_")},
            "zero_discordance_design_only": {"n256_upper": paired_upper(256, 0, 0, tail),
                "first_control_only_count_to_reach_zero_at_n256_full_only_zero":
                    next(k for k in range(257) if paired_upper(256, 0, k, tail) <= 0),
                "n_for_positive_margins_not_adopted": {
                    str(m): math.ceil(math.log(tail) / math.log1p(-m)) for m in (0.01, 0.02)}},
            "model_calls": 0, "new_units": 0, "formal_outcomes_read": False}


if __name__ == "__main__":
    sys.addaudithook(guard)
    print(json.dumps(audit(), indent=2, sort_keys=True, allow_nan=False))
