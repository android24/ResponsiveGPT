"""Seal the v5 verification without creating an execution authorization."""
import datetime
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.infrastructure.account_config import load_private_env
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
    return json.loads(p.read_text())

path = HERE/'manifest.json'
assert not path.exists()
p = ROOT/'docs/plans/20261111_g6_cloud_development_v5'
plan = read(p/'development-plan.json')
assert not any((p/n).exists() for n in ('authorization.json','runs','batch-started.json'))
prep = read(p/'preparation-manifest.json')
for name,digest in prep['files'].items():
    assert sha(p/name) == sha(HERE/'prepared-inputs'/name) == digest
actual=read(HERE/'offline-final-v5/result.json')['source_sha256']
old=read(ROOT/'docs/verification/20261110_g6_cloud_continuation_v4/offline-final/result.json')['source_sha256']
changed=[name for name in actual if old.get(name)!=actual[name]]
assert len(actual)==len(old)==286 and len(changed)==3
for name,digest in actual.items():
    assert sha(ROOT/name)==sha(HERE/'source-snapshot'/name)==digest
assert all(sha(ROOT/n)==v for n,v in plan['source_sha256'].items())
assert sha(ROOT/'docs/verification/20261109_g6_cloud_live_v2/manifest.json')=='50d17f306d4f9ecf51f30f6111f49b54c2b81635e2093d8a1623c6526cf9b8ae'
env=load_private_env()
secrets=[v.encode() for k,v in env.items() if isinstance(v,str) and len(v)>=12
         and any(s in k.upper() for s in ('API_KEY','PASSWORD','SECRET','ACCESS_TOKEN'))]
files={}
for q in sorted(HERE.rglob('*')):
    assert not q.is_symlink()
    if q.is_file():
        assert q.name not in ('.env','accounts.local.json')
        data=q.read_bytes()
        assert not any(v in data for v in secrets),'Credential scan failed'
        files[str(q.relative_to(HERE))]=hashlib.sha256(data).hexdigest()
manifest=dict(schema_version='g6_cloud_continuation_v5_evidence_manifest',status='SEALED',
    sealed_at=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
    files=files,file_count=len(files),changed_source_files=changed,
    pending_plan_sha256=sha(p/'development-plan.json'),model_calls=0)
path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
for name,digest in files.items():
    assert sha(HERE/name)==digest
for q in sorted(HERE.rglob('*'),key=lambda q:len(q.parts),reverse=True):
    q.chmod(q.stat().st_mode & 0o7555)
HERE.chmod(HERE.stat().st_mode & 0o7555)
print(json.dumps(dict(status='SEALED',sha256=sha(path),files=len(files),changed=changed)))
