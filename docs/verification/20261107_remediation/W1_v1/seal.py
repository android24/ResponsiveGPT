"""Seal W1 once; subsequent work must use a new version/directory."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
if (HERE / "manifest.json").exists():
    raise RuntimeError("Already sealed")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


review = json.loads((HERE / "registration-verification.json").read_text())
for name, want in review["registration_hashes"].items():
    assert sha(ROOT / name) == want, name
final = json.loads((HERE / "final/result.json").read_text())
assert final["success"] and final["run"] == 353
for name, want in final["source_sha256"].items():
    assert sha(ROOT / name) == want, name
for name, saved in review["immutable_inputs"].items():
    p = ROOT / name
    assert sha(p) == saved["sha256"]
    for rel, want in json.loads(p.read_text())["files"].items():
        assert sha(p.parent / rel) == want, (name, rel)
for record in json.loads((HERE / "gates-after.json").read_text()):
    assert record["exit_code"] == record["expected_exit_code"]
    assert not json.loads(record["stdout"])["errors"]
control_commands = {
    "cwd": str(ROOT), "environment": {"PYTHONDONTWRITEBYTECODE": "1"},
    "commands": [
        {"command": ["/opt/anaconda3/bin/python", str(HERE / "prepare.py")], "exit_code": 0,
         "evidence": "before.json and gates-before.json", "scope": "baseline capture and prerequisite check"},
        {"command": ["/opt/anaconda3/bin/python", str(HERE / "review_and_register.py")], "exit_code": 0,
         "evidence": "content-review.json, registration-verification.json, gates-after.json",
         "stdout": "W1 reviewed and registered; 353 offline tests; F01 verified; F08/F15 partial; G2 in progress"},
        {"command": ["/opt/anaconda3/bin/python", str(HERE / "seal.py")], "exit_code": 0,
         "evidence": "manifest.json", "scope": "verified hash sealing and read-only permissions"},
    ],
    "note": "Regression command prefixes/arguments/exit codes are in commands.json; individual gate commands/raw stdout are in gates-before/after.json.",
}
(HERE / "control-commands.json").write_text(json.dumps(control_commands, ensure_ascii=False, indent=2) + "\n")
files = {str(p.relative_to(HERE)): sha(p) for p in sorted(HERE.rglob("*")) if p.is_file() and p.name != "manifest.json"}
manifest = {"schema_version": 1, "evidence_id": "20261107_remediation_W1_v1",
            "sealed_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(), "hash_algorithm": "SHA-256",
            "scope": "All W1 evidence except manifest itself; immutable. Active source changes require issue invalidation and new verification evidence.",
            "files": files}
(HERE / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
for p in HERE.rglob("*"):
    if p.is_file():
        p.chmod(0o444)
for p in sorted((p for p in HERE.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
    p.chmod(0o555)
HERE.chmod(0o555)
for name, want in files.items():
    assert sha(HERE / name) == want, name
print(json.dumps({"result": "SEALED", "files": len(files), "manifest_sha256": sha(HERE / "manifest.json"),
                  "tests": 353, "F_verified": 1, "A_verified": 0, "G2": "IN_PROGRESS"}))
