"""Register actual execution and attach its sealed artifact pointer."""
from copy import deepcopy
import datetime
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT/'docs/plans/20261028_execution'
DRAFT = ROOT/'docs/plans/20261111_g6_cloud_development_v5'

def read(path):
    return json.loads(path.read_text())

def ref(path):
    return dict(path=str(path.relative_to(ROOT)), sha256=hashlib.sha256(path.read_bytes()).hexdigest())

path = BASE/'acceptance-registry.json'
registry = read(path)
before = read(HERE/'before/acceptance-registry.json')
assert registry['stages'][:6] == before['stages'][:6]
assert registry['stages'][7:] == before['stages'][7:]
assert registry['scientific_claims'] == before['scientific_claims']
assert all((BASE/n).read_bytes() == (HERE/'before'/n).read_bytes()
           for n in ('acceptance-criteria.csv','protocol-freeze.json'))
g6 = registry['stages'][6]
assert g6['status'] == 'IN_PROGRESS'
pending = g6['pending_cloud_development']
now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
seal = HERE/'manifest.json'
if not seal.exists():
    report = read(HERE/'live-content-review.json')
    cumulative = read(HERE/'cumulative-accounting.json')
    total = report['totals']
    complete = report['statuses'].get('COMPLETED', 0)
    assert pending['plan_sha256'] == report['plan_sha256']
    assert report['scientific_claims'] == 'NOT_EVALUATED'
    pending.update(
        status=('EXECUTED_ALL_ELIGIBLE_SLOTS' if complete == 6
                else 'EXECUTED_ALL_ELIGIBLE_SLOTS_WITH_FAILURES' if not any(k.startswith('NOT_STARTED') for k in report['statuses'])
                else 'EXECUTED_PARTIAL_STOPPED'),
        execution_eligibility='CONSUMED_SINGLE_USE',
        authorization=ref(HERE/'raw/authorization.json'),
        started_marker=ref(HERE/'raw/batch-started.json'),
        batch_status=ref(HERE/'raw/batch-status.json'),
        live_review=ref(HERE/'live-content-review.json'),
        cumulative_accounting=ref(HERE/'cumulative-accounting.json'),
        real_model_calls=total.get('chat_attempts',0),
        known_tokens=total.get('known_total_tokens',0),
        reserved_tokens=total.get('reserved_tokens',0),
        executed_source_frames=total.get('executed_frames',0),
        completed_slots=complete,
        statuses=report['statuses'],
        original_slot_status_counts=cumulative['original_slot_status_counts'],
        same_version_complete_paired_units=cumulative['complete_same_version_paired_units'])
    for row in g6['evidence_records']:
        if row['criterion_id'] not in ('DEV-04','DEV-05','DEV-06','DEV-07'):
            continue
        row['artifacts'].extend([ref(HERE/n) for n in ('README.md','live-content-review.json',
                              'cumulative-accounting.json','raw-source-sha256.json','terminal-diagnostics.json')])
        if row['criterion_id'] == 'DEV-07':
            row['notes'] = (f'Continuation completed {complete}/6 eligible v5 slots. '
                            'Retained v3 and v4 incomplete slots and all terminal evidence. '
                            'G6 formal feasibility and effect/safety basis remain open.')
            row['assessed_at'] = now
            row['reviewed_by'] = 'Codex real v5 trajectory and request reconciliation'
else:
    item = ref(seal)
    assert 'live_evidence_manifest' not in pending
    pending['live_evidence_manifest'] = item
    g6['development_evidence_bundles'].append(dict(**item, members=read(seal)['file_count'],
        scope='Approved v5 execution of original v4 unstarted slots, actual developer evidence'))
    for row in g6['evidence_records']:
        if row['criterion_id'] in ('DEV-04','DEV-05','DEV-06','DEV-07'):
            row['artifacts'].append(item)
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write(f'\nG6 v5 真实运行证据已封存，{item["path"]}，SHA-256 `{item["sha256"]}`。\n')
registry['updated_at'] = now
path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(status=pending['status'], completed=pending['completed_slots'], sealed=seal.exists())))
