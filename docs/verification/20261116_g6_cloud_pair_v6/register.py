"""Register offline requalification, outstanding formal work and the v6 draft."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT/'docs/plans/20261028_execution'
DRAFT = ROOT/'docs/plans/20261116_g6_cloud_development_v6'

def read(path):
    return json.loads(path.read_text())

def ref(path):
    return dict(path=str(path.relative_to(ROOT)),sha256=hashlib.sha256(path.read_bytes()).hexdigest())

p = BASE/'acceptance-registry.json'
registry = read(p)
before = read(HERE/'before/acceptance-registry.json')
assert registry['stages'][:6] == before['stages'][:6]
assert registry['stages'][7:] == before['stages'][7:]
assert registry['scientific_claims'] == before['scientific_claims']
assert all((BASE/name).read_bytes() == (HERE/'before'/name).read_bytes()
           for name in ('acceptance-criteria.csv','protocol-freeze.json'))
g6 = registry['stages'][6]
assert g6['status'] == 'IN_PROGRESS'
now = datetime.now(timezone(timedelta(hours=8))).isoformat()
seal = HERE/'manifest.json'
if not seal.exists():
    prior = g6['pending_cloud_development']
    assert prior['status'] == 'EXECUTED_ALL_ELIGIBLE_SLOTS_WITH_FAILURES'
    regression = read(HERE/'offline-final/result.json')
    assert regression['success'] and regression['run']==610 and regression['blocked_socket_attempts']==0
    review = read(HERE/'raw-content-review.json')
    assert review['reintegrated_frames']==4500 and review['frozen_state_hash_checks']==1500
    compatibility = read(HERE/'compatibility-review.json')
    assert len(compatibility['fixtures'])==5
    assert sum(row['reactive_output_contract_changed'] for row in compatibility['fixtures'])==2
    proof = read(HERE/'offline-final/fixtures/preference/g6_cloud_v5_response_regression.json')
    assert proof['replayed']=={'preference':3,'reactive':3} and proof['real_model_calls']==0
    draft = read(HERE/'draft-check.json')
    plan = ref(DRAFT/'development-plan.json')
    assert draft['plan_sha256']==plan['sha256'] and draft['slots']==2 and draft['model_calls']==0
    g6['cloud_development_history'].append(deepcopy(prior))
    g6['pending_cloud_development']=dict(plan_path=plan['path'],plan_sha256=plan['sha256'],
        status='PREPARED_PENDING_EXPLICIT_USER_APPROVAL',model='gpt-5.2',slots=2,
        independent_units=1,formal_N=None,real_model_calls=0,budget=draft['budgets'],
        previous_consumed_plan=prior['plan_path'],preparation_manifest=ref(DRAFT/'preparation-manifest.json'),
        historic_slot_status=prior['original_slot_status_counts'],
        historical_v2_unresolved_reservation_preserved=14387,
        prior_v3_unresolved_reservation_preserved=26693,prior_v4_unresolved_reservation_preserved=10458)
    refs=[ref(HERE/n) for n in ('README.md','offline-final/result.json','raw-content-review.json',
                              'compatibility-review.json','draft-check.json','unapproved-run-denied.log',
                              'development-coverage.json','dev04-dev07-draft.md',
                              'offline-final/fixtures/preference/g6_cloud_v5_response_regression.json')]
    refs.append(ref(DRAFT/'preparation-manifest.json'))
    notes={
        'DEV-01':'Five-arm deterministic v6 requalification: adverse raw responses replayed and 4500 physical fixture frames reconciled. Output instruction changes on two comparators disclosed. No live comparator distribution equivalence established.',
        'DEV-02':'v6 development split, targets and exposure index are byte-identical to v5. The plan locks the unused candidate pool provenance and declares two new IDs for a previously exposed development unit.',
        'DEV-03':'Frozen metric and unchanged evaluation input verified in all five fixtures; 1500 frozen checks and 20 withheld feedback deliveries.',
        'DEV-04':'Prepared candidate comparison family, endpoint, effect and safety margin derivation. No sufficient developed basis to freeze values.',
        'DEV-05':'Preserve observed/unknown/bounded/invalid outcomes. Prepared precision calculation and failure rules. Real paired variance and formal N unavailable.',
        'DEV-06':'v6 finite two-slot development draft sealed. Required formal protocol fields, formal N and locked run manifest remain pending.',
        'DEV-07':'Reviewed all ten historical terminal statuses. Two exact missing controls for unit 2 prepared with new IDs and bound to v5 inputs, pending execution approval. Prior failures retained. Cross-version comparison limited to engineering feasibility.',
    }
    for row in g6['evidence_records']:
        cid=row['criterion_id']
        row.update(result='PASS' if cid in ('DEV-01','DEV-02','DEV-03') else 'HOLD',
                   assessed_at=now,reviewed_by='Codex response replay, matched fixtures and development review',
                   notes=notes[cid],code_sha256=regression['source_sha256'])
        row['artifacts'].extend(refs)
else:
    item=ref(seal)
    assert all(existing['path']!=item['path'] for existing in g6['development_evidence_bundles'])
    g6['development_evidence_bundles'].append(dict(**item,members=read(seal)['file_count'],
        scope='G6 v6 offline response remediation, DEV-04 to DEV-07 draft and pending two-slot approval'))
    for row in g6['evidence_records']:
        row['artifacts'].append(item)
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write(f'\nG6 v6 准备证据已封存，{item["path"]}，SHA-256 `{item["sha256"]}`。\n')
registry['updated_at']=now
p.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(G6=g6['status'],plan=g6['pending_cloud_development']['plan_sha256'],sealed=seal.exists())))
