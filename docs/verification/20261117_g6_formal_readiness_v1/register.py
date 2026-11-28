"""Register substantive DEV-04/05/06 work without promoting HOLD criteria."""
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
stage = registry['stages'][6]
assert stage['status']=='IN_PROGRESS'
assert stage['pending_cloud_development']==before['stages'][6]['pending_cloud_development']
notes = {
    'DEV-04':'HOLD. W0 dead-zone-derived candidate effect 0.035 and candidate paired four-control joint family reviewed. Safety margin remains a task-level decision; 256-unit 1.963% zero-event conservative bound measured as a planning calculation.',
    'DEV-05':'HOLD. Paired precision, exact safety, missingness and resource sensitivity calculated from sealed v3-v6 evidence. Zero representative same-revision five-arm units; formal N and authorized formal resources remain open.',
    'DEV-06':'HOLD. Candidate pool 259 hashes and current target/context disjointness verified. Versioned blocked formal draft covers 24 fields and empty run manifest template. Needs justified final design, formal entry and frozen artifacts.',
}
selected = [row for row in stage['evidence_records'] if row['criterion_id'] in notes]
assert len(selected)==3 and all(row['result']=='HOLD' for row in selected)
now = datetime.now(timezone(timedelta(hours=8))).isoformat()
manifest = HERE/'manifest.json'
if not manifest.exists():
    analysis = read(HERE/'design-assessment.json')
    draft = read(HERE/'protocol-draft.json')
    check = read(HERE/'draft-verification.json')
    assert analysis['dev04']['delta_star_candidate']==.035 and analysis['dev04']['safety_margin'] is None
    assert draft['formal_N'] is None and draft['formal_protocol_frozen'] is False
    assert check['status']=='PASS_DRAFT_INTEGRITY' and check['zero_cost_model_calls']==0
    common = [ref(HERE/name) for name in ('README.md','design-assessment.json','protocol-draft.json',
                                          'holdout-integrity.json','draft-verification.json','commands.jsonl')]
    for row in selected:
        row.update(notes=notes[row['criterion_id']],assessed_at=now,
                   reviewed_by='Codex read-only real development, design assumptions and candidate pool review')
        row['artifacts'].extend(common)
else:
    item = ref(manifest)
    assert all(row['path']!=item['path'] for row in stage['development_evidence_bundles'])
    stage['development_evidence_bundles'].append(dict(**item,members=read(manifest)['file_count'],
        scope='DEV-04 to DEV-06 design, budget sensitivity and blocked formal draft'))
    for row in selected:
        row['artifacts'].append(item)
    with (BASE/'execution-log.md').open('a') as log:
        log.write(f'\nG6 DEV-04 至 DEV-06 准备证据已封存，{item["path"]}，SHA-256 `{item["sha256"]}`。\n')
registry['updated_at']=now
path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(G6=stage['status'],criteria={r['criterion_id']:r['result'] for r in selected},sealed=manifest.exists())))
