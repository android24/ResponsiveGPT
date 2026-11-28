"""Prepare a new transport-bound draft from the retained developer inputs."""
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT/'src'), str(ROOT)]
from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.interface import g6_cloud_development as cli
from responsivegpt.infrastructure.atomic_io import atomic_json

OLD = ROOT/'docs/plans/20261109_g6_cloud_development_v2'
NEW = ROOT/'docs/plans/20261110_g6_cloud_development_v3'
LIVE = ROOT/'docs/verification/20261109_g6_cloud_live_v2'
assert contract.sha(LIVE/'manifest.json') == '50d17f306d4f9ecf51f30f6111f49b54c2b81635e2093d8a1623c6526cf9b8ae'
assert contract.sha(OLD/'preparation-manifest.json') == '640d388281d69b2f3cd928e4c65374f0c70cd0ddde5aa907e21d21844b3af8b4'
old_manifest = json.loads((OLD/'preparation-manifest.json').read_text())
for name, digest in old_manifest['files'].items():
    assert contract.sha(OLD/name) == digest
old_path = OLD/'development-plan.json'
assert contract.sha(old_path) == '58428fe114d9c20f35b5f0422dab3070a170cc9b8420cf8567a14016c251b81c'
old = json.loads(old_path.read_text())
history = json.loads((LIVE/'live-content-review.json').read_text())
assert history['plan_sha256'] == contract.sha(old_path)
assert history['statuses'] == {'FAILED': 1, 'NOT_STARTED_BATCH_STOP': 9}
assert history['totals']['executed_frames'] == 0 and history['totals']['unresolved_requests'] == 1
gate = cli.gate()
binding = contract.public_settings()
for key,value in old['binding'].items():
    if key != 'chat_endpoint':
        assert binding[key] == value

NEW.mkdir(exist_ok=False)
for name in (old['split'],old['targets'],old['exposure_index'],'run-manifest.csv'):
    shutil.copy2(OLD/name, NEW/name)
path = NEW/'development-plan.json'
new = dict(old,schema_version=contract.VERSION,execution_path=str(path),
           binding=binding,source_sha256=contract.source_hashes())
atomic_json(path,new)
contract.validate_plan(path)
digest = contract.sha(path)
atomic_json(NEW/'prepare-gate.json',gate)
atomic_json(NEW/'authorization-request.json',dict(
    schema_version=contract.VERSION+':authorization_request',status='PENDING_USER_APPROVAL',
    plan_sha256=digest,model=binding['chat_model'],slots=len(new['slots']),
    independent_development_units=2,budgets=new['budgets']))
atomic_json(NEW/'revision.json',dict(
    previous_plan=str(old_path.relative_to(ROOT)),previous_plan_sha256=contract.sha(old_path),
    previous_execution=str((LIVE/'manifest.json').relative_to(ROOT)),
    previous_execution_status='EXECUTED_STOPPED_UNRESOLVED',
    reused_development_inputs=True, same_fixed_units_and_slots=True,
    formal_N=None, scope='New direct gateway and preflight; no authorization or request carried forward.'))
files = {p.name:contract.sha(p) for p in sorted(NEW.iterdir())}
atomic_json(NEW/'preparation-manifest.json',dict(
    status='SEALED_PREPARATION_ONLY', plan_sha256=digest, execution_authorized=False,
    real_model_calls=0, file_count=len(files),files=files))
for p in NEW.iterdir():p.chmod(0o444)
result = dict(plan_path=str(path.relative_to(ROOT)),plan_sha256=digest,
              preparation_manifest_sha256=contract.sha(NEW/'preparation-manifest.json'),
              binding=binding,slots=len(new['slots']),budgets=new['budgets'],model_calls=0)
atomic_json(HERE/'preparation-result.json',result)
print(json.dumps(result))
