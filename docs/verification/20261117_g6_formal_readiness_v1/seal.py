"""Seal the read-only formal readiness assessment."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def read(path):
    return json.loads(path.read_text())

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

manifest = HERE/'manifest.json'
assert not manifest.exists()
draft = read(HERE/'protocol-draft.json')
assert not draft['executable']
for name,digest in draft['fields']['source_data_kb_metric_hashes']['value']['application'].items():
    assert sha(ROOT/name)==digest
for evidence in read(HERE/'design-assessment.json')['evidence']:
    assert sha(ROOT/evidence['path'])==evidence['sha256']
assert sha(ROOT/draft['active_freeze']['path'])==draft['active_freeze']['sha256']
members = {}
for path in sorted(HERE.rglob('*')):
    assert not path.is_symlink()
    if path.is_file():
        members[str(path.relative_to(HERE))]=sha(path)
sealed = dict(schema_version='g6_formal_readiness_evidence_v1',status='SEALED',
    sealed_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
    file_count=len(members),files=members,formal_n=None,model_calls=0)
manifest.write_text(json.dumps(sealed,ensure_ascii=False,indent=2)+'\n')
for name,digest in members.items():
    assert sha(HERE/name)==digest
for path in sorted(HERE.rglob('*'),key=lambda p:len(p.parts),reverse=True):
    path.chmod(path.stat().st_mode & 0o7555)
HERE.chmod(HERE.stat().st_mode & 0o7555)
print(json.dumps(dict(status='SEALED',files=len(members),sha256=sha(manifest))))
