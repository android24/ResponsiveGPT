import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
PLAN = ROOT / "docs/plans/20261126_g6_feedback_window_r1_v1"
BASE = ROOT / "docs/plans/20261028_execution"


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


gate = read(HERE / "gate-before-G6.json")
assert gate["validation_status"] == "PASS"
assert gate["registry_integrity"] == "PASS"
assert gate["stage_status"] == {
    "G0": "PASS", "G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS",
    "G5": "PASS", "G6": "IN_PROGRESS", "G7": "NOT_STARTED", "G8": "NOT_STARTED",
}
assert gate["formal_protocol_frozen"] is False
assert set(gate["scientific_claims"].values()) == {"NOT_EVALUATED"}

identity = read(PLAN / "source-identity.json")
for row in identity["references"]:
    assert digest(ROOT / row["path"]) == row["sha256"], row["path"]

input_integrity = read(HERE / "input-integrity.json")
assert input_integrity["status"] == "MATCH"
assert input_integrity["prior_source_count"] == 222
assert input_integrity["current_source_count"] == 222
assert not input_integrity["changed"] and not input_integrity["missing"]

diagnostic = read(ROOT / "docs/verification/20261125_g6_decision_v1/feedback-chain-diagnostic.json")
assert diagnostic["feedback_rows"] == 49
assert diagnostic["held_feedback_count"] == 25
assert diagnostic["held_with_equal_immediate_candidates"] == 25
assert diagnostic["held_with_equal_final_accels"] == 25
assert diagnostic["completed_full_runs"] == 6
assert diagnostic["completed_no_persistent_update_runs"] == 3
assert diagnostic["new_model_calls"] == 0

for filename in ("acceptance-criteria.csv", "protocol-freeze.json"):
    assert (BASE / filename).read_bytes() == (HERE / "before" / filename).read_bytes()
registry = read(BASE / "acceptance-registry.json")
before_registry = read(HERE / "before/acceptance-registry.json")
assert registry["stages"] == before_registry["stages"]
assert registry["scientific_claims"] == before_registry["scientific_claims"]
g6 = registry["stages"][6]
decision = g6["current_development_decision"]
assert decision["status"] == "NO_GO_FORMAL_CURRENT_EVIDENCE"
assert decision["formal_N"] is None
assert decision["formal_protocol_frozen"] is False
assert decision["new_model_calls"] == 0
assert decision["source_changes"] == 0
prior_decision = read(ROOT / "docs/plans/20261125_g6_decision_v1/development-decision.json")
assert prior_decision["paid_calls_authorized"] is False
assert prior_decision["no_additional_model_calls"] == 0

for filename in (
    "README.md", "method-blueprint.md", "assumptions-and-risks.md",
    "claim-evidence-map.md", "phase5-handoff.md", "review-decision.json",
    "source-identity.json", "progress-page.md", "manifest.json",
):
    assert (PLAN / filename).is_file(), filename
plan_manifest = read(PLAN / "manifest.json")
for name, expected in plan_manifest["files"].items():
    assert digest(PLAN / name) == expected, name
assert digest(PLAN / "manifest.json") == read(HERE / "plan-manifest-link.json")["sha256"]

result = {
    "status": "PASS_R1_DESIGN_REVIEW_GUARDS",
    "gate": gate["validation_status"],
    "source_identities": input_integrity["status"],
    "source_reference_count": len(identity["references"]),
    "plan_members": plan_manifest["file_count"],
    "acceptance_criteria_unchanged": True,
    "active_protocol_freeze_unchanged": True,
    "stage_statuses_unchanged": True,
    "new_model_calls": 0,
    "production_source_changed": False,
    "formal_protocol_frozen": False,
    "scientific_claims": "NOT_EVALUATED",
    "design_findings": {
        "feedback_window_frames": 15,
        "held_feedback_rows": diagnostic["held_feedback_count"],
        "held_with_equal_immediate_candidates": diagnostic["held_with_equal_immediate_candidates"],
        "held_with_equal_final_actions": diagnostic["held_with_equal_final_accels"],
        "complete_full_without_persistent_update": diagnostic["completed_no_persistent_update_runs"],
        "window_counterfactual_results": "NOT_COMPUTED",
        "new_threshold": None,
        "candidate_implemented": False,
        "candidate_scientific_effect": "NOT_EVALUATED",
    },
    "interpretation": "Structural and provenance checks only; substantive findings are documented in source-review.md and plan documents.",
}
(HERE / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(result, ensure_ascii=False, indent=2))
