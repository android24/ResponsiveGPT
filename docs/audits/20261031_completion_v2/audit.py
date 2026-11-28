"""Local completion audit. No inference, training, or historical writes.

Reuses reviewed offline probes and bounded manifest/summary inventory routines;
all outputs are redirected to this new directory. Never run an archived main().
"""
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo
import csv
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]
READS = {}
COMMANDS = []


def now():
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    path = Path(path)
    READS[str(path)] = digest(path)
    return json.loads(path.read_text())


def save(name, value):
    path = OUT / name
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def command(label, args, expected):
    started = now()
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, check=False)
    with (OUT / (label + ".log")).open("x") as stream:
        stream.write(result.stdout)
        stream.write(result.stderr)
    COMMANDS.append({"label": label, "argv": args, "started_at": started,
                     "finished_at": now(), "exit_code": result.returncode,
                     "expected_exit_code": expected, "as_expected": result.returncode == expected,
                     "output": str((OUT / (label + ".log")).relative_to(ROOT))})
    return result


def main():
    if any((OUT / name).exists() for name in ("audit-results.json", "source_snapshot.json", "commands.json")):
        raise FileExistsError("Audit snapshot already exists; use a new version/directory.")
    started = now()
    plan = ROOT / "docs/plans/20261028_execution"
    registry = read(plan / "acceptance-registry.json")
    freeze = read(plan / "protocol-freeze.json")
    criteria_path = plan / "acceptance-criteria.csv"
    READS[str(criteria_path)] = digest(criteria_path)
    criteria = list(csv.DictReader(criteria_path.open()))
    for name, args, expected in (
        ("gate-integrity", [], 0), ("before-G1", ["--before", "G1"], 0),
        ("require-G1", ["--require", "G1"], 2), ("before-G2", ["--before", "G2"], 2),
        ("before-G7", ["--before", "G7"], 2),
    ):
        command(name, [sys.executable, "scripts/check_route_acceptance.py", *args], expected)
    head = command("git-head", ["git", "rev-parse", "HEAD"], 0).stdout.strip()
    command("git-status-before", ["git", "status", "--short"], 0)
    archive = ROOT / "docs/audits/20261028_route_gap"
    prior_sources = read(archive / "source_snapshot.json")
    prior_tests = read(archive / "test-source-hashes.json")
    prior_inventory = read(archive / "run_inventory.json")
    g0_hashes = {}
    for stage in registry["stages"]:
        for record in stage["evidence_records"]:
            for artifact in record.get("artifacts", []):
                path = ROOT / artifact["path"]
                actual = digest(path)
                READS[str(path)] = actual
                g0_hashes[artifact["path"]] = {
                    "expected": artifact["sha256"], "actual": actual,
                    "matches": actual == artifact["sha256"],
                }
    legacy_path = archive / "audit.py"
    READS[str(legacy_path)] = digest(legacy_path)
    spec = importlib.util.spec_from_file_location("completion_legacy_audit", legacy_path)
    legacy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(legacy)
    legacy.OUT = OUT
    blocked = []

    def no_network(*args, **kwargs):
        blocked.append({"at": now()})
        raise RuntimeError("Network/model connections disabled for completion audit")

    with patch.object(socket.socket, "connect", no_network), \
            patch.object(socket.socket, "connect_ex", no_network), \
            patch.object(socket, "create_connection", no_network):
        print("Run reviewed offline tests and synthetic diagnostic probes", flush=True)
        tests = legacy.code_and_tests()
        print("Read current matrix manifests/status/summary files; no runs launched", flush=True)
        inventory = legacy.inventory()
    READS.update(legacy.SOURCES)
    current_sources = read(OUT / "source_snapshot.json")["modules"]
    old_sources = prior_sources["modules"]
    current_tests = {str(p.relative_to(ROOT)): digest(p) for p in sorted((ROOT / "tests").rglob("*.py"))}
    save("test-source-hashes.json", current_tests)
    current_inventory = read(OUT / "run_inventory.json")
    old_jobs = {(m["path"], j["job_id"]): j for m in prior_inventory for j in m["jobs"]}
    new_jobs = {(m["path"], j["job_id"]): j for m in current_inventory for j in m["jobs"]}
    changes = []
    for key in sorted(set(old_jobs) | set(new_jobs)):
        a, b = old_jobs.get(key), new_jobs.get(key)
        if a is None or b is None or any(a.get(k) != b.get(k) for k in ("status", "summary_sha256")):
            changes.append({"matrix": key[0], "job_id": key[1],
                            "before": {k: a.get(k) for k in ("status", "summary_sha256")} if a else None,
                            "after": {k: b.get(k) for k in ("status", "summary_sha256")} if b else None})
    comparison = {
        "baseline": str(archive.relative_to(ROOT)),
        "source_count": len(current_sources),
        "changed_sources": [p for p in current_sources if p in old_sources and current_sources[p]["sha256"] != old_sources[p]["sha256"]],
        "added_sources": sorted(set(current_sources) - set(old_sources)),
        "deleted_sources": sorted(set(old_sources) - set(current_sources)),
        "test_file_count": len(current_tests),
        "test_hashes_identical": current_tests == prior_tests,
        "matrix_job_or_summary_changes": changes,
        "g0_artifact_integrity": g0_hashes,
    }
    save("baseline-comparison.json", comparison)
    packages = {}
    for name in ("numpy", "pandas", "scipy", "matplotlib", "openai", "gymnasium", "highway-env", "tiktoken"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    save("environment.json", {"at": now(), "python": sys.version, "executable": sys.executable,
                              "platform": platform.platform(), "git_head": head, "packages": packages,
                              "MPLCONFIGDIR": os.environ.get("MPLCONFIGDIR"),
                              "network_policy": "Python socket connect/connect_ex/create_connection blocked during tests/probes/inventory",
                              "blocked_connection_attempts": len(blocked)})
    save("commands.json", {"audit_command": "MPLCONFIGDIR=/private/tmp/responsivegpt-completion-20261031 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python -u docs/audits/20261031_completion_v2/audit.py",
                           "commands": COMMANDS, "offline_entrypoints": ["legacy.code_and_tests()", "legacy.inventory()"],
                           "legacy_script_sha256": digest(legacy_path)})
    result = {
        "started_at": started, "finished_at": now(), "plan_id": registry["plan_id"],
        "scope_revision": registry["scope_revision"], "criteria_count": len(criteria),
        "criterion_counts_by_stage": dict(Counter(c["stage"] for c in criteria)),
        "stage_status": {s["id"]: s["status"] for s in registry["stages"]},
        "passed_criteria": [r["criterion_id"] for s in registry["stages"] for r in s["evidence_records"] if r["result"] == "PASS"],
        "scientific_claims": registry["scientific_claims"],
        "protocol_status": freeze["status"],
        "unset_protocol_fields": [k for k, v in freeze["fields"].items() if v is None],
        "offline_tests": tests, "inventory": inventory,
        "source_and_test_comparison": comparison,
        "gates_behaved_as_expected": all(c["as_expected"] for c in COMMANDS),
        "business_code_modified": False, "paid_or_formal_experiments_started": False,
        "not_performed": ["Exhaustive semantic review of raw frame logs", "Model/API calls", "Training", "Formal experiments", "Manuscript body review", "Historical statistics recomputation"],
    }
    save("audit-results.json", result)
    save("input-provenance.json", {"recorded_at": now(), "source_sha256": READS,
                                   "current_test_sha256": current_tests})
    print(json.dumps({"offline_tests": tests, "inventory": inventory,
                      "source_count": len(current_sources), "changed_since_20261028": len(comparison["changed_sources"]),
                      "tests_unchanged": comparison["test_hashes_identical"],
                      "matrix_changes": len(changes), "gates_as_expected": result["gates_behaved_as_expected"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
