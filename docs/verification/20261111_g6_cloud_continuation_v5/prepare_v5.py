"""Create the continuation solely from the sealed v4 unstarted scope."""
import csv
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

origin, source, slots = contract.v4_continuation()
raw = ROOT/'docs/verification/20261110_g6_cloud_live_v4/raw'
assert contract.sha(raw/'development-plan.json') == origin['source_plan_sha256']
gate = cli.gate()
contract.bound_settings(source['binding'])
draft = ROOT/'docs/plans/20261111_g6_cloud_development_v5'
draft.mkdir(exist_ok=False)
for field in ('split', 'targets', 'exposure_index'):
    original = raw/source[field]
    assert contract.sha(original) == source[field+'_sha256']
    shutil.copyfile(original, draft/original.name)
with (raw/'run-manifest.csv').open(newline='') as stream:
    reader = csv.DictReader(stream)
    rows = [row for row in reader if row['slot_id'] in origin['unstarted_slot_ids']]
    fields = reader.fieldnames
assert [row['slot_id'] for row in rows] == origin['unstarted_slot_ids']
with (draft/'run-manifest.csv').open('x', newline='') as stream:
    writer = csv.DictWriter(stream, fields)
    writer.writeheader()
    writer.writerows(rows)
path = draft/'development-plan.json'
budgets = dict(source['budgets'], max_attempts=3600, max_tokens=12000000, max_wall_time_s=10800)
plan = dict(source, schema_version=contract.VERSION, scope=contract.CONTINUATION_SCOPE,
            stop_policy=contract.CONTINUATION_STOP_POLICY, continuation=origin, slots=slots, budgets=budgets,
            execution_path=str(path), source_sha256=contract.source_hashes())
atomic_json(path, plan)
contract.validate_plan(path)
digest = contract.sha(path)
atomic_json(draft/'prepare-gate.json', gate)
atomic_json(draft/'authorization-request.json', dict(
    schema_version=contract.VERSION+':authorization_request', status='REQUIRES_HASH_BOUND_RECEIPT',
    plan_sha256=digest, model=plan['binding']['chat_model'], slots=len(slots), budgets=budgets))
atomic_json(draft/'revision.json', dict(
    continuation=origin, original_slots=len(source['slots']), original_budgets=source['budgets'],
    excluded_slots=[slot['slot_id'] for slot in source['slots'] if slot not in slots],
    excluded_v4_unresolved_attempt='73f81bb957334f31ab73953866a26439',
    prior_v4_unknown_tokens=10458,
    prior_v3_unknown_tokens=26693, historical_v2_unknown_tokens=14387,
    cumulative_v3_v4_v5_caps=dict(max_attempts=origin['spent_attempts']+budgets['max_attempts'],
        max_tokens=origin['spent_tokens']+budgets['max_tokens'],
        max_wall_time_s=origin['spent_wall_s']+budgets['max_wall_time_s']),
    frozen_data_reused=True, formal_N=None, host_guard='macOS scoped caffeinate and suspend-inclusive deadlines'))
files = {p.name:contract.sha(p) for p in sorted(draft.iterdir())}
atomic_json(draft/'preparation-manifest.json', dict(
    status='SEALED_PREPARATION_ONLY', plan_sha256=digest, execution_authorized=False,
    real_model_calls=0, file_count=len(files), files=files))
prepared = HERE/'prepared-inputs'
prepared.mkdir()
for p in draft.iterdir():
    shutil.copyfile(p, prepared/p.name)
    p.chmod(0o444)
result = dict(plan_path=str(path.relative_to(ROOT)), plan_sha256=digest,
              preparation_manifest_sha256=contract.sha(draft/'preparation-manifest.json'),
              slots=len(slots), budgets=budgets, model_calls=0, **origin)
atomic_json(HERE/'preparation-result.json', result)
print(json.dumps(result))
