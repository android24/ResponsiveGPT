"""Seal the stopped run and verify the audit copy is byte-for-byte exact."""
import datetime
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.infrastructure.account_config import load_private_env

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

manifest_path = HERE/'manifest.json'
assert not manifest_path.exists()
source = json.loads((HERE/'raw-source-sha256.json').read_text())
original = ROOT/source['source_path']
assert set(source['files']) == {str(p.relative_to(original)) for p in original.rglob('*') if p.is_file()}
for name,digest in source['files'].items():
    assert sha(original/name) == sha(HERE/'raw'/name) == digest
plan = json.loads((HERE/'raw/development-plan.json').read_text())
assert sha(HERE/'raw/development-plan.json') == '58428fe114d9c20f35b5f0422dab3070a170cc9b8420cf8567a14016c251b81c'
assert all(sha(ROOT/name) == digest for name,digest in plan['source_sha256'].items())
assert sha(ROOT/'docs/verification/20261109_g6_cloud_readiness_v2/manifest.json') == '1cab5d5593415a05bb0a7b8c0eb7c3e00b7d990a2ae89769ccc36da5c6d98dc0'
result = json.loads((HERE/'live-content-review.json').read_text())
assert result['statuses'] == {'FAILED':1,'NOT_STARTED_BATCH_STOP':9}
assert result['totals']['executed_frames'] == 0 and result['totals']['chat_attempts'] == 1
assert result['totals']['responses_verified'] == 7 and result['totals']['unresolved_requests'] == 1
env = load_private_env()
private = [v.encode() for k,v in env.items() if isinstance(v,str) and len(v)>=12
           and any(s in k.upper() for s in ('API_KEY','PASSWORD','SECRET','ACCESS_TOKEN'))]
files = {}
for p in sorted(HERE.rglob('*')):
    assert not p.is_symlink()
    if p.is_file():
        assert p.name not in ('.env','accounts.local.json')
        data = p.read_bytes()
        assert not any(secret in data for secret in private), 'Credential scan failed'
        files[str(p.relative_to(HERE))] = hashlib.sha256(data).hexdigest()
manifest = dict(schema_version='g6_cloud_live_v2_stopped_evidence_manifest',status='SEALED',
    sealed_at=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
    files=files,file_count=len(files),plan_sha256=result['plan_sha256'],
    authorization_sha256=result['authorization_sha256'],scope='One approved live batch stopped on first connection timeout. Unknown accounting preserved.')
manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
for name,digest in files.items():
    assert sha(HERE/name) == digest
for directory in (original,HERE):
    for p in sorted(directory.rglob('*'),key=lambda p:len(p.parts),reverse=True):
        p.chmod(p.stat().st_mode & 0o7555)
    directory.chmod(directory.stat().st_mode & 0o7555)
print(json.dumps(dict(status='SEALED',sha256=sha(manifest_path),files=len(files),original_read_only=True)))
