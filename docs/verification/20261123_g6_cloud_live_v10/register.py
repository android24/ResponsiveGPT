"""Register the reviewed calibration without promoting unfinished formal criteria."""
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
BASE=ROOT/'docs/plans/20261028_execution'

def read(path):
    return json.loads(path.read_text())

def ref(path):
    return dict(path=str(path.relative_to(ROOT)),sha256=hashlib.sha256(path.read_bytes()).hexdigest())

path=BASE/'acceptance-registry.json'
registry=read(path)
before=read(HERE/'before/acceptance-registry.json')
assert registry['stages'][:6]==before['stages'][:6] and registry['stages'][7:]==before['stages'][7:]
assert registry['scientific_claims']==before['scientific_claims']
assert all((BASE/name).read_bytes()==(HERE/'before'/name).read_bytes()
           for name in ('acceptance-criteria.csv','protocol-freeze.json'))
g6=registry['stages'][6]
assert g6['status']=='IN_PROGRESS'
pending=g6['pending_cloud_development']
live=read(HERE/'live-content-review.json')
proof=read(HERE/'calibration-content-review.json')
variance=read(HERE/'variance-review.json')
assert live['plan_sha256']==pending['plan_sha256']
now=datetime.now(timezone(timedelta(hours=8))).isoformat()
seal=HERE/'manifest.json'
if not seal.exists():
    assert pending['status']=='EXECUTING_V10_CONTINUATION'
    complete=live['statuses'].get('COMPLETED',0)
    total=live['totals']
    pending.update(status='EXECUTED_V10_ALL_SLOTS_COMPLETE' if complete==27 else 'EXECUTED_V10_WITH_FAILURES',
        execution_eligibility='CONSUMED_SINGLE_USE',authorization=ref(HERE/'raw/authorization.json'),
        started_marker=ref(HERE/'raw/batch-started.json'),batch_status=ref(HERE/'raw/batch-status.json'),
        live_review=ref(HERE/'live-content-review.json'),calibration_review=ref(HERE/'calibration-content-review.json'),
        variance_review=ref(HERE/'variance-review.json'),completed_slots=complete,statuses=live['statuses'],
        real_model_calls=total.get('chat_attempts',0),known_tokens=total.get('known_total_tokens',0),
        reserved_tokens=total.get('reserved_tokens',0),executed_source_frames=total.get('executed_frames',0),
        same_version_five_arm_units=proof['same_version_five_arm_units'],
        observed_pairs_by_comparison={arm:row['observed_complete_pairs'] for arm,row in variance['comparisons'].items()})
    artifacts=[ref(HERE/name) for name in ('README.md','live-content-review.json','calibration-content-review.json',
                                          'variance-review.json','cumulative-content-review.json','raw-source-sha256.json')]
    for row in g6['evidence_records']:
        cid=row['criterion_id']
        if cid not in ('DEV-04','DEV-05','DEV-06','DEV-07'):
            continue
        row['artifacts'].extend(artifacts)
        row.update(assessed_at=now,reviewed_by='Codex v10 actual trajectory, output contract and variance review')
        if cid=='DEV-05':
            row['notes']='HOLD. Actual cumulative seven-unit coverage, complete-pair SD calculability and retained identification intervals reviewed; all missing and failed slots remain in the denominator. Formal N still requires safety criterion, distribution/precision and resource review.'
        elif cid=='DEV-04':
            row['notes']='HOLD. Existing candidate effect 0.035 and official safety-source applicability retained. No defensible directly transferable positive event-risk margin selected.'
        elif cid=='DEV-06':
            row['notes']='HOLD. Current calibration plan and all actual results immutable and reconciled. Formal split/config budget and freeze await remaining design inputs.'
        else:
            row['notes']=(f'Engineering execution reviewed: {complete}/35 technical-complete v7 slots, '
                          f'{len(proof["same_version_five_arm_units"])}/7 five-arm units. '
                          'Actual failures, incomplete outcomes, power history and request reserves retained.')
else:
    item=ref(seal)
    assert 'live_evidence_manifest' not in pending
    pending['live_evidence_manifest']=item
    g6['development_evidence_bundles'].append(dict(**item,members=read(seal)['file_count'],
        scope='Actual v10 continuation and cumulative v7/v8/v9/v10 and retained-outcome variance calculations'))
    for row in g6['evidence_records']:
        if row['criterion_id'] in ('DEV-04','DEV-05','DEV-06','DEV-07'):
            row['artifacts'].append(item)
    with (BASE/'execution-log.md').open('a') as out:
        out.write(f'\nG6 v10 真实开发证据已封存，{item["path"]}，SHA-256 `{item["sha256"]}`。\n')
registry['updated_at']=now
path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(status=pending['status'],complete=pending['completed_slots'],sealed=seal.exists())))
