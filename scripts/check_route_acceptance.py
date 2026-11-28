"""Check route-plan dependencies and evidence integrity; never runs experiments.

Exit 0: registry integrity passes (and requested gate is satisfied, if any).
Exit 2: malformed/missing/tampered evidence or unsatisfied requested gate.
This does not independently judge test quality, scientific validity, or novelty.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "docs/plans/20261028_execution/acceptance-registry.json"
STATES = {"NOT_STARTED", "IN_PROGRESS", "PASS", "FAIL", "HOLD"}
RESULTS = {"PASS", "FAIL", "HOLD", "INCONCLUSIVE"}
CLAIMS = {"NOT_EVALUATED", "SUPPORTED", "NOT_SUPPORTED", "INCONCLUSIVE"}


def resolve(path):
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def nonempty(value):
    return value is not None and value != "" and value != [] and value != {}


def inspect(registry_path, require=None, before=None):
    errors = []
    gate_errors = []
    registry = json.loads(Path(registry_path).read_text())
    if registry.get("plan_id") != "responsivegpt_execution_20261028" or registry.get("schema_version") != 1:
        errors.append("Unknown plan_id/schema_version")
    criteria_path = resolve(registry["criteria_path"])
    if digest(criteria_path) != registry.get("criteria_sha256"):
        errors.append("Acceptance criteria SHA-256 changed without registry revision")
    criteria = list(csv.DictReader(criteria_path.open()))
    ids = [c["id"] for c in criteria]
    if len(ids) != len(set(ids)):
        errors.append("Duplicate criterion ID")
    stages = registry["stages"]
    stage_ids = [s["id"] for s in stages]
    if stage_ids != [f"G{i}" for i in range(9)]:
        errors.append("Expected ordered stages G0..G8")
    by_id = {s["id"]: s for s in stages}
    if len(by_id) != len(stages):
        errors.append("Duplicate stage ID")
    for c in criteria:
        if c["stage"] not in by_id:
            errors.append("Criterion assigned to unknown stage: " + c["id"])
    for index, stage in enumerate(stages):
        sid = stage["id"]
        if stage.get("status") not in STATES:
            errors.append(sid + ": invalid stage status")
        expected_deps = [] if index == 0 else [f"G{index - 1}"]
        if stage.get("depends_on") != expected_deps:
            errors.append(sid + ": dependency sequence changed")
        expected = {c["id"] for c in criteria if c["stage"] == sid}
        if set(stage.get("criteria", [])) != expected or len(stage.get("criteria", [])) != len(expected):
            errors.append(sid + ": incomplete/duplicate criteria coverage")
        records = stage.get("evidence_records", [])
        record_ids = [r.get("criterion_id") for r in records]
        if len(record_ids) != len(set(record_ids)):
            errors.append(sid + ": duplicate evidence record")
        if set(record_ids) - expected:
            errors.append(sid + ": evidence assigned to another/unknown criterion")
        for record in records:
            rid = record.get("criterion_id", "?")
            if record.get("result") not in RESULTS:
                errors.append(rid + ": invalid evidence result")
            if record.get("result") != "PASS":
                continue
            if not record.get("reviewed_by") or not record.get("assessed_at") or not record.get("notes"):
                errors.append(rid + ": missing assessment metadata")
            artifacts = record.get("artifacts", [])
            if not artifacts:
                errors.append(rid + ": PASS has no evidence artifact")
            for item in artifacts:
                path = resolve(item.get("path", ""))
                if not path.is_file():
                    errors.append(rid + ": missing artifact " + str(path))
                elif digest(path) != item.get("sha256"):
                    errors.append(rid + ": artifact hash mismatch " + str(path))
            if index >= 2:
                code = record.get("code_sha256", {})
                if not code:
                    errors.append(rid + ": implementation/analysis PASS lacks current code hashes")
                for path_text, expected_hash in code.items():
                    path = resolve(path_text)
                    if not path.is_file() or digest(path) != expected_hash:
                        errors.append(rid + ": code changed or missing " + path_text)
        if stage.get("status") == "PASS":
            passed = {r.get("criterion_id") for r in records if r.get("result") == "PASS"}
            if passed != expected:
                errors.append(sid + ": PASS without all criteria PASS")
            for dependency in stage.get("depends_on", []):
                if by_id.get(dependency, {}).get("status") != "PASS":
                    errors.append(sid + ": prerequisite not PASS: " + dependency)

    freeze_path = resolve("docs/plans/20261028_execution/protocol-freeze.json")
    freeze = json.loads(freeze_path.read_text())
    if freeze.get("plan_id") != registry.get("plan_id"):
        errors.append("Protocol belongs to another plan")
    for gate, marker, field_list in (("G1", "method_contract_frozen", "required_before_G1_pass"),
                                     ("G6", "formal_protocol_frozen", "required_before_G6_pass")):
        if by_id.get(gate, {}).get("status") == "PASS":
            if freeze.get(marker) is not True:
                errors.append(gate + ": required freeze flag is false")
            for key in freeze.get(field_list, []):
                if not nonempty(freeze.get("fields", {}).get(key)):
                    errors.append(gate + ": unset protocol field " + key)
            gate_records = by_id[gate].get("evidence_records", [])
            has_protocol = any(resolve(a.get("path", "")).resolve() == freeze_path.resolve()
                               for r in gate_records if r.get("result") == "PASS" for a in r.get("artifacts", []))
            if not has_protocol:
                errors.append(gate + ": frozen protocol file is not evidence-hashed")
    if by_id.get("G6", {}).get("status") == "PASS":
        for field in ("max_model_requests", "max_total_tokens", "max_wall_time_seconds"):
            value = freeze.get("fields", {}).get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                errors.append("G6: positive explicit budget required: " + field)
    for name, outcome in registry.get("scientific_claims", {}).items():
        if outcome not in CLAIMS:
            errors.append(name + ": invalid scientific outcome")
    if by_id.get("G8", {}).get("status") == "PASS" and any(
            v == "NOT_EVALUATED" for v in registry.get("scientific_claims", {}).values()):
        errors.append("G8: scientific outcomes still unassessed")
    if require:
        if require not in by_id or by_id[require].get("status") != "PASS":
            gate_errors.append("Requested gate is not PASS: " + require)
    if before:
        if before not in by_id:
            gate_errors.append("Unknown entry stage: " + before)
        else:
            for dependency in by_id[before].get("depends_on", []):
                if by_id[dependency].get("status") != "PASS":
                    gate_errors.append("Cannot enter " + before + ": prerequisite not PASS: " + dependency)
    next_stage = next((s["id"] for s in stages if s.get("status") != "PASS"), None)
    return {"validation_status": "PASS" if not errors and not gate_errors else "FAIL",
            "registry_integrity": "PASS" if not errors else "FAIL", "criteria_count": len(criteria),
            "stage_status": {s["id"]: s.get("status") for s in stages}, "next_stage": next_stage,
            "formal_protocol_frozen": freeze.get("formal_protocol_frozen"),
            "scientific_claims": registry.get("scientific_claims"), "errors": errors,
            "gate_errors": gate_errors,
            "scope": "Dependency and evidence integrity only; content requires substantive review"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT)
    parser.add_argument("--require", choices=[f"G{i}" for i in range(9)])
    parser.add_argument("--before", choices=[f"G{i}" for i in range(9)])
    args = parser.parse_args()
    try:
        result = inspect(args.registry, args.require, args.before)
    except Exception as exc:
        result = {"validation_status": "FAIL", "registry_integrity": "FAIL", "errors": [f"{type(exc).__name__}: {exc}"]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["validation_status"] == "PASS" else 2)


if __name__ == "__main__":
    main()
