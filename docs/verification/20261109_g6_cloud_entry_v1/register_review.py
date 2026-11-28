"""Register the current reviewed engineering scope, without a formal freeze."""
import copy,datetime,hashlib,json
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
PLAN=ROOT/'docs/plans/20261028_execution'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
registry=json.loads((PLAN/'acceptance-registry.json').read_text());g6=registry['stages'][6]
now=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
g6['evidence_history'].append(dict(superseded_at=now,reason='900-frame cloud entry prepared; current 600 regressions and substantive raw review; no paid authorization or formal freeze',evidence_records=copy.deepcopy(g6['evidence_records'])))
names=['README.md','offline-final/result.json','raw-content-review.json','preparation-content-review.json','source-boundary-review.json','immutable-inputs.json','experiment-integrity-check.md','reproducibility.md','result-tables.md','next-work.md','configuration-guide.md']
artifacts=[dict(path=str((HERE/n).relative_to(ROOT)),sha256=sha(HERE/n)) for n in names]
p=ROOT/'docs/plans/20261109_g6_cloud_development_v1/preparation-manifest.json'
artifacts.append(dict(path=str(p.relative_to(ROOT)),sha256=sha(p)))
notes={
 'DEV-01':'Prior five-arm fairness and stage evidence retained. Independent SDK entry uses the same frame/feedback/freeze/control permissions; original 279 files and old 300-frame pilot unchanged. Current 600 tests, 4500 actual fixture env.step frames, 2293 raw response hashes and 60 frozen full-history prompts with 8 original feedback items reviewed. Only external SDK/HTTP boundaries mocked; no real language-effect claim.',
 'DEV-02':'Unused 256-target/768-context pool and prefix rule unchanged, zero formal execution. New two-target/six-context developer draft disjoint from 557 local declared inputs including ignored files, six prepared fixture plans, historical calibration (15 targets/36 contexts), and unused pool. Early original raw fixture directories were not retained; explicitly reconstructed deterministic declared inputs match retained capsule context hashes, never replacement trajectories. Final fixture and cloud draft namespaces separated; 10 slots and pool capacity are not formal N.',
 'DEV-03':'Original W0 windows/formulas and source frames/episodes retained. 1500 frozen DB hashes and 20 withheld feedback verified. Four observed and one partially identified frozen fixture metrics: four necessary common-constraint intervention frames in neighbor window retain point value None and identification interval, no deletion or changed thresholds. Engineering completion is separate from identifiability or hidden parameter recovery.',
 'DEV-04':'HOLD: no real model calibration. Scientific delta, safety margin, CI and multiplicity still pending; fixture scores, feedback resolution and zero collisions are not their evidence.',
 'DEV-05':'HOLD: exact two-independent-unit/five-arm/10-slot draft, per slot 600 attempts/2000000 known+reserved tokens/1800 s, aggregate 6000/20000000/18000, serial. Ceilings are not a bill forecast, formal N or adequate population variance; real development, precision and sample-size calculations remain.',
 'DEV-06':'HOLD: separate 900-frame contract, single-use approval format, exact input/source/model/budget draft prepared. Unauthorized actual entry denied with no run creation. Original formal protocol bytes unchanged and false; formal N prefix, thresholds/statistics and full final run manifest still pending. No authorization borrowed from old pilot.',
 'DEV-07':'HOLD: 600 offline tests and 4500 SDK/HTTP fixture frames reviewed; actual owned process group watchdog preserves one synthetic unknown reservation of 12345 and stops remaining slots. Initial Python entry and three errors/one failed assertion, partial identification and all raw data retained. Real matched development not executed; mocks are not real model or scientific support.'
}
code=json.loads((HERE/'offline-final/result.json').read_text())['source_sha256']
for record in g6['evidence_records']:
    record.update(assessed_at=now,reviewed_by='Codex / single-agent substantive source and raw review; no independent human reviewer claim',notes=notes[record['criterion_id']],code_sha256=code)
    record['artifacts'].extend(artifacts)
    assert record['result']==('PASS' if record['criterion_id'] in ('DEV-01','DEV-02','DEV-03') else 'HOLD')
g6['pending_cloud_development']=dict(plan_path='docs/plans/20261109_g6_cloud_development_v1/development-plan.json',
    plan_sha256='3d48cf59eab352c8de94ee8a18ba6c61b9a1157b184e54a4b228156bac27d962',status='PREPARED_PENDING_EXPLICIT_USER_APPROVAL',
    model='gpt-5.2',independent_units=2,slots=10,formal_N=None,real_model_calls=0,
    budget=dict(max_attempts=6000,max_tokens=20000000,max_wall_time_s=18000),preparation_manifest=artifacts[-1])
registry['updated_at']=now
before=json.loads((HERE/'before/acceptance-registry.json').read_text())
assert registry['stages'][:6]==before['stages'][:6]
(PLAN/'acceptance-registry.json').write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print('Registered current G6 content; G0-G5 records unchanged, G6 IN_PROGRESS')
