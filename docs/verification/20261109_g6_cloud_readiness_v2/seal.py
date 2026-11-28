"""Verify and seal the v2 preparation evidence without authorizing execution."""
import datetime
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/'src'))
from responsivegpt.infrastructure.account_config import load_private_env

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

path = HERE/'manifest.json'
assert not path.exists()
old = ROOT/'docs/verification/20261109_g6_cloud_entry_v1'
assert sha(old/'manifest.json') == '78269b8861974ce5384389599f59442c6403e563f8aca3b8a8cc7e7f4d035797'
draft = ROOT/'docs/plans/20261109_g6_cloud_development_v2'
prep = json.loads((draft/'preparation-manifest.json').read_text())
for name, digest in prep['files'].items():
    assert sha(draft/name) == sha(HERE/'prepared-inputs'/name) == digest
assert all(not (draft/name).exists() for name in ('authorization.json','runs','batch-started.json'))
tests = json.loads((HERE/'offline-final/result.json').read_text())
assert tests['success'] and tests['run'] == 602 and tests['blocked_socket_attempts'] == 0
previous = json.loads((old/'offline-final/result.json').read_text())['source_sha256']
actual = tests['source_sha256']
changed = [name for name in actual if previous.get(name) != actual[name]]
assert len(actual) == len(previous) == 285 and len(changed) == 4
for name,digest in actual.items():
    assert sha(ROOT/name) == sha(HERE/'source-snapshot'/name) == digest
env = load_private_env()
secrets = [v.encode() for k,v in env.items() if isinstance(v,str) and len(v)>=12
           and any(s in k.upper() for s in ('API_KEY','PASSWORD','SECRET','ACCESS_TOKEN'))]
files = {}
for p in sorted(HERE.rglob('*')):
    assert not p.is_symlink()
    if p.is_file():
        assert p.name not in ('.env','accounts.local.json')
        data = p.read_bytes()
        assert not any(s in data for s in secrets), 'Private credential scan failed'
        files[str(p.relative_to(HERE))] = hashlib.sha256(data).hexdigest()
manifest = dict(schema_version='g6_cloud_readiness_v2_evidence_manifest',status='SEALED',
    sealed_at=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
    files=files, file_count=len(files), changed_source_files=changed,
    pending_plan_sha256=prep['plan_sha256'], real_model_calls=0,
    scope='Verified v2 engineering readiness and local metadata. Pending exact-batch approval. G6 IN_PROGRESS.')
path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
for name,digest in files.items():
    assert sha(HERE/name) == digest
for p in sorted(HERE.rglob('*'),key=lambda p:len(p.parts),reverse=True):
    p.chmod(0o444 if p.is_file() else 0o555)
HERE.chmod(0o555)
print(json.dumps(dict(status='SEALED',sha256=sha(path),files=len(files),changed=changed)))
