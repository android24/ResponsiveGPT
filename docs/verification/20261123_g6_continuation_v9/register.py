"""Requalify engineering evidence and record a bounded, unapproved continuation."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT/'docs/plans/20261028_execution'
DRAFT = ROOT/'docs/plans/20261123_g6_continuation_v9'

def read(path):
    return json.loads(path.read_text())

def ref(path):
    return dict(path=str(path.relative_to(ROOT)), sha256=hashlib.sha256(path.read_bytes()).hexdigest())

registry_path = BASE/'acceptance-registry.json'
registry = read(registry_path)
before = read(HERE/'before/acceptance-registry.json')
assert registry['stages'][:6] == before['stages'][:6]
assert registry['stages'][7:] == before['stages'][7:]
assert registry['scientific_claims'] == before['scientific_claims']
for name in ('acceptance-criteria.csv', 'protocol-freeze.json'):
    assert (BASE/name).read_bytes() == (HERE/'before'/name).read_bytes()
g6 = registry['stages'][6]
assert g6['status'] == 'IN_PROGRESS'
seal = HERE/'manifest.json'
if not seal.exists():
    test = read(HERE/'offline-final/result.json')
    raw = read(HERE/'raw-content-review.json')
    compatibility = read(HERE/'compatibility-review.json')
    review = read(HERE/'plan-review.json')
    assert test['success'] and test['run'] == 621 and test['blocked_socket_attempts'] == 0
    assert raw['reintegrated_frames'] == 4500 and raw['withheld_frozen_feedback'] == 20
    assert len(compatibility['fixtures']) == 5 and review['slots'] == 28
    previous = g6['pending_cloud_development']
    assert previous['status'] == 'EXECUTED_V8_HOST_POWER_STOP'
    g6['cloud_development_history'].append(deepcopy(previous))
    g6['pending_cloud_development'] = dict(
        status='PREPARED_PENDING_EXPLICIT_USER_APPROVAL', plan_path=str((DRAFT/'development-plan.json').relative_to(ROOT)),
        plan_sha256=review['plan_sha256'], model='gpt-5.2', slots=28, independent_units=7,
        new_units=0, formal_N=None, real_model_calls=0, budget=review['budgets'],
        cumulative_upper_bounds=review['cumulative_upper_bounds'],
        prior_evidence_manifest=previous['live_evidence_manifest'],
        preparation_manifest=ref(DRAFT/'preparation-manifest.json'),
        authorization_scope='New single-use v9 plan after confirmed physical power interruption; exact never-started inventory only. '
                            'Prior spent+new caps remain within original v7 envelope.')
    artifacts = [ref(HERE/name) for name in ('README.md', 'offline-final/result.json', 'offline-attempt1-review.json',
        'raw-content-review.json', 'compatibility-review.json',
        'plan-review.json', 'source-bridge.json', 'actual-power-check.json', 'commands.jsonl')]
    artifacts += [ref(DRAFT/'preparation-manifest.json')]
    notes = {
        'DEV-01': 'Engineering requalified: 621 offline tests; five common-wire SDK fixtures, 4500 re-integrated frames and unchanged v7 numeric trajectories. G6-only exact unstarted-inventory selection and cleanup PID/errno diagnostics added. Existing AC/20% power guard retained.',
        'DEV-02': 'Original seven v7 targets, 21 context groups and all split/evaluation/exposure bytes retained. Exact 28 never-started slots only; original 256 candidate pool remains unused. Original three failed/interrupted slots retained.',
        'DEV-03': 'Metric and phase clocks unchanged; 1500 frozen-state checks, 20 withheld feedback items and all raw fixture responses reviewed. Missing units remain in original seven-unit denominator.',
        'DEV-04': 'HOLD. Existing candidate effect 0.035 and sourced safety applicability retained; transferable positive simulator event-risk margin remains unselected.',
        'DEV-05': 'HOLD. Actual v7 coverage 1/1/0/1 cannot estimate between-unit SD. v9 exact unstarted continuation prepared; 6/6/6/7 prospective pair coverage is conditional on complete observed results, not an achieved result. Formal N remains open.',
        'DEV-06': 'HOLD. New 28-slot single-use draft reviewed; prior spent+new ceilings fit original v7 budget. Formal split, safety criterion, N and freeze remain open.',
        'DEV-07': 'Engineering requalified: original actual v7/v8 failures sealed; current G6 power protection and cleanup diagnostic counterexamples and deterministic five-arm SDK trace bridge reviewed. New paid continuation not yet authorized or started.'}
    now = datetime.now(timezone(timedelta(hours=8))).isoformat()
    for row in g6['evidence_records']:
        cid = row['criterion_id']
        row.update(result='PASS' if cid in ('DEV-01', 'DEV-02', 'DEV-03', 'DEV-07') else 'HOLD',
                   assessed_at=now, reviewed_by='Codex v9 sealed-inventory, host-power and raw-SDK requalification',
                   notes=notes[cid], code_sha256=test['source_sha256'])
        row['artifacts'].extend(artifacts)
else:
    item = ref(seal)
    assert not any(row['path'] == item['path'] for row in g6['development_evidence_bundles'])
    g6['development_evidence_bundles'].append(dict(**item, members=read(seal)['file_count'],
        scope='G6 cleanup diagnostics and exact 28 never-started v8 slots, pending explicit approval'))
    for row in g6['evidence_records']:
        row['artifacts'].append(item)
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write(f'\nv9 续批准备证据封存：{item["path"]}，SHA-256 `{item["sha256"]}`。\n')
registry['updated_at'] = datetime.now(timezone(timedelta(hours=8))).isoformat()
registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2)+'\n')
print(json.dumps(dict(G6=g6['status'], pending=g6['pending_cloud_development']['status'], sealed=seal.exists())))
