"""Review v8 inventory against sealed v7 evidence and its original resource cap."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/'src'))
from responsivegpt.application import g6_cloud_contract as contract

path = ROOT/'docs/plans/20261122_g6_continuation_v8/development-plan.json'
plan = contract.validate_plan(path)
origin, old, selected = contract.v7_unstarted_continuation()
raw = ROOT/'docs/verification/20261122_g6_cloud_live_v7/raw'
batch = json.loads((raw/'batch-status.json').read_text())
original_status = {row['slot_id']: row['status'] for row in batch['runs']}
assert len(selected) == len(plan['slots']) == 29
assert all(original_status[sid] == 'NOT_STARTED_BATCH_STOP' for sid in origin['source_slot_ids'])
assert plan['slots'] == selected
assert not any((path.parent/name).exists() for name in ('authorization.json', 'batch-started.json', 'runs'))
assert all(contract.sha(path.parent/old[key]) == old[key+'_sha256']
           for key in ('split', 'targets', 'exposure_index'))
projected = {key: origin[spent] + plan['budgets'][key] for key, spent in (
    ('max_attempts', 'spent_attempts'), ('max_tokens', 'spent_tokens'),
    ('max_wall_time_s', 'spent_wall_s'))}
assert all(value <= old['budgets'][key] for key, value in projected.items())
coverage = defaultdict(dict)
for slot, status in zip(old['slots'], batch['runs'], strict=True):
    coverage[slot['unit_id']][slot['arm']] = status['status']
for slot in selected:
    coverage[slot['unit_id']][slot['arm']] = 'PROSPECTIVE_IF_COMPLETE_AND_OBSERVED'
potential = {}
eligible = {'COMPLETED', 'PROSPECTIVE_IF_COMPLETE_AND_OBSERVED'}
for arm in contract.ARMS[:-1]:
    potential[arm] = sum(row['full'] in eligible and row[arm] in eligible for row in coverage.values())
assert potential == {'fixed_profile': 6, 'full_history_direct': 7,
                     'transparent_update': 6, 'respond_pattern_plus_transparent': 7}
output = dict(status='REVIEWED_PENDING_NEW_SINGLE_USE_APPROVAL', plan_sha256=contract.sha(path),
              slots=29, original_units=7, new_units=0, prior_consumption=origin,
              budgets=plan['budgets'], cumulative_upper_bounds=projected,
              original_budget=old['budgets'], prospective_pair_coverage=potential,
              prospective_coverage_is_not_a_result=True,
              missing_failed_slots_retained=[sid for sid,status in original_status.items()
                                            if status in ('FAILED', 'INTERRUPTED_OR_LAUNCH_FAILED')],
              source_bridge=json.loads((HERE/'source-bridge.json').read_text()),
              real_model_calls=0, formal_N=None, scientific_claims='NOT_EVALUATED')
(HERE/'plan-review.json').write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n')
print(json.dumps({key: value for key,value in output.items()
                  if key not in ('source_bridge', 'prior_consumption')}, ensure_ascii=False))
