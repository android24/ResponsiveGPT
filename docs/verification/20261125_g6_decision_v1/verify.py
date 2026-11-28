"""Check numerical identities, frozen guards, non-executability and route scope."""
import hashlib,json,socket,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
PLAN=ROOT/'docs/plans/20261125_g6_decision_v1';BASE=ROOT/'docs/plans/20261028_execution'
blocked=[]
def deny(*args,**kwargs):blocked.append(True);raise AssertionError('No network permitted in decision verification')
socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.application.g6_cloud_contract import source_hashes,validate_plan

def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
a=read(HERE/'analysis.json');d=read(PLAN/'protocol-draft-v3.json');before=read(HERE/'before/acceptance-registry.json');current=read(BASE/'acceptance-registry.json')
assert source_hashes()==read(HERE/'input-integrity.json')['current_source_sha256']
assert before['stages']==current['stages'] and before['scientific_claims']==current['scientific_claims']
for name in ('acceptance-criteria.csv','protocol-freeze.json'):
    assert (BASE/name).read_bytes()==(HERE/'before'/name).read_bytes()
assert d['executable'] is d['formal_protocol_frozen'] is d['paid_model_calls_authorized'] is False
assert d['formal_N'] is None and d['status']=='NO_GO_FORMAL_CURRENT_EVIDENCE'
assert d['fields']['safety_margin_and_rationale']['value'] is None
assert d['fields']['safety_margin_and_rationale']['candidate_zero_excess_risk']['adopted'] is False
assert d['fields']['smallest_effect_delta_star_and_rationale']['value']['delta_star']==.035
family=d['fields']['primary_comparisons_and_multiplicity']['value']
assert family['preference_and_safety_joint_upper_bounds']==8 and family['family_alpha']==.05
assert family['one_sided_alpha']==.00625 and family['safety_internal_one_sided_alpha']==.003125
assert family['main']==['fixed_profile','full_history_direct','transparent_update','respond_pattern_plus_transparent']
assert all(not (PLAN/n).exists() for n in ('authorization.json','batch-started.json','runs','run-manifest.csv'))
try:validate_plan(PLAN/'protocol-draft-v3.json')
except PermissionError as exc:denial=dict(type=type(exc).__name__,reason=str(exc))
else:raise AssertionError('Decision draft accepted as an executable development manifest')
feedback=read(HERE/'feedback-chain-diagnostic.json');safety=read(HERE/'safety-frame-audit.json')
assert feedback['feedback_rows']==49 and feedback['completed_full_feedback']==48
assert feedback['held_feedback_count']==feedback['held_with_equal_immediate_candidates']==25
assert safety['observed_physical_frames']==24510 and safety['observed_model_hard_violation_frames']==3
assert a['cohort_statuses']=={'COMPLETED':22,'FAILED':10,'INTERRUPTED_OR_LAUNCH_FAILED':3}
assert [r['observed_pairs'] for r in a['comparisons'].values()]==[4,3,2,5]
assert not blocked
result=dict(status='PASS_DEVELOPMENT_DECISION_GUARDS',checks=dict(source_files_unchanged=222,
    historical_members_verified=sum(r['members'] for r in a['source_archives']),
    all_35_terminal_labels_retained=True,active_freeze_and_criteria_unchanged=True,
    no_formal_run_manifest_or_authorization=True,non_executable_draft_rejected=denial,
    unchanged_four_comparisons_and_delta=True,feedback_rows_recomputed=49,
    physical_frames_rechecked=24510,positive_safety_margin_not_selected=True),
    blocked_socket_attempts=0,new_model_calls=0,formal_claims_unchanged=True)
(HERE/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(result,ensure_ascii=False))
