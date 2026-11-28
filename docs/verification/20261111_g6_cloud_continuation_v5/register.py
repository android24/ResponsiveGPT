"""Record the v5 requalification, then attach the sealed bundle."""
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

p = BASE/'acceptance-registry.json'
registry = read(p)
before = read(HERE/'before/acceptance-registry.json')
assert registry['stages'][:6] == before['stages'][:6]
assert registry['stages'][7:] == before['stages'][7:]
assert registry['scientific_claims'] == before['scientific_claims']
assert all((BASE/n).read_bytes() == (HERE/'before'/n).read_bytes()
           for n in ('acceptance-criteria.csv','protocol-freeze.json'))
g6 = registry['stages'][6]
assert g6['status'] == 'IN_PROGRESS'
now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
seal = HERE/'manifest.json'
if not seal.exists():
    tests = read(HERE/'offline-final-v5/result.json')
    review = read(HERE/'raw-content-review.json')
    host = read(HERE/'host-protection-check.json')
    draft = read(HERE/'draft-check.json')
    plan = ref(DRAFT/'development-plan.json')
    prior = g6['pending_cloud_development']
    assert prior['status'] == 'EXECUTED_PARTIAL_STOPPED'
    assert tests['success'] and tests['run'] == 609 and tests['blocked_socket_attempts'] == 0
    assert review['reintegrated_frames'] == 4500 and review['raw_response_sha256_verified'] == 2293
    assert host['status'] == 'PASS' and len(host['assertions']) == 2
    assert draft['plan_sha256'] == plan['sha256'] and draft['slots'] == 6 and draft['model_calls'] == 0
    g6.setdefault('cloud_development_history', []).append(deepcopy(prior))
    g6['pending_cloud_development'] = dict(plan_path=plan['path'], plan_sha256=plan['sha256'],
        status='PREPARED_FOR_AUTHORIZED_V4_UNSTARTED_CONTINUATION', model='gpt-5.2',
        slots=6, independent_units=2, formal_N=None, real_model_calls=0, budget=draft['budgets'],
        preparation_manifest=ref(DRAFT/'preparation-manifest.json'),
        previous_consumed_plan=prior['plan_path'], prior_v4_unresolved_reservation_preserved=10458, prior_v3_unresolved_reservation_preserved=26693,
        historical_v2_unresolved_reservation_preserved=14387)
    evidence = [ref(HERE/n) for n in ('README.md','offline-final-v5/result.json','raw-content-review.json',
                                       'host-protection-check.json','draft-check.json','preparation-result.json',
                                       'offline-final-v5/fixtures/preference/g6_cloud_continuation_isolation.json')]
    evidence.append(ref(DRAFT/'preparation-manifest.json'))
    notes = {
        'DEV-01': 'v5 offline engineering requalification. Five matched arms and 4500 reintegrated frames. Only the six exact unstarted v4 slots are eligible for real continuation.',
        'DEV-02': 'Both exposed development units and their split, targets and exposure index are byte-identical to v4. Original unused holdout provenance and disjointness verified.',
        'DEV-03': 'Independent simulated endpoint verified on v5 SDK fixtures with 1500 frozen state checks and 20 withheld events. Partial identification preserved.',
        'DEV-04': 'HOLD. Representative development basis for effect and safety thresholds is incomplete.',
        'DEV-05': 'HOLD. Actual v3 and v4 consumption, reservations and suspend-inclusive wall time deducted before v5 caps. Development variance and formal sample size remain open.',
        'DEV-06': 'HOLD. The continuation pins six slots, identical model and inputs, and suspend-inclusive deadlines. No formal protocol freeze.',
        'DEV-07': 'HOLD. v3 and v4 completed and interrupted slots preserved, with the remaining six locked for the user-authorized continuation. Actual continuation evidence pending.',
    }
    for row in g6['evidence_records']:
        cid = row['criterion_id']
        row.update(result='PASS' if cid in ('DEV-01','DEV-02','DEV-03') else 'HOLD',
                   assessed_at=now, reviewed_by='Codex v5 source, host assertion and raw evidence review',
                   notes=notes[cid], code_sha256=tests['source_sha256'])
        row['artifacts'].extend(evidence)
else:
    item = ref(seal)
    assert all(row['path'] != item['path'] for row in g6['development_evidence_bundles'])
    for row in g6['evidence_records']:
        row['artifacts'].append(item)
    g6['development_evidence_bundles'].append(dict(**item, members=read(seal)['file_count'],
        scope='v5 exact unstarted v4 continuation and verified host guard, engineering only, no inference'))
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write(f'\nG6 v5 准备证据已封存，{item["path"]}，SHA-256 `{item["sha256"]}`。\n')
registry['updated_at'] = now
p.write_text(json.dumps(registry, ensure_ascii=False, indent=2)+'\n')
print(json.dumps(dict(G6=g6['status'], plan=g6['pending_cloud_development']['plan_sha256'], sealed=seal.exists())))
