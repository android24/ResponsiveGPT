"""Bounded local contribution review; no model, data, or NAS operations."""

import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
from types import SimpleNamespace
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
BASE = ROOT / "docs/audits/20261031_completion_v2"
PLAN = ROOT / "docs/plans/20261028_execution"
sys.path.insert(0, str(ROOT / "src"))
sys.dont_write_bytecode = True


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(name, value):
    with (OUT / name).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def reject_network(*args, **kwargs):
    raise RuntimeError("Network disabled for contribution review")


def main():
    if (OUT / "audit-results.json").exists() or (OUT / "commands.json").exists():
        raise SystemExit("Evidence exists; use a new review directory")
    commands = [{"argv": [sys.executable, *sys.argv], "cwd": str(ROOT),
                 "kind": "invocation; final outcome recorded in audit-results.json"}]
    gates = {}
    for args, expected in (([], 0), (["--before", "G1"], 0), (["--before", "G2"], 2)):
        argv = [sys.executable, "scripts/check_route_acceptance.py", *args]
        completed = subprocess.run(argv, cwd=ROOT, text=True, capture_output=True)
        commands.append({"argv": argv, "cwd": str(ROOT), "returncode": completed.returncode,
                         "expected_returncode": expected, "stdout": completed.stdout,
                         "stderr": completed.stderr})
        assert completed.returncode == expected, completed.stdout + completed.stderr
        gates[" ".join(args) or "default"] = json.loads(completed.stdout)

    original_sources = json.loads((BASE / "source_snapshot.json").read_text())["modules"]
    current_sources = {str(p.resolve()): digest(p)
                       for p in (ROOT / "src/responsivegpt").rglob("*.py")}
    changed = [p for p in original_sources
               if current_sources.get(p) != original_sources[p]["sha256"]]
    added = sorted(set(current_sources) - set(original_sources))
    original_tests = json.loads((BASE / "test-source-hashes.json").read_text())
    changed_tests = [p for p, h in original_tests.items() if digest(ROOT / p) != h]
    protected = json.loads((OUT / "protected-before.json").read_text())
    changed_protected = [p for p, h in protected.items() if digest(ROOT / p) != h]
    assert not changed and not added and not changed_tests and not changed_protected
    save("source-identity.json", {
        "source_sha256": current_sources, "test_sha256": original_tests,
        "changed_sources": changed, "added_sources": added,
        "changed_tests": changed_tests, "changed_protected_files": changed_protected,
    })

    socket.create_connection = reject_network
    socket.socket.connect = reject_network
    from responsivegpt.application.layered_profile_learner import LayeredProfileLearner
    from responsivegpt.domain.triggers import TriggerEvent
    from responsivegpt.infrastructure.profile_loader import materialize_profile_for_scene

    template = ROOT / "src/responsivegpt/data/profiles/aggressive.json"
    initial = json.loads(template.read_text())
    profile = deepcopy(initial)
    learner = LayeredProfileLearner()
    for index in range(20):
        triggers = [TriggerEvent(
            trigger_id=f"risk-only-{index}-{layer}", trigger_type="risk_threshold",
            level="frame", source="synthetic_risk", activated=True, score=1.0,
            reason="No preference feedback supplied", action="apply_guardrail",
            action_value=1.0, target_layer=layer,
        ) for layer in ("global", "longitudinal")]
        profile = learner.apply(profile, triggers, {}, {})
    effective = materialize_profile_for_scene(profile, SimpleNamespace(scene_type="highD"))
    probes = {
        "scope": "Local learner/composition diagnostics; not full-service or driving evidence",
        "user_preference_feedback_count": 0, "calls": 20,
        "unique_synthetic_trigger_ids": True,
        "before": {"risk_sensitivity": initial["global"]["risk_sensitivity"],
                   "preferred_time_headway": initial["longitudinal"]["preferred_time_headway"]},
        "after": {"risk_sensitivity": profile["global"]["risk_sensitivity"],
                  "preferred_time_headway": profile["longitudinal"]["preferred_time_headway"]},
        "effective_highD_risk_sensitivity": effective["global"]["risk_sensitivity"],
        "persistent_profile_changed_without_preference_feedback": profile != initial,
        "qualifier": "Synthetic TriggerEvents exercise learner paths, not trigger-detector frequency",
    }
    assert probes["persistent_profile_changed_without_preference_feedback"]
    assert effective["global"]["risk_sensitivity"] == initial["global"]["risk_sensitivity"]
    save("mechanism-probes.json", probes)

    references = ROOT / "docs/reference/20261102_legacy_workflows"
    snapshots = {}
    for source, name in (("README.md", "README.original.md"),
                         ("src/responsivegpt/experiments/README.md", "experiments.original.md")):
        argv = ["git", "show", "HEAD:" + source]
        completed = subprocess.run(argv, cwd=ROOT, capture_output=True, check=True)
        archived = references / name
        same = archived.read_bytes() == completed.stdout
        assert same, source
        snapshots[source] = {"snapshot": str(archived.relative_to(ROOT)),
                             "sha256": digest(archived), "matches_git_head": same,
                             "original_lines": len(completed.stdout.splitlines()),
                             "active_lines": len((ROOT / source).read_text().splitlines())}
        commands.append({"argv": argv, "cwd": str(ROOT), "returncode": 0,
                         "stdout_saved_as": str(archived.relative_to(ROOT)),
                         "stdout_sha256": digest(archived), "stderr": ""})
    missing_links = []
    for document in (ROOT / "README.md", ROOT / "src/responsivegpt/experiments/README.md",
                     references / "README.md", OUT / "README.md"):
        for target in re.findall(r"\]\(([^)]+)\)", document.read_text()):
            if target in {"audit-results.json", "source-identity.json", "commands.json", "manifest.json"}:
                continue
            if "://" not in target and not (document.parent / target.split("#")[0]).exists():
                missing_links.append({"file": str(document.relative_to(ROOT)), "target": target})
    assert not missing_links, missing_links
    signatures = {}
    for source, method in (("application/service.py", "step"),
                           ("application/planning_service.py", "plan")):
        path = ROOT / "src/responsivegpt" / source
        tree = ast.parse(path.read_text())
        signatures[source] = [{"method": n.name, "line": n.lineno,
                               "parameters": [a.arg for a in n.args.args + n.args.kwonlyargs]}
                              for n in ast.walk(tree)
                              if isinstance(n, ast.FunctionDef) and n.name == method]
    freeze = json.loads((PLAN / "protocol-freeze.json").read_text())
    registry = json.loads((PLAN / "acceptance-registry.json").read_text())
    save("input-provenance.json", {
        str(p.relative_to(ROOT)): digest(p) for p in [
            ROOT / "AGENTS.md", PLAN / "README.md", PLAN / "acceptance-criteria.csv",
            PLAN / "acceptance-registry.json", PLAN / "protocol-freeze.json",
            PLAN / "scope-alignment-review.md", PLAN / "claim-evidence-plan.md",
            PLAN / "execution-log.md", PLAN / "legacy-results-disposition.csv",
            ROOT / "docs/plans/20261026_personalized_agent/OVERALL_CLOSED_LOOP_20261028.md",
            ROOT / "scripts/check_route_acceptance.py", BASE / "README.md",
            BASE / "audit-results.json", template,
        ]
    })
    save("commands.json", commands)
    result = {
        "audit_id": OUT.name, "reference_date": "2026-11-02",
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "review_result": "NO_STAGE_PROMOTION", "reviewer": "Codex / single-agent review",
        "stage_status": gates["default"]["stage_status"],
        "scientific_claims": registry["scientific_claims"],
        "passed_criteria": sum(r["result"] == "PASS" for s in registry["stages"]
                               for r in s.get("evidence_records", [])),
        "source_modules_unchanged": len(current_sources),
        "baseline_test_files_unchanged": len(original_tests),
        "tests_rerun": False, "sealed_files_unchanged": len(protected),
        "unset_method_fields": [k for k in freeze["required_before_G1_pass"]
                                if freeze["fields"][k] is None],
        "unset_formal_fields": [k for k in freeze["required_before_G6_pass"]
                                if freeze["fields"][k] is None],
        "snapshots": snapshots, "missing_local_links": missing_links,
        "reviewed_signatures": signatures, "model_calls": 0,
        "nas_access": False, "business_source_modified": False,
    }
    save("audit-results.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
