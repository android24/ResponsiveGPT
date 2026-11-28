"""Register the reviewed v7 development proposal and the sourced safety gap."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
BASE=ROOT/'docs/plans/20261028_execution'
DRAFT=ROOT/'docs/plans/20261122_g6_calibration_v7'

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
now=datetime.now(timezone(timedelta(hours=8))).isoformat()
seal=HERE/'manifest.json'
if not seal.exists():
    previous=g6['pending_cloud_development']
    assert previous['status']=='EXECUTED_BOTH_CONTROLS_COMPLETE'
    tests=read(HERE/'offline-final/result.json')
    plan=read(HERE/'plan-review.json')
    compatibility=read(HERE/'compatibility-review.json')
    raw=read(HERE/'raw-content-review.json')
    assert tests['success'] and tests['run']==612 and tests['blocked_socket_attempts']==0
    assert plan['slots']==35 and plan['independent_units']==7 and plan['real_model_calls']==0
    assert raw['reintegrated_frames']==4500 and raw['raw_response_sha256_verified']==2293
    assert len(compatibility['fixtures'])==5 and compatibility['common_wire']['requests_identical']
    g6['cloud_development_history'].append(deepcopy(previous))
    g6['pending_cloud_development']=dict(
        plan_path=str((DRAFT/'development-plan.json').relative_to(ROOT)),plan_sha256=plan['plan_sha256'],
        status='PREPARED_PENDING_EXPLICIT_USER_APPROVAL',model='gpt-5.2',slots=35,
        independent_units=7,formal_N=None,real_model_calls=0,budget=plan['budgets'],
        preparation_manifest=ref(DRAFT/'preparation-manifest.json'),
        statistical_design=ref(HERE/'calibration-rationale.json'),
        safety_sources=ref(HERE/'safety-source-review.json'),
        previous_consumed_plan=previous['plan_path'],
        authorization_scope='New finite calibration budget; historical approval is consumed',
        prior_evidence_manifest=previous['live_evidence_manifest'])
    evidence=[ref(HERE/name) for name in (
        'README.md','offline-final/result.json','raw-content-review.json','compatibility-review.json',
        'plan-review.json','unapproved-run-denied.log','calibration-rationale.json','safety-source-review.json',
        'safety-evidence.md','formal-protocol-draft-v2.json','commands.jsonl')]
    evidence.append(ref(DRAFT/'preparation-manifest.json'))
    notes={
        'DEV-01':'v7 engineering requalification: same bias-only fast contract across all five arms; fixed matched budgets and clocks; 4500 physical fixture frames. Real seven-unit variance study pending approval.',
        'DEV-02':'Seven new development target/context pairs regenerated from declared v7 seed with no overlap rejection or outcome filter. Current exposure and candidate pool disjointness reviewed. Formal candidate pool remains unused.',
        'DEV-03':'Evaluation semantics unchanged and verified in all five SDK fixtures: 1500 frozen checks, 20 withheld feedback events and raw response hashes.',
        'DEV-04':'HOLD. Official EU clauses, ISO public abstracts, NHTSA, RAND and NIST reviewed with source locators and applicability. No directly applicable positive risk-difference margin found for the simulator event denominator.',
        'DEV-05':'HOLD. Seven-unit same-version variance calibration proposed using marginal normal-theory SD precision, with simultaneous four-comparison uncertainty disclosed. Formal N, non-normal/missing outcomes and approved formal resources pending.',
        'DEV-06':'HOLD. v7 executable limited development plan prepared via normal CLI and formal draft v2 records remaining source and safety decisions. No formal split, formal run IDs or freeze committed.',
        'DEV-07':'Engineering requalification PASS. v6 real two-control completion retained; unchanged repaired interfaces verified on five common-wire SDK factories and matching 4500 numeric physical frames. Historical mixed-version feasibility does not supply the pending v7 paired variance.',
    }
    for row in g6['evidence_records']:
        cid=row['criterion_id']
        row.update(result='PASS' if cid in ('DEV-01','DEV-02','DEV-03','DEV-07') else 'HOLD',
                   assessed_at=now,reviewed_by='Codex sourced safety, seven-unit plan and raw SDK fixture review',
                   notes=notes[cid],code_sha256=tests['source_sha256'])
        row['artifacts'].extend(evidence)
else:
    item=ref(seal)
    assert all(row['path']!=item['path'] for row in g6['development_evidence_bundles'])
    for row in g6['evidence_records']:
        row['artifacts'].append(item)
    g6['development_evidence_bundles'].append(dict(**item,members=read(seal)['file_count'],
        scope='Common five-arm v7 output, official safety references and seven-unit pending calibration approval'))
    with (BASE/'execution-log.md').open('a') as file:
        file.write(f'\nG6 v7 开发准备已封存，{item["path"]}，SHA-256 `{item["sha256"]}`。\n')
registry['updated_at']=now
path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(G6=g6['status'],plan=g6['pending_cloud_development']['plan_sha256'],sealed=seal.exists())))
