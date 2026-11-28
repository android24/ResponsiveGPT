"""Seal reviewed, inference-free continuation preparation and its failed test attempt."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/'src'))
from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.infrastructure.account_config import load_private_env

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    return json.loads(path.read_text())

manifest_path = HERE/'manifest.json'
assert not manifest_path.exists()
draft = ROOT/'docs/plans/20261124_g6_continuation_v11'
plan = contract.validate_plan(draft/'development-plan.json')
preparation = read(draft/'preparation-manifest.json')
assert all(sha(draft/name) == digest for name,digest in preparation['files'].items())
assert not any((draft/name).exists() for name in ('authorization.json', 'batch-started.json', 'runs'))
assert sha(draft/'development-plan.json') == read(HERE/'plan-review.json')['plan_sha256']
test = read(HERE/'offline-final/result.json')
assert test['success'] and test['run'] == 633
assert all(sha(ROOT/name) == digest for name,digest in test['source_sha256'].items())
assert sha(ROOT/'docs/verification/20261123_g6_cloud_live_v10/manifest.json') == plan['continuation']['source_evidence_sha256']
env = load_private_env()
secrets = [value.encode() for name,value in env.items() if isinstance(value,str) and len(value)>=12
           and any(key in name.upper() for key in ('API_KEY', 'PASSWORD', 'SECRET', 'ACCESS_TOKEN'))]
files = {}
for path in sorted(HERE.rglob('*')):
    assert not path.is_symlink()
    if path.is_file():
        assert path.name not in ('.env', 'accounts.local.json')
        data = path.read_bytes()
        assert not any(secret in data for secret in secrets), 'Credential scan failed'
        files[str(path.relative_to(HERE))] = hashlib.sha256(data).hexdigest()
manifest = dict(schema_version='g6_v11_continuation_preparation_manifest', status='SEALED',
    sealed_at=datetime.now(timezone(timedelta(hours=8))).isoformat(), file_count=len(files), files=files,
    plan_sha256=sha(draft/'development-plan.json'), real_model_calls=0)
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n')
for name,digest in files.items():
    assert sha(HERE/name) == digest
for path in sorted(HERE.rglob('*'), key=lambda path: len(path.parts), reverse=True):
    path.chmod(path.stat().st_mode & 0o7555)
HERE.chmod(HERE.stat().st_mode & 0o7555)
print(json.dumps(dict(status='SEALED', sha256=sha(manifest_path), files=len(files))))
