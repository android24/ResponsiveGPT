"""Reconcile v5 execution and the immutable prior spend."""
from collections import Counter
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def read(path):
    return json.loads(path.read_text())

raw = HERE/'raw'
plan = read(raw/'development-plan.json')
origin = plan['continuation']
prior = read(ROOT/'docs/verification/20261110_g6_cloud_live_v4/live-content-review.json')
batch = read(raw/'batch-status.json')
marker = read(raw/'batch-started.json')
review = read(HERE/'live-content-review.json')
assert [slot['slot_id'] for slot in batch['runs']] == origin['unstarted_slot_ids']
assert marker['clock_includes_suspend'] is True
assert marker['power_guard']['assertions'] == ['PreventSystemSleep', 'PreventUserIdleSystemSleep']
assert marker['deadline_wall_s'] > 0
assert batch['pending'] == 0
assert not any(row['status'] == 'STARTED_WITHOUT_FINAL_STATUS' for row in batch['runs'])
assert set(origin['unstarted_slot_ids']).isdisjoint(
    rec['slot_id'] for rec in prior['records'] if rec['batch_status'] in ('COMPLETED','FAILED'))
freeze_checks = {}
for row in review['records']:
    if row['batch_status'] == 'COMPLETED':
        assert row['trajectory']['frames'] == 900 and row['trajectory']['frozen_frames'] == 300
        assert row['requests']['totals'].get('unresolved_requests', 0) == 0
        root = raw/'runs'/row['slot_id']
        capsule = read(root/'freeze-capsule.json')
        summary = read(root/'summary.json')
        digest = hashlib.sha256((root/'preferences.sqlite').read_bytes()).hexdigest()
        assert capsule['source_frame'] == 600 and digest == capsule['preference_store_sha256']
        assert summary['frozen_state_checks'] == 300 and summary['frozen_store_unchanged']
        scores = root/'evaluation/scores.sqlite'
        wal = scores.with_name(scores.name+'-wal')
        assert not wal.exists() or wal.stat().st_size == 0
        with closing(sqlite3.connect(scores.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
            feedback = db.execute("SELECT result FROM deliveries WHERE decision_id LIKE 'episode:2:%'").fetchall()
        assert len(feedback) == 4 and all(json.loads(body)['status']=='withheld_frozen_evaluation' for body, in feedback)
        freeze_checks[row['slot_id']] = dict(store_sha256=digest, state_checks=300, withheld_feedback=4)
    elif row['batch_status'] == 'NOT_STARTED_BATCH_STOP':
        assert not (raw/'runs'/row['slot_id']).exists()
total = review['totals']
cumulative = dict(
    attempts=origin['spent_attempts']+total.get('attempts', 0),
    known_plus_reserved_tokens=origin['spent_tokens']+total.get('known_total_tokens', 0)+total.get('reserved_tokens', 0),
    wall_seconds=origin['spent_wall_s']+math.ceil(batch['wall_elapsed_s']))
assert cumulative['attempts'] <= 6000
assert cumulative['known_plus_reserved_tokens'] <= 20000000
assert cumulative['wall_seconds'] <= 18000
paired = Counter(rec['unit_id'] for rec in review['records'] if rec['batch_status'] == 'COMPLETED')
v3 = read(ROOT/'docs/verification/20261110_g6_cloud_live_v3/live-content-review.json')
original_slots = {row['slot_id']: row['batch_status'] for row in v3['records']}
for report in (prior, review):
    for row in report['records']:
        assert original_slots[row['slot_id']] == 'NOT_STARTED_BATCH_STOP'
        original_slots[row['slot_id']] = row['batch_status']
assert len(original_slots) == 10
errors = {}
for path in sorted((raw/'runs').glob('*/g6-transport-errors.jsonl')):
    errors[path.parent.name] = [json.loads(line) for line in path.read_text().splitlines()]
output = dict(cumulative_v3_v4_v5=cumulative, completed_slots_by_unit=dict(paired),
              complete_same_version_paired_units=[unit for unit, count in paired.items() if count == 5],
              original_slot_statuses=original_slots,
              original_slot_status_counts=dict(Counter(original_slots.values())),
              prior_v4_unresolved_attempt='73f81bb957334f31ab73953866a26439', prior_v4_unresolved_reserved_tokens=10458,
              prior_v3_unresolved_attempt='054c5684c27040368db5df82dfe2e485',
              prior_v3_unresolved_reserved_tokens=26693, historical_v2_unresolved_reserved_tokens=14387,
              transport_errors=errors, frozen_evaluation_checks=freeze_checks, scientific_support='NOT_EVALUATED')
(HERE/'cumulative-accounting.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(output))
