"""Join actual executions without renaming any historical slot or method."""
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = ROOT/'docs/verification/20261123_g6_cloud_live_v10'

def read(path):
    return json.loads(path.read_text())

previous = read(OLD/'cumulative-content-review.json')
live = read(HERE/'live-content-review.json')
plan = read(HERE/'raw/development-plan.json')
proof = read(HERE/'calibration-content-review.json')
records = deepcopy(previous['records'])
positions = {row['slot_id']: index for index,row in enumerate(records)}
assert len(records) == 35 and len(live['records']) == 7
for source_id, current in zip(plan['continuation']['source_slot_ids'], live['records'], strict=True):
    index = positions[source_id]
    old = records[index]
    assert old['batch_status'] == 'NOT_STARTED_BATCH_STOP'
    records[index] = dict(deepcopy(current), source_batch='v11', original_slot_id=old['original_slot_id'],
                         prior_execution_slot_id=source_id, prior_status=old['batch_status'])
by_unit = defaultdict(list)
for entry in records:
    by_unit[entry['unit_id']].append(entry)
assert len(by_unit) == 7 and all(len(rows)==5 for rows in by_unit.values())
complete = [uid for uid,rows in by_unit.items() if all(row['batch_status']=='COMPLETED' for row in rows)]
totals = Counter(previous['totals'])
totals.update(live['totals'])
wall = previous['elapsed_seconds'] + live['elapsed_seconds']
assert totals['attempts'] <= 21000
assert totals['known_total_tokens'] + totals['reserved_tokens'] <= 70000000
assert wall <= 63000
output = dict(status='CUMULATIVE_V7_V8_V9_V10_V11_RECONCILED', independent_units=7, records=records,
    totals=dict(totals), elapsed_seconds=wall,
    statuses=dict(Counter(row['batch_status'] for row in records)),
    method_equivalent_five_arm_units=complete,
    identity_bridge='Original v7 algorithms/controller/simulator/metric unchanged. v8 changes three G6 host/authorization/entry files; v9 changes scope selection/diagnostics; v10 adds bounded process-group shutdown verification in the same G6-only entry and scope files. v11 adds durable account-wide HTTP401/403 stop and seven-slot selection only. Actual execution IDs and source batches retained.',
    source_batches=['v7','v8','v9','v10','v11'], formal_N=None, scientific_claims='NOT_EVALUATED')
(HERE/'cumulative-content-review.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({key:value for key,value in output.items() if key not in ('records','identity_bridge')}))
