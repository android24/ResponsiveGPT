"""Record actual seven-slot results; never promote open scientific criteria."""
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
BASE=ROOT/'docs/plans/20261028_execution'
def read(path):return json.loads(path.read_text())
def ref(path):return dict(path=str(path.relative_to(ROOT)),sha256=hashlib.sha256(path.read_bytes()).hexdigest())

path=BASE/'acceptance-registry.json'
registry=read(path)
before=read(HERE/'before/acceptance-registry.json')
assert registry['stages'][:6]==before['stages'][:6] and registry['stages'][7:]==before['stages'][7:]
assert registry['scientific_claims']==before['scientific_claims']
for name in ('acceptance-criteria.csv','protocol-freeze.json'):
    assert (BASE/name).read_bytes()==(HERE/'before'/name).read_bytes()
g6=registry['stages'][6]
assert g6['status']=='IN_PROGRESS'
pending=g6['pending_cloud_development']
live=read(HERE/'live-content-review.json')
variance=read(HERE/'variance-review.json')
cumulative=read(HERE/'cumulative-content-review.json')
assert live['plan_sha256']==pending['plan_sha256']
now=datetime.now(timezone(timedelta(hours=8))).isoformat()
seal=HERE/'manifest.json'
if not seal.exists():
    assert pending['status']=='EXECUTING_V11_CONTINUATION'
    completed=live['statuses'].get('COMPLETED',0)
    total=live['totals']
    pending.update(status='EXECUTED_V11_ALL_SLOTS_COMPLETE' if completed==7 else 'EXECUTED_V11_WITH_FAILURES',
        execution_eligibility='CONSUMED_SINGLE_USE',authorization=ref(HERE/'raw/authorization.json'),
        started_marker=ref(HERE/'raw/batch-started.json'),batch_status=ref(HERE/'raw/batch-status.json'),
        live_review=ref(HERE/'live-content-review.json'),calibration_review=ref(HERE/'calibration-content-review.json'),
        variance_review=ref(HERE/'variance-review.json'),completed_slots=completed,statuses=live['statuses'],
        unstarted_slots=sum(v for k,v in live['statuses'].items() if k.startswith('NOT_STARTED')),
        real_model_calls=total.get('chat_attempts',0),known_tokens=total.get('known_total_tokens',0),
        reserved_tokens=total.get('reserved_tokens',0),executed_source_frames=total.get('executed_frames',0),
        same_version_five_arm_units=cumulative['method_equivalent_five_arm_units'],
        observed_pairs_by_comparison={a:r['observed_complete_pairs'] for a,r in variance['comparisons'].items()})
    artifacts=[ref(HERE/n) for n in ('README.md','live-content-review.json','calibration-content-review.json',
        'variance-review.json','cumulative-content-review.json','development-interpretation.json','raw-source-sha256.json')]
    for row in g6['evidence_records']:
        cid=row['criterion_id']
        if cid not in ('DEV-04','DEV-05','DEV-06','DEV-07'):continue
        row['artifacts'].extend(artifacts)
        row.update(assessed_at=now,reviewed_by='Codex v11 real trajectory, request accounting and cumulative retained-outcome review')
        if cid=='DEV-04':row['notes']='HOLD. Candidate effect 0.035 and primary-source safety applicability retained; no directly transferable positive simulator event-risk margin selected.'
        elif cid=='DEV-05':row['notes']='HOLD. Actual original seven-unit coverage, complete-pair SD and retained missing intervals reviewed. Formal N requires distribution, safety criterion, precision and resource decisions; conditional figures do not authorize more calls.'
        elif cid=='DEV-06':row['notes']='HOLD. Single-use seven-slot continuation consumed, actual results reconciled and preserved; formal split/config budget and freeze remain open.'
        else:row['notes']=f"Engineering execution reviewed: cumulative {cumulative['statuses'].get('COMPLETED',0)}/35 completed slots and {len(cumulative['method_equivalent_five_arm_units'])}/7 five-arm units. Historical failures, negative directions and all reservations retained."
    with (BASE/'README.md').open('a') as stream:
        stream.write('\n2026-11-24 G6 v11 [七槽真实续批与累计复核](../../verification/20261124_g6_cloud_live_v11/README.md)。本批终态 '+json.dumps(live['statuses'],ensure_ascii=False)+'，原35槽累计 '+json.dumps(cumulative['statuses'],ensure_ascii=False)+'。真实账本与完整七单位缺失区间保留；正式N/安全界限/协议未冻结。\n')
else:
    item=ref(seal)
    assert 'live_evidence_manifest' not in pending
    pending['live_evidence_manifest']=item
    g6['development_evidence_bundles'].append(dict(**item,members=read(seal)['file_count'],scope='Actual v11 seven-slot continuation and original seven-unit cumulative evidence'))
    for row in g6['evidence_records']:
        if row['criterion_id'] in ('DEV-04','DEV-05','DEV-06','DEV-07'):row['artifacts'].append(item)
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write('\nv11真实开发证据已封存：'+item['path']+'，SHA-256 '+item['sha256']+'。单次授权已消耗，全部历史失败及缺失保持原标签。\n')
registry['updated_at']=now
path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(status=pending['status'],completed=pending['completed_slots'],sealed=seal.exists())))
