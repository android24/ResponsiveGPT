"""Record the consumed, stopped live batch in the G6 acceptance registry."""
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT/'docs/plans/20261028_execution'

def read(p):
    return json.loads(p.read_text())

def ref(p):
    return dict(path=str(p.relative_to(ROOT)), sha256=hashlib.sha256(p.read_bytes()).hexdigest())

report = read(HERE/'live-content-review.json')
diag = read(HERE/'failure-diagnostics.json')
reg_path = BASE/'acceptance-registry.json'
registry = read(reg_path)
old = read(HERE/'before/acceptance-registry.json')
g6 = registry['stages'][6]
assert registry['stages'][:6] == old['stages'][:6]
assert registry['scientific_claims'] == old['scientific_claims']
assert g6['status'] == 'IN_PROGRESS'
assert (BASE/'protocol-freeze.json').read_bytes() == (HERE/'before/protocol-freeze.json').read_bytes()
assert (BASE/'acceptance-criteria.csv').read_bytes() == (HERE/'before/acceptance-criteria.csv').read_bytes()
now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
seal = HERE/'manifest.json'
if not seal.exists():
    assert report['statuses'] == {'FAILED': 1, 'NOT_STARTED_BATCH_STOP': 9}
    assert report['totals']['chat_attempts'] == report['totals']['unresolved_requests'] == 1
    assert report['totals']['reserved_tokens'] == 18431
    pending = g6['pending_cloud_development']
    assert pending['plan_sha256'] == report['plan_sha256']
    assert pending['status'] == 'PREPARED_PENDING_EXPLICIT_USER_APPROVAL'
    pending.update(status='EXECUTED_STOPPED_UNRESOLVED', execution_eligibility='CONSUMED_SINGLE_USE',
        authorization=ref(HERE/'raw/authorization.json'), real_model_calls=1, cloud_attempts=1,
        verified_cloud_responses=0, known_tokens=0, reserved_tokens=18431, executed_source_frames=0,
        batch_status=ref(HERE/'raw/batch-status.json'), live_review=ref(HERE/'live-content-review.json'))
    notes = {
        'DEV-04': 'HOLD: real v2 development stopped before the first outcome. No evidence for scientific delta, safety margin or statistical thresholds.',
        'DEV-05': 'HOLD: approved v2 executed once. Eight attempts and 18431 reserved tokens reconciled to the ledger. No independent unit completed and no real development variance was estimated.',
        'DEV-06': 'HOLD: authorized exact v2 batch consumed, one connection timeout and nine slots unstarted. Formal protocol remains unfrozen.',
        'DEV-07': 'HOLD: first fixed-profile cloud attempt ended in ConnectTimeout/APITimeoutError. Seven local vectors verified, no executed frame and no verified cloud response. Stop, unknown reservation and all nine unstarted slots retained.',
    }
    artifacts = [ref(HERE/name) for name in ('README.md','live-content-review.json','failure-diagnostics.json','raw/batch-status.json')]
    for record in g6['evidence_records']:
        if record['criterion_id'] in notes:
            assert record['result'] == 'HOLD'
            record.update(assessed_at=now,reviewed_by='Codex substantive live raw-evidence review',notes=notes[record['criterion_id']])
            record['artifacts'].extend(artifacts)
else:
    item = ref(seal)
    assert all(item['path'] != e['path'] for e in g6['development_evidence_bundles'])
    g6['development_evidence_bundles'].append(dict(**item, members=read(seal)['file_count'],
        scope='Approved v2 real cloud batch stopped on first unresolved connection timeout; seven local vectors; 0 frames; 9 unstarted'))
    for record in g6['evidence_records']:
        if record['criterion_id'] in {'DEV-04','DEV-05','DEV-06','DEV-07'}:
            record['artifacts'].append(item)
    g6['pending_cloud_development']['live_evidence_manifest'] = item
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write(f'\nG6 live v2 evidence sealed at {item["path"]}, SHA-256 `{item["sha256"]}`, {read(seal)["file_count"]} members. Registry snapshot precedes this pointer.\n')
registry['updated_at'] = now
reg_path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(G6=g6['status'], batch=g6['pending_cloud_development']['status'], sealed=seal.exists())))
