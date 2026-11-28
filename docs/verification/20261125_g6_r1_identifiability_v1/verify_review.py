"""Verify R1 evidence, case coverage, guarded handoff and reproducibility."""
import hashlib,json,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];BASE=ROOT/'docs/plans/20261028_execution';PLAN=ROOT/'docs/plans/20261125_g6_r1_identifiability_v1'
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.application.g6_cloud_contract import source_hashes
def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
old=sha(HERE/'r1-audit.json')
cmd=[sys.executable,str(HERE/'audit_r1.py')]
r=subprocess.run(cmd,capture_output=True,text=True)
(HERE/'audit-rerun.stdout.log').write_text(r.stdout);(HERE/'audit-rerun.stderr.log').write_text(r.stderr)
assert r.returncode==0,r.stderr
assert sha(HERE/'r1-audit.json')==old,'Analysis recomputation must be deterministic'
a=read(HERE/'r1-audit.json');cases=read(PLAN/'fixed-counterexamples.json');criteria=read(PLAN/'acceptance-design.json');decision=read(PLAN/'r1-decision.json')
assert source_hashes()==a['source_sha256']
assert len(a['rows'])==49 and len(cases['cases'])==4 and len(criteria['protections'])==12
assert sum(a['held_categories'].values())==25
held=[r for r in a['rows'] if r['reason']=='held_uninformative']
assert sum(r['observed_path_has_contrast_at_least_001'] for r in held)==4
assert sum(not r['observed_path_has_contrast_at_least_001'] for r in held)==21
assert all(r['closed_window_frame_count']==15 and r['observed_window_profile_versions']==[r['source_profile_version']] for r in a['rows'])
assert sum(g['feedback_count'] for g in a['pending_groups'])==9 and all(g['distinct_contexts']==1 for g in a['pending_groups'])
for case in cases['cases']:
    cat=case['representative']['category'];expected=min((r for r in held if r['category']==cat),key=lambda r:(r['slot_id'],r['feedback_id']))
    assert case['representative']==expected
assert not criteria['window_gate_adopted'] and not criteria['implementation_authorized_by_this_file'] and not criteria['model_calls_authorized']
assert decision['new_model_calls']==decision['new_simulator_rollouts']==0 and decision['no_new_method_or_controller_implemented']
before=read(HERE/'before/acceptance-registry.json');current=read(BASE/'acceptance-registry.json')
assert before['stages']==current['stages'] and before['scientific_claims']==current['scientific_claims']
for name in ('acceptance-criteria.csv','protocol-freeze.json'):
    assert (BASE/name).read_bytes()==(HERE/'before'/name).read_bytes()
assert not any((PLAN/n).exists() for n in ('authorization.json','batch-started.json','runs','run-manifest.csv'))
result=dict(status='PASS_R1_REVIEW_NOT_NEW_METHOD_ACCEPTANCE',source_files_unchanged=len(a['source_sha256']),
    reproduced_sha256=old,case_categories=4,protected_conditions=12,feedback_rows=49,recorded_window_frames=735,
    original_closed_windows=49,new_trajectories=0,held_positive_window_support=4,held_zero_window_support=21,
    pending_single_context_feedback=9,production_changes=0,new_model_calls=0,formal_freeze_unchanged=True,
    corrected_failed_initial_assumption_retained=(HERE/'audit-r1-first-attempt.py').exists())
(HERE/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result))
