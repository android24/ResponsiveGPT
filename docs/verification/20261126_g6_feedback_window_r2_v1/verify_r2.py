import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
PLAN = ROOT / "docs/plans/20261126_g6_feedback_window_r2_v1"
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

source_refs = read(PLAN / "source-references.json")
for row in source_refs["references"]:
    assert digest(ROOT / row["path"]) == row["sha256"], row["path"]
r1_manifest = read(ROOT / "docs/plans/20261126_g6_feedback_window_r1_v1/manifest.json")
assert r1_manifest["status"] == "SEALED"
assert digest(ROOT / "docs/plans/20261126_g6_feedback_window_r1_v1/manifest.json") == source_refs["references"][0]["sha256"]

input_integrity = read(HERE / "input-integrity.json")
assert input_integrity["status"] == "MATCH"
assert input_integrity["prior_source_count"] == input_integrity["current_source_count"] == 222
assert not input_integrity["changed"] and not input_integrity["missing"]

for filename in ("acceptance-criteria.csv", "protocol-freeze.json"):
    assert (BASE / filename).read_bytes() == (HERE / "before" / filename).read_bytes()
registry = read(BASE / "acceptance-registry.json")
before_registry = read(HERE / "before/acceptance-registry.json")
assert registry["stages"] == before_registry["stages"]
assert registry["scientific_claims"] == before_registry["scientific_claims"]
g6 = registry["stages"][6]
decision = g6["current_development_decision"]
assert decision["status"] == "NO_GO_FORMAL_CURRENT_EVIDENCE"
assert decision["formal_N"] is None and decision["formal_protocol_frozen"] is False
assert decision["new_model_calls"] == 0 and decision["source_changes"] == 0
assert decision["method_design_review"]["status"] == "R1_COMPLETE_R2_DESIGN_REQUIRED"
assert "R2" in decision["next_work_package"]

candidate = read(PLAN / "design-decision.json")
assert candidate["status"] == "CANDIDATE_METHOD_SPEC_COMPLETE_NOT_IMPLEMENTED"
assert candidate["active_method_version"] == "responsivegpt_risk_conditioned_feedback_v1"
assert candidate["candidate_adopted"] is False
assert candidate["production_source_changed"] is False
assert candidate["model_calls"] == 0
assert candidate["simulations_or_tests_run"] == 0
plan_manifest = read(PLAN / "manifest.json")
for name, expected in plan_manifest["files"].items():
    assert digest(PLAN / name) == expected, name
assert digest(PLAN / "manifest.json") == read(HERE / "plan-manifest-link.json")["sha256"]

result = {
    "status": "PASS_R2_CANDIDATE_SPEC_GUARDS",
    "gate": gate["validation_status"],
    "source_identities": input_integrity["status"],
    "source_reference_count": len(source_refs["references"]),
    "plan_members": plan_manifest["file_count"],
    "acceptance_criteria_unchanged": True,
    "active_protocol_freeze_unchanged": True,
    "stage_statuses_unchanged": True,
    "active_method_v1_unchanged": True,
    "candidate_adopted": False,
    "production_source_changed": False,
    "new_model_calls": 0,
    "simulations_or_tests_run": 0,
    "formal_protocol_frozen": False,
    "scientific_claims": "NOT_EVALUATED",
    "interpretation": "Specification and structural provenance checks only; no candidate behavior has been executed.",
}
(HERE / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(result, ensure_ascii=False, indent=2))
