"""Seal actual v3 artifacts after execution and source reconciliation."""
import datetime
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.infrastructure.account_config import load_private_env

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
    return json.loads(p.read_text())

path=HERE/'manifest.json'
assert not path.exists()
raw=read(HERE/'raw-source-sha256.json')
original=ROOT/raw['source_path']
assert set(raw['files'])=={str(p.relative_to(original)) for p in original.rglob('*') if p.is_file()}
for name,digest in raw['files'].items():
    assert sha(original/name)==sha(HERE/'raw'/name)==digest
plan=read(HERE/'raw/development-plan.json')
assert all(sha(ROOT/n)==d for n,d in plan['source_sha256'].items())
assert sha(ROOT/'docs/verification/20261110_g6_cloud_direct_v3/manifest.json')=='e9630e0a858c0709a9e4826764a5dc5e30c3c8a0831f606861b9fb4a6db63efb'
r=read(HERE/'live-content-review.json')
assert r['statuses']=={'COMPLETED':1,'FAILED':1,'NOT_STARTED_BATCH_STOP':8}
assert r['totals']['executed_frames']==1165 and r['totals']['unresolved_requests']==1
assert r['plan_sha256']==sha(HERE/'raw/development-plan.json')
assert r['authorization_sha256']==sha(HERE/'raw/authorization.json')
env=load_private_env()
secrets=[v.encode() for k,v in env.items() if isinstance(v,str) and len(v)>=12
         and any(s in k.upper() for s in ('API_KEY','PASSWORD','SECRET','ACCESS_TOKEN'))]
files={}
for p in sorted(HERE.rglob('*')):
    assert not p.is_symlink()
    if p.is_file():
        assert p.name not in ('.env','accounts.local.json')
        data=p.read_bytes()
        assert not any(secret in data for secret in secrets),'Credential scan failed'
        files[str(p.relative_to(HERE))]=hashlib.sha256(data).hexdigest()
manifest=dict(schema_version='g6_cloud_live_v3_evidence_manifest',status='SEALED',
    sealed_at=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
    file_count=len(files),files=files,plan_sha256=r['plan_sha256'],authorization_sha256=r['authorization_sha256'],
    scope='Approved one-time v3, one complete and one partial slot, unresolved timeout and eight unstarted slots preserved')
path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
for n,d in files.items():assert sha(HERE/n)==d
for root in (original,HERE):
    for p in sorted(root.rglob('*'),key=lambda p:len(p.parts),reverse=True):
        p.chmod(p.stat().st_mode & 0o7555)
    root.chmod(root.stat().st_mode & 0o7555)
print(json.dumps(dict(status='SEALED',sha256=sha(path),files=len(files))))
