"""Rebind the unused, exact v1 inputs to the reviewed v2 launcher."""
import csv
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]
from responsivegpt.interface import g6_cloud_development as cli
from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.infrastructure.atomic_io import atomic_json

OLD = ROOT / 'docs/plans/20261109_g6_cloud_development_v1'
NEW = ROOT / 'docs/plans/20261109_g6_cloud_development_v2'
old_manifest = OLD / 'preparation-manifest.json'
assert contract.sha(old_manifest) == 'a888c1bf5269c4fb199531d06843652ea3aa98461692b23248a20b80fe617a04'
manifest = json.loads(old_manifest.read_text())
for name, digest in manifest['files'].items():
    assert contract.sha(OLD / name) == digest
for name in ('authorization.json', 'batch-started.json', 'batch-status.json', 'runs'):
    assert not (OLD / name).exists()
old_path = OLD / 'development-plan.json'
assert contract.sha(old_path) == '3d48cf59eab352c8de94ee8a18ba6c61b9a1157b184e54a4b228156bac27d962'
old = json.loads(old_path.read_text())
gate = cli.gate()
contract.bound_settings(old['binding'])

NEW.mkdir(exist_ok=False)
for name in (old['split'], old['targets'], old['exposure_index'], 'run-manifest.csv'):
    shutil.copy2(OLD / name, NEW / name)
path = NEW / 'development-plan.json'
new = dict(old, schema_version=contract.VERSION, execution_path=str(path),
           source_sha256=contract.source_hashes())
atomic_json(path, new)
contract.validate_plan(path)
digest = contract.sha(path)
atomic_json(NEW / 'prepare-gate.json', gate)
atomic_json(NEW / 'authorization-request.json', dict(
    schema_version=contract.VERSION + ':authorization_request', status='PENDING_USER_APPROVAL',
    plan_sha256=digest, model=new['binding']['chat_model'], slots=len(new['slots']),
    independent_development_units=2, budgets=new['budgets'],
))
atomic_json(NEW / 'revision.json', dict(
    superseded_plan=str(old_path.relative_to(ROOT)), superseded_plan_sha256=contract.sha(old_path),
    exact_input_and_budget_reuse=True, change='Readiness fixes only. Existing units and slot order are preserved.',
    prior_execution_markers_present=False, formal_N=None,
))
files = {p.name: contract.sha(p) for p in sorted(NEW.iterdir())}
atomic_json(NEW / 'preparation-manifest.json', dict(
    status='SEALED_PREPARATION_ONLY', plan_sha256=digest, execution_authorized=False,
    files=files, file_count=len(files), real_model_calls=0,
))
for p in NEW.iterdir():
    p.chmod(0o444)
result = dict(command=sys.argv, plan_path=str(path.relative_to(ROOT)), plan_sha256=digest,
              preparation_manifest_sha256=contract.sha(NEW / 'preparation-manifest.json'),
              slots=len(new['slots']), budgets=new['budgets'], model_calls=0)
atomic_json(HERE / 'preparation-result.json', result)
print(json.dumps(result))
