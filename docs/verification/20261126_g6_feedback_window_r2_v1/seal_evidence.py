import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
manifest_path = HERE / "manifest.json"
assert not manifest_path.exists()
assert json.loads((HERE / "verification.json").read_text())["status"] == "PASS_R2_CANDIDATE_SPEC_GUARDS"
files = {}
for path in sorted(HERE.rglob("*")):
    assert not path.is_symlink()
    if path.is_file():
        assert path != manifest_path
        assert path.name not in {".env", "accounts.local.json"}
        files[path.relative_to(HERE).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
manifest = {
    "schema_version": "g6_feedback_window_r2_candidate_evidence_v1",
    "status": "SEALED",
    "sealed_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
    "files": files,
    "file_count": len(files),
    "candidate_adopted": False,
    "production_source_changed": False,
    "simulations_or_tests_run": 0,
    "new_model_calls": 0,
}
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
for name, expected in files.items():
    assert hashlib.sha256((HERE / name).read_bytes()).hexdigest() == expected
for path in sorted(HERE.rglob("*"), key=lambda value: len(value.parts), reverse=True):
    path.chmod(path.stat().st_mode & 0o7555)
HERE.chmod(HERE.stat().st_mode & 0o7555)
print(json.dumps({
    "manifest": str(manifest_path),
    "sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
    "file_count": len(files),
}, ensure_ascii=False))
