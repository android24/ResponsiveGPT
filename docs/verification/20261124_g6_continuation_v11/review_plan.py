"""Verify exact unstarted selection and preserve conservative historical status."""
from collections import defaultdict
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.application import g6_cloud_contract as contract

path=ROOT/'docs/plans/20261124_g6_continuation_v11/development-plan.json'
plan=contract.validate_plan(path)
origin,source,slots=contract.v10_unstarted_continuation()
archive=ROOT/'docs/verification/20261123_g6_cloud_live_v10'
batch=json.loads((archive/'raw/batch-status.json').read_text())
statuses={row['slot_id']:row['status'] for row in batch['runs']}
assert len(slots)==7 and plan['slots']==slots
assert all(statuses[sid]=='NOT_STARTED_BATCH_STOP' for sid in origin['source_slot_ids'])
assert not any((path.parent/name).exists() for name in ('authorization.json','batch-started.json','runs'))
for key in ('split','targets','exposure_index'):
    assert contract.sha(path.parent/source[key])==source[key+'_sha256']
previous=json.loads((archive/'cumulative-content-review.json').read_text())
coverage=defaultdict(dict)
for row in previous['records']:coverage[row['unit_id']][row['arm']]=row['batch_status']
for slot in slots:coverage[slot['unit_id']][slot['arm']]='PROSPECTIVE_IF_COMPLETE_AND_OBSERVED'
eligible={'COMPLETED','PROSPECTIVE_IF_COMPLETE_AND_OBSERVED'}
prospective={arm:sum(row['full'] in eligible and row[arm] in eligible for row in coverage.values())
             for arm in contract.ARMS[:-1]}
assert all(value<=7 for value in prospective.values())
upper={key:origin[spent]+plan['budgets'][key] for key,spent in (
    ('max_attempts','spent_attempts'),('max_tokens','spent_tokens'),('max_wall_time_s','spent_wall_s'))}
assert upper['max_attempts']<=21000 and upper['max_tokens']<=70000000 and upper['max_wall_time_s']<=63000
output=dict(status='REVIEWED_USER_CONTINUATION_INSTRUCTION_RECORDED_PENDING_OFFLINE_QUALIFICATION',plan_sha256=contract.sha(path),slots=7,
    original_units=7,new_units=0,prior_consumption=origin,budgets=plan['budgets'],
    cumulative_upper_bounds=upper,prospective_pair_coverage=prospective,
    prospective_coverage_is_not_a_result=True,historical_supervisor_failed_900_frame_slot_preserved=True,
    real_model_calls=0,formal_N=None,scientific_claims='NOT_EVALUATED')
(HERE/'plan-review.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({key:value for key,value in output.items() if key!='prior_consumption'}))
