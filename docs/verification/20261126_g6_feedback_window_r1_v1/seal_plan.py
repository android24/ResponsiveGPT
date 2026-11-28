import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PLAN = ROOT / "docs/plans/20261126_g6_feedback_window_r1_v1"
manifest_path = PLAN / "manifest.json"
assert not manifest_path.exists()
files = {}
for path in sorted(PLAN.rglob("*")):
    assert not path.is_symlink()
    if path.is_file():
        assert path != manifest_path
        files[path.relative_to(PLAN).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
manifest = {
    "schema_version": "g6_feedback_window_r1_plan_v1",
    "status": "SEALED",
    "sealed_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
    "files": files,
    "file_count": len(files),
    "production_source_changed": False,
    "new_model_calls": 0,
    "decision": "R1_COMPLETE_R2_DESIGN_REQUIRED",
}
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
for name, digest in files.items():
    assert hashlib.sha256((PLAN / name).read_bytes()).hexdigest() == digest
for path in sorted(PLAN.rglob("*"), key=lambda value: len(value.parts), reverse=True):
    path.chmod(path.stat().st_mode & 0o7555)
PLAN.chmod(PLAN.stat().st_mode & 0o7555)
print(json.dumps({
    "manifest": str(manifest_path.relative_to(ROOT)),
    "sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
    "file_count": len(files),
}, ensure_ascii=False))
