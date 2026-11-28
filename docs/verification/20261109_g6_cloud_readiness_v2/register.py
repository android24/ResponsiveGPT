"""Record requalification and link the sealed bundle when available."""
from copy import deepcopy
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT / 'docs/plans/20261028_execution'
DRAFT = ROOT / 'docs/plans/20261109_g6_cloud_development_v2'
REGISTRY = BASE / 'acceptance-registry.json'

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def artifact(path):
    return dict(path=str(path.relative_to(ROOT)), sha256=sha(path))

old = json.loads((HERE / 'before/acceptance-registry.json').read_text())
registry = json.loads(REGISTRY.read_text())
g6 = registry['stages'][6]
assert registry['stages'][:6] == old['stages'][:6]
assert registry['scientific_claims'] == old['scientific_claims']
for name in ('acceptance-criteria.csv', 'protocol-freeze.json'):
    assert sha(BASE / name) == sha(HERE / 'before' / name)

now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
sealed = HERE / 'manifest.json'
if sealed.exists():
    item = artifact(sealed)
    assert all(a['path'] != item['path'] for a in g6['development_evidence_bundles'])
    manifest = json.loads(sealed.read_text())
    for record in g6['evidence_records']:
        record['artifacts'].append(item)
    g6['development_evidence_bundles'].append(dict(**item, members=manifest['file_count'],
        scope='v2 startup readiness; 602 offline regressions, verified live loopback model metadata, exact pending draft, zero inference'))
else:
    tests = json.loads((HERE / 'offline-final/result.json').read_text())
    assert tests['success'] and tests['run'] == 602 and tests['real_network_calls'] == 0
    preflight = json.loads((HERE / 'local-preflight.json').read_text())
    assert preflight['local_embedding']['metadata_only'] and preflight['model_calls'] == 0
    assert preflight['plan_sha256'] == sha(DRAFT / 'development-plan.json')
    common = [artifact(HERE / n) for n in ('README.md', 'offline-final/result.json',
        'raw-content-review.json', 'plan-content-review.json', 'local-preflight.json',
        'unapproved-v2-denied.json', 'superseded-v1-denied.json')]
    common.append(artifact(DRAFT / 'preparation-manifest.json'))
    notes = {
        'DEV-01': 'Scoped engineering requalification on v2 with identical five arms. 4500 frames physically reintegrated. Existing match graph and state transitions confirmed. Local embedding accounting and single-use launcher faults verified.',
        'DEV-02': 'Same two unused developer units and six contexts reissued only for the v2 launcher. Exact target and split hashes and no raw overlap checked against 591 declared inputs and the sealed candidate pool. The three prepared aliases refer to identical inputs.',
        'DEV-03': 'Original score recomputed on all five frozen fixtures. 1500 state checks and 20 withheld events, four observed and one partially identified. Raw values and intervals retained.',
        'DEV-04': 'HOLD: formal scientific effect, safety margin and statistical thresholds still require real development evidence.',
        'DEV-05': 'HOLD: two-pilot service and token scenarios are recorded for the bounded 10-slot readiness batch. They do not establish population variance, formal sample size or actual bill.',
        'DEV-06': 'HOLD: v2 draft and live local embedding identity reviewed. Actual single-use batch approval is pending. Formal protocol remains unfrozen.',
        'DEV-07': 'HOLD: 602 offline checks and readiness defects verified. Real development run has not started. Known invalids, unknown paid usage and unstarted slots must remain visible.',
    }
    g6['evidence_records'] = deepcopy(old['stages'][6]['evidence_records'])
    for record in g6['evidence_records']:
        record.update(assessed_at=now, reviewed_by='Codex single-agent substantive readiness review',
                      notes=notes[record['criterion_id']], code_sha256=tests['source_sha256'])
        record['artifacts'].extend(common)
    pending = g6['pending_cloud_development']
    pending.update(plan_path=str((DRAFT/'development-plan.json').relative_to(ROOT)),
        plan_sha256=preflight['plan_sha256'], status='PREPARED_PENDING_EXPLICIT_USER_APPROVAL',
        preparation_manifest=artifact(DRAFT/'preparation-manifest.json'),
        superseded_plan=old['stages'][6]['pending_cloud_development']['plan_path'],
        local_preflight=artifact(HERE/'local-preflight.json'))
registry['updated_at'] = now
REGISTRY.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
if sealed.exists():
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write(f'\nG6 readiness v2 sealed: {item["path"]}, SHA-256 `{item["sha256"]}`, {manifest["file_count"]} members. The sealed registry snapshot precedes this pointer.\n')
print(json.dumps(dict(status='REGISTERED',G6=g6['status'],pending_plan=g6['pending_cloud_development']['plan_sha256'])))
