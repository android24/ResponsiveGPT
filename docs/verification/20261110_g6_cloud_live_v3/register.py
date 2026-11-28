"""Register observed v3 real development outcomes without formal freeze."""
import datetime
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

before = read(HERE/'before/acceptance-registry.json')
rpath = BASE/'acceptance-registry.json'
registry = read(rpath)
g6 = registry['stages'][6]
pending = g6['pending_cloud_development']
assert registry['stages'][:6]==before['stages'][:6]
assert registry['scientific_claims']==before['scientific_claims']
assert g6['status']=='IN_PROGRESS'
assert all((BASE/n).read_bytes()==(HERE/'before'/n).read_bytes()
           for n in ('acceptance-criteria.csv','protocol-freeze.json'))
report = read(HERE/'live-content-review.json')
assert pending['plan_sha256']==report['plan_sha256']
now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
manifest = HERE/'manifest.json'
if not manifest.exists():
    assert pending['status']=='AUTHORIZED_BATCH_RUNNING'
    assert report['statuses']=={'COMPLETED':1,'FAILED':1,'NOT_STARTED_BATCH_STOP':8}
    totals=report['totals']
    assert totals['executed_frames']==1165 and totals['frozen_frames']==300
    assert totals['known_total_tokens']==1481047 and totals['reserved_tokens']==321363
    pending.update(status='EXECUTED_PARTIAL_STOPPED_UNRESOLVED',execution_eligibility='CONSUMED_SINGLE_USE',
        authorization=ref(HERE/'raw/authorization.json'),batch_status=ref(HERE/'raw/batch-status.json'),
        live_review=ref(HERE/'live-content-review.json'),real_model_calls=355,cloud_attempts=355,
        verified_cloud_responses=354,known_tokens=1481047,reserved_tokens=321363,
        unresolved_cloud_tokens=26693,executed_source_frames=1165,completed_slots=1)
    evidence=[ref(HERE/n) for n in ('README.md','live-content-review.json','terminal-diagnostics.json','raw/batch-status.json')]
    notes={
        'DEV-04':'HOLD: one complete fixed-profile slot and one partial full-history slot. Real matched effect/safety threshold evidence incomplete.',
        'DEV-05':'HOLD: measured 601 attempts, 1481047 known tokens and 321363 reservations, including one unresolved paid reservation 26693. No complete matched independent unit or sample-size calculation.',
        'DEV-06':'HOLD: exact approved v3 consumed. Direct route verified with real responses; no formal protocol freeze.',
        'DEV-07':'HOLD: fixed-profile 900 frames, 300 frozen checks, four withheld feedback records. Full-history 265 frames then SDK timeout; two invalid replies retained, eight slots unstarted. No complete matched comparison.',
    }
    for item in g6['evidence_records']:
        if item['criterion_id'] in notes:
            assert item['result']=='HOLD'
            item.update(assessed_at=now,reviewed_by='Codex substantive v3 live evidence review',notes=notes[item['criterion_id']])
            item['artifacts'].extend(evidence)
else:
    item=ref(manifest)
    assert all(x['path']!=item['path'] for x in g6['development_evidence_bundles'])
    g6['development_evidence_bundles'].append(dict(**item,members=read(manifest)['file_count'],
        scope='Approved v3 live: one completed 900-frame slot, one partial 265-frame slot, SDK timeout and eight unstarted slots retained'))
    pending['live_evidence_manifest']=item
    for record in g6['evidence_records']:
        if record['criterion_id'] in {'DEV-04','DEV-05','DEV-06','DEV-07'}:
            record['artifacts'].append(item)
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write(f'\nG6 v3 live evidence sealed at {item["path"]}, SHA-256 `{item["sha256"]}`, {read(manifest)["file_count"]} members. Registry snapshot precedes the pointer.\n')
registry['updated_at']=now
rpath.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(G6=g6['status'],batch=pending['status'],sealed=manifest.exists())))
