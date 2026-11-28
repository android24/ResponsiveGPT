"""Record the real v6 outcome and attach its immutable evidence pointer."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT/'docs/plans/20261028_execution'

def read(path):
    return json.loads(path.read_text())

def ref(path):
    return dict(path=str(path.relative_to(ROOT)),sha256=hashlib.sha256(path.read_bytes()).hexdigest())

path = BASE/'acceptance-registry.json'
registry = read(path)
before = read(HERE/'before/acceptance-registry.json')
assert registry['stages'][:6]==before['stages'][:6] and registry['stages'][7:]==before['stages'][7:]
assert registry['scientific_claims']==before['scientific_claims']
assert all((BASE/name).read_bytes()==(HERE/'before'/name).read_bytes()
           for name in ('acceptance-criteria.csv','protocol-freeze.json'))
g6 = registry['stages'][6]
assert g6['status']=='IN_PROGRESS'
pending = g6['pending_cloud_development']
report = read(HERE/'live-content-review.json')
paired = read(HERE/'paired-feasibility-review.json')
assert report['plan_sha256']==pending['plan_sha256']
complete = report['statuses'].get('COMPLETED',0)
passed = paired['engineering_feasibility_complete']
assert passed == (complete==2)
now = datetime.now(timezone(timedelta(hours=8))).isoformat()
seal = HERE/'manifest.json'
if not seal.exists():
    assert pending['status']=='EXECUTING_V6_TWO_CONTROL_DEVELOPMENT'
    total = report['totals']
    pending.update(status='EXECUTED_BOTH_CONTROLS_COMPLETE' if passed else 'EXECUTED_WITH_INCOMPLETE_CONTROLS',
        execution_eligibility='CONSUMED_SINGLE_USE',
        authorization=ref(HERE/'raw/authorization.json'),started_marker=ref(HERE/'raw/batch-started.json'),
        batch_status=ref(HERE/'raw/batch-status.json'),live_review=ref(HERE/'live-content-review.json'),
        paired_feasibility=ref(HERE/'paired-feasibility-review.json'),completed_slots=complete,
        statuses=report['statuses'],real_model_calls=total.get('chat_attempts',0),
        known_tokens=total.get('known_total_tokens',0),reserved_tokens=total.get('reserved_tokens',0),
        executed_source_frames=total.get('executed_frames',0),cross_revision_feasibility_units=int(passed),
        same_version_five_arm_units=0)
    evidence=[ref(HERE/name) for name in ('README.md','live-content-review.json',
                                        'paired-feasibility-review.json','raw-source-sha256.json')]
    for row in g6['evidence_records']:
        if row['criterion_id'] not in ('DEV-04','DEV-05','DEV-06','DEV-07'):
            continue
        row['artifacts'].extend(evidence)
        row['assessed_at']=now
        row['reviewed_by']='Codex real v6 trajectory, retained failure and output contract review'
        if row['criterion_id']=='DEV-07':
            row['result']='PASS' if passed else 'HOLD'
            row['notes']=(f'V6 completed {complete}/2 controls. Historical four failed slots retained. '
                          f'Cross-revision five-arm development feasibility units: {int(passed)}. '
                          'Deployment, accounting, freeze and separate observed outcome checks recorded. '
                          'Formal sample size and scientific effects remain pending.')
        elif row['criterion_id']=='DEV-04':
            row['notes']='HOLD. Mixed revisions and one declared unit do not establish a basis for formal substantive effect and safety margins.'
        elif row['criterion_id']=='DEV-05':
            row['notes']='HOLD. Actual v6 budgets and all interruption/eligibility records preserved. Cross-unit paired variance and formal N remain open.'
        else:
            row['notes']='HOLD. Approved development IDs executed within immutable G6 plan. Formal protocol and formal run manifest still unfrozen.'
else:
    item=ref(seal)
    assert 'live_evidence_manifest' not in pending
    pending['live_evidence_manifest']=item
    g6['development_evidence_bundles'].append(dict(**item,members=read(seal)['file_count'],
        scope='Approved real v6 unit 2 two controls and matched engineering feasibility review'))
    for row in g6['evidence_records']:
        if row['criterion_id'] in ('DEV-04','DEV-05','DEV-06','DEV-07'):
            row['artifacts'].append(item)
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write(f'\nG6 v6 真实运行证据已封存，{item["path"]}，SHA-256 `{item["sha256"]}`。\n')
registry['updated_at']=now
path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(status=pending['status'],completed=complete,DEV_07='PASS' if passed else 'HOLD',sealed=seal.exists())))
