"""Capture the planning input identity; no business execution."""
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")

if (HERE / "input-provenance.json").exists():
    raise RuntimeError("Planning input already captured; use a new version")

controls = ["docs/plans/20261028_execution/README.md",
            "docs/plans/20261028_execution/acceptance-registry.json",
            "docs/plans/20261028_execution/execution-log.md",
            "docs/plans/20261028_execution/scope-alignment-review.md"]
for name in controls:
    dest = HERE / "before" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / name, dest)
inputs = [*controls, "AGENTS.md", "docs/plans/20261028_execution/acceptance-criteria.csv",
          "docs/plans/20261028_execution/protocol-freeze.json",
          "docs/plans/20261026_personalized_agent/OVERALL_CLOSED_LOOP_20261028.md",
          "docs/audits/20261107_independent_code_v1/manifest.json",
          "docs/audits/20261107_independent_code_v1/findings.json"]
source_snapshot = ROOT / "docs/audits/20261107_independent_code_v1/source-snapshot.json"
baseline = json.loads(source_snapshot.read_text())
changes = [p for p, h in baseline.items() if sha(ROOT / p) != h]
assert not changes, "Working business sources changed since audit; reassess affected findings"
save("input-provenance.json", {"captured_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
    "user_scope_change": "按照以上审核发现的问题，请帮我制定一个详细的修复计划，目标是所有发现的问题都必须修复完成。",
    "authorization_in_this_turn": "prepare and register a comprehensive repair plan; no business implementation or model experiments",
    "inputs": {p: sha(ROOT / p) for p in inputs},
    "working_source_identity": {"path": str(source_snapshot.relative_to(ROOT)), "sha256": sha(source_snapshot),
                                "all_186_audited_source_test_script_files_unchanged": True},
    "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()})
(HERE / "git-status-before.txt").write_text(subprocess.check_output(["git", "status", "--short"], cwd=ROOT, text=True))
results = []
for args, expected in [([], 0), (["--before", "G1"], 0), (["--before", "G2"], 2)]:
    cmd = ["python3", "scripts/check_route_acceptance.py", *args]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    results.append({"command": cmd, "exit_code": r.returncode, "expected": expected,
                    "stdout": r.stdout, "stderr": r.stderr})
    assert r.returncode == expected
save("gates-before.json", results)
print("Planning inputs captured; business identity unchanged; gates matched expectations")
