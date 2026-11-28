"""Validate plan completeness only; never claims a repair is implemented."""
import csv
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def inspect():
    checks = []
    def require(name, condition):
        checks.append({"check": name, "passed": bool(condition)})
    plan = json.loads((HERE / "repair-plan.json").read_text())
    audit_dir = ROOT / "docs/audits/20261107_independent_code_v1"
    audit = json.loads((audit_dir / "findings.json").read_text())
    rows = list(csv.DictReader((HERE / "issue-matrix.csv").open()))
    report = (HERE / "README.md").read_text()
    expected = {f"F{i:02d}" for i in range(1,18)}
    require("all_17_findings_exactly_once", {x["id"] for x in plan["findings"]} == expected and len(plan["findings"]) == 17)
    require("all_17_mandatory_and_open", all(x["mandatory"] is True and x["status"] == "OPEN" for x in plan["findings"]))
    require("six_architecture_controls_mandatory_and_open", len(plan["architecture_controls"]) == 6 and
            {x["id"] for x in plan["architecture_controls"]} == {f"A{i:02d}" for i in range(1,7)} and
            all(x["mandatory"] is True and x["status"] == "OPEN" for x in plan["architecture_controls"]))
    arch_rows = list(csv.DictReader((HERE / "architecture-matrix.csv").open()))
    require("architecture_has_tests_closure_and_csv", len(arch_rows) == 6 and
            {x["id"] for x in arch_rows} == {x["id"] for x in plan["architecture_controls"]} and
            all(x["planned_tests"] and x["closure_condition"] for x in plan["architecture_controls"]))
    require("csv_complete_and_no_optional_rows", {x["id"] for x in rows} == expected and len(rows) == 17
            and all(x["mandatory"] == "True" and x["status"] == "OPEN" for x in rows))
    require("report_has_all_17_issue_cards", re.findall(r"^### (F\d+) ·", report, re.M) == [f"F{i:02d}" for i in range(1,18)])
    audit_by_id = {x["id"]: x for x in audit}
    keys = []
    for task in plan["findings"]:
        require(task["id"] + "_detailed_and_testable", len(task["changes"]) >= 3 and len(task["regression_cases"]) >= 3
                and bool(task["closure_condition"]) and bool(task["planned_tests"]))
        require(task["id"] + "_original_counterexamples_preserved", task["original_evidence"]["keys"] == audit_by_id[task["id"]]["evidence_keys"])
        require(task["id"] + "_existing_paths_resolve", all((ROOT / p).is_file() for p in task["existing_code_targets"]))
        evidence = json.loads((ROOT / task["original_evidence"]["file"]).read_text())
        require(task["id"] + "_evidence_keys_exist", all(k in evidence for k in task["original_evidence"]["keys"]))
        keys.extend(task["original_evidence"]["keys"])
    require("20_counterexamples_without_omission_or_duplicates", len(keys) == len(set(keys)) == 20 and set(keys) ==
            set(json.loads((audit_dir / "probe-results.json").read_text())) |
            set(json.loads((audit_dir / "aggregation-probes.json").read_text())))
    packages = {p["id"]: p for p in plan["work_packages"]}
    order = {p["id"]: i for i, p in enumerate(plan["work_packages"])}
    require("eight_packages_dependency_order_acyclic", set(packages) == {f"W{i}" for i in range(8)} and
            all(d in packages and order[d] < order[p["id"]] for p in packages.values() for d in p["dependencies"]))
    require("no_issue_closed_before_last_integration_package", all(x["close_after"] == x["work_packages"][-1]
            and all(p in packages for p in x["work_packages"]) for x in plan["findings"]))
    require("hours_arithmetic", plan["total_hours"] == [sum(p["hours"][i] for p in packages.values()) for i in (0,1)] == [98,152])
    criteria = {r["id"] for r in csv.DictReader((ROOT / "docs/plans/20261028_execution/acceptance-criteria.csv").open())}
    require("criterion_references_exist_without_rewriting_49", len(criteria) == 49 and
            all(set(x["criterion_trace"]) <= criteria for x in plan["findings"]))
    before = json.loads((HERE / "before/docs/plans/20261028_execution/acceptance-registry.json").read_text())
    now = json.loads((ROOT / "docs/plans/20261028_execution/acceptance-registry.json").read_text())
    require("stage_and_scientific_states_unchanged", before["stages"] == now["stages"] and
            before["scientific_claims"] == now["scientific_claims"])
    provenance = json.loads((HERE / "input-provenance.json").read_text())
    for p in ("AGENTS.md", "docs/plans/20261028_execution/acceptance-criteria.csv", "docs/plans/20261028_execution/protocol-freeze.json"):
        require(p + "_unchanged", sha(ROOT / p) == provenance["inputs"][p])
    snapshot = json.loads((ROOT / provenance["working_source_identity"]["path"]).read_text())
    require("all_186_business_source_test_script_files_unchanged", all(sha(ROOT / p) == h for p,h in snapshot.items()))
    manifest = json.loads((audit_dir / "manifest.json").read_text())
    require("sealed_audit_59_artifact_hashes_unchanged", len(manifest["files"]) == 59 and
            all(sha(audit_dir / p) == h for p,h in manifest["files"].items()))
    require("planned_commands_and_modules_not_claimed_implemented", plan["status"] == "PLANNED_NOT_IMPLEMENTED" and
            "**计划新增**" in report and "本轮未执行新增测试" in report)
    return {"result": "PLAN_STRUCTURALLY_COMPLETE" if all(c["passed"] for c in checks) else "PLAN_CHECK_FAILED",
            "checks": checks, "passed": sum(c["passed"] for c in checks), "total": len(checks),
            "findings": 17, "counterexamples": 20, "architecture_controls": 6,
            "implementation_status": "NOT_STARTED", "meaning": "Plan coverage and provenance only; no repair or stage acceptance"}

if __name__ == "__main__":
    result = inspect()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["result"] == "PLAN_STRUCTURALLY_COMPLETE" else 1)
