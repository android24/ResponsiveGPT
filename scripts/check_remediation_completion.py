"""Check recorded engineering closure; never promote route stages or science."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "docs/plans/20261028_execution/acceptance-registry.json"


def inspect(path, *, issues=None, require_all=False):
    program = json.loads(Path(path).read_text())["remediation_programs"][-1]
    statuses = {**program["finding_statuses"], **program["architecture_statuses"]}
    expected = {f"F{i:02d}" for i in range(1, 18)} | {f"A{i:02d}" for i in range(1, 7)}
    errors = []
    gate = []
    if set(statuses) != expected:
        errors.append("Incomplete or unexpected remediation coverage")
    if any(
        s not in {"OPEN", "IN_PROGRESS", "FIXED_PENDING_REVIEW", "VERIFIED", "BLOCKED"}
        for s in statuses.values()
    ):
        errors.append("Invalid issue state")
    records = {}
    for record in program.get("evidence_records", []):
        key = record.get("issue_id")
        if key in records:
            errors.append("Duplicate current evidence record: " + str(key))
        records[key] = record

    def verify_file(path_text, want):
        source = Path(path_text)
        source = source if source.is_absolute() else ROOT / source
        return (
            source.is_file() and hashlib.sha256(source.read_bytes()).hexdigest() == want
        )

    for key, state in statuses.items():
        if state != "VERIFIED":
            continue
        record = records.get(key, {})
        if (
            record.get("result") != "VERIFIED"
            or not record.get("reviewed_by")
            or not record.get("assessed_at")
            or not record.get("notes")
        ):
            errors.append(key + ": missing closure assessment")
        if (
            not record.get("artifacts")
            or not record.get("code_sha256")
            or not record.get("commands")
        ):
            errors.append(key + ": incomplete behavioral evidence/code/commands")
        for item in record.get("artifacts", []):
            if not verify_file(item.get("path", ""), item.get("sha256")):
                errors.append(key + ": artifact missing or changed")
        for filename, want in record.get("code_sha256", {}).items():
            if not verify_file(filename, want):
                errors.append(
                    key + ": code changed; invalidate and reverify: " + filename
                )
    requested = expected if require_all else set(issues or [])
    for key in sorted(requested):
        if statuses.get(key) != "VERIFIED":
            gate.append(key + ": not VERIFIED")
    return {
        "registry_integrity": "PASS" if not errors else "FAIL",
        "closure_status": (
            "COMPLETE"
            if all(statuses.get(k) == "VERIFIED" for k in expected) and not errors
            else "INCOMPLETE"
        ),
        "verified_findings": sum(
            statuses.get(f"F{i:02d}") == "VERIFIED" for i in range(1, 18)
        ),
        "verified_architecture_controls": sum(
            statuses.get(f"A{i:02d}") == "VERIFIED" for i in range(1, 7)
        ),
        "errors": errors,
        "gate_errors": gate,
        "scope": "Evidence integrity only; substantive behavior still requires review; no G-stage/scientific promotion",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", type=Path, default=DEFAULT)
    parser.add_argument("--issues", default="")
    parser.add_argument("--require-all", action="store_true")
    args = parser.parse_args()
    result = inspect(
        args.registry,
        issues=args.issues.split(",") if args.issues else [],
        require_all=args.require_all,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(2 if result["errors"] or result["gate_errors"] else 0)
