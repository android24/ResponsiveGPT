"""Record v3 scoped requalification and the sealed evidence pointer."""
from copy import deepcopy
import datetime
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT/'docs/plans/20261028_execution'
DRAFT = ROOT/'docs/plans/20261110_g6_cloud_development_v3'

def read(path):
    return json.loads(path.read_text())

def ref(path):
    return dict(path=str(path.relative_to(ROOT)),sha256=hashlib.sha256(path.read_bytes()).hexdigest())

path = BASE/'acceptance-registry.json'
registry = read(path)
before = read(HERE/'before/acceptance-registry.json')
g6 = registry['stages'][6]
assert registry['stages'][:6] == before['stages'][:6]
assert registry['scientific_claims'] == before['scientific_claims']
assert g6['status'] == 'IN_PROGRESS'
assert all((BASE/n).read_bytes() == (HERE/'before'/n).read_bytes()
           for n in ('acceptance-criteria.csv','protocol-freeze.json'))
now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
manifest = HERE/'manifest.json'
if not manifest.exists():
    tests = read(HERE/'offline-final/result.json')
    preflight = read(HERE/'live-preflight.json')
    review = read(HERE/'raw-content-review.json')
    plan = ref(DRAFT/'development-plan.json')
    assert tests['success'] and tests['run']==604 and tests['blocked_socket_attempts']==0
    assert preflight['model_calls']==0 and preflight['plan_sha256']==plan['sha256']
    assert review['reintegrated_frames']==4500 and review['raw_response_sha256_verified']==2293
    pending = g6['pending_cloud_development']
    assert pending['status']=='EXECUTED_STOPPED_UNRESOLVED'
    g6.setdefault('cloud_development_history',[]).append(deepcopy(pending))
    g6['pending_cloud_development']=dict(plan_path=plan['path'],plan_sha256=plan['sha256'],
        status='PREPARED_PENDING_EXPLICIT_USER_APPROVAL',model='gpt-5.2',
        independent_units=2,slots=10,formal_N=None,real_model_calls=0,
        budget=dict(max_attempts=6000,max_tokens=20000000,max_wall_time_s=18000),
        preparation_manifest=ref(DRAFT/'preparation-manifest.json'),network_preflight=ref(HERE/'live-preflight.json'),
        previous_consumed_plan=pending['plan_path'],prior_unresolved_reservation_preserved=14387)
    g6['evidence_records']=deepcopy(before['stages'][6]['evidence_records'])
    evidence = [ref(HERE/n) for n in ('README.md','offline-final/result.json','raw-content-review.json',
        'plan-content-review.json','live-preflight.json','unapproved-run-denied.json','old-plan-denied.json')]
    evidence.append(ref(DRAFT/'preparation-manifest.json'))
    notes = {
        'DEV-01':'v3 engineering requalification: same five matched arms, 4500 physical frames reintegrated and 604 offline checks. Actual v3 direct transport and identical matched inputs; no scientific effect inferred.',
        'DEV-02':'Existing fixed two exposed developer units intentionally reused for v3, same 10 slots, byte-identical targets and split. Full current exposure inventory and holdout disjointness rechecked; no fresh selection or formal execution.',
        'DEV-03':'Existing endpoint qualification verified on v3 SDK fixtures. 1500 frozen state checks, 20 withheld events, four observed and one partially identified evaluation retained.',
        'DEV-04':'HOLD: thresholds, effect and safety margin still require qualifying real development data.',
        'DEV-05':'HOLD: v3 exact finite caps inherited. No new inference or independent-unit variance.',
        'DEV-06':'HOLD: v3 official direct endpoint, source, input and budget bound. Metadata preflight passed. Real batch requires exact v3 approval; formal protocol remains unfrozen.',
        'DEV-07':'HOLD: v2 stopped before any executed frame; original unknown preserved. v3 HEAD and Ollama metadata checks pass, fail-closed gating and SDK timeouts verified offline. Authenticated inference and matched development remain pending.',
    }
    for record in g6['evidence_records']:
        record.update(assessed_at=now,reviewed_by='Codex substantive v3 source and raw evidence review',
            notes=notes[record['criterion_id']],code_sha256=tests['source_sha256'])
        record['artifacts'].extend(evidence)
else:
    item=ref(manifest)
    assert all(x['path'] != item['path'] for x in g6['development_evidence_bundles'])
    for record in g6['evidence_records']:
        record['artifacts'].append(item)
    g6['development_evidence_bundles'].append(dict(**item,members=read(manifest)['file_count'],
        scope='v3 direct route, live metadata preflight, 604 offline regressions; pending exact new approval and zero model inference'))
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write(f'\nG6 v3 evidence sealed: {item["path"]}, SHA-256 `{item["sha256"]}`. Sealed registry snapshot precedes the pointer.\n')
registry['updated_at']=now
path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(G6=g6['status'],plan=g6['pending_cloud_development']['plan_sha256'],sealed=manifest.exists())))
