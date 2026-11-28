"""R1: audit recorded contexts and closed windows, without rolling out a new action."""
from collections import Counter,defaultdict
from contextlib import closing
import hashlib,json,math,socket,sqlite3,sys
from pathlib import Path

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
PREVIOUS=ROOT/'docs/verification/20261125_g6_decision_v1'
socket_attempts=[]
def deny(*args,**kwargs):socket_attempts.append(True);raise AssertionError('R1 has no network access')
socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.application.longitudinal_risk import controller,local_contrasts
from responsivegpt.application.g6_cloud_contract import source_hashes
from responsivegpt.domain.preference_state import PARAMETERS
from responsivegpt.infrastructure.execution_store import unpack_body

def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def equal(a,b):return math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-12)
def ref(p):return dict(path=str(p.relative_to(ROOT)),sha256=sha(p))
def db_path(run,name):
    path=run/name;wal=path.with_name(path.name+'-wal')
    if wal.exists() and wal.stat().st_size:
        archive=run.parents[2];path=archive/'replayed-sqlite'/path.relative_to(archive/'raw');assert path.exists()
    return path
def db_read(path):return closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True))

assert sha(PREVIOUS/'manifest.json')=='9f1a59a48a46081218c088630c876a8b396cc72598d9291fbf106a1501d5c400'
manifest=read(PREVIOUS/'manifest.json')
for name,digest in manifest['files'].items():assert sha(PREVIOUS/name)==digest
old=read(PREVIOUS/'analysis.json');old_feedback=read(PREVIOUS/'feedback-chain-diagnostic.json')
assert source_hashes()==read(PREVIOUS/'input-integrity.json')['current_source_sha256']
for archive in old['source_archives']:
    m=ROOT/archive['manifest']['path'];assert sha(m)==archive['manifest']['sha256']
    for name,digest in read(m)['files'].items():assert sha(m.parent/name)==digest
old_rows={(r['slot_id'],r['feedback_id']):r for r in old_feedback['rows']}
rows=[];pending_groups=[];category_count=Counter();window_count=Counter();input_databases=[]
for record in old['outcomes']:
    if record['arm']!='full':continue
    root=ROOT/record['raw_run'];pref=db_path(root,'preferences.sqlite');execution=db_path(root,'execution.sqlite')
    input_databases.extend([ref(pref),ref(execution)])
    with db_read(pref) as db:
        db.row_factory=sqlite3.Row
        decisions={r['decision_id']:json.loads(r['body']) for r in db.execute('SELECT decision_id,body FROM decisions')}
        feedback=list(db.execute('SELECT feedback_id,body,status,reason FROM feedback ORDER BY rowid'))
    with db_read(execution) as db:
        trace={f:unpack_body(body)['execution'] for f,body in db.execute("SELECT frame_id,body FROM phases WHERE phase='outcome'")}
    groups=defaultdict(list)
    for item in feedback:
        event=json.loads(item['body']);target=decisions[event['target_decision_id']]
        obs=target['longitudinal_observation'];values=target['snapshot']['values'];dimension=event['dimension'];bias=target['controller_bias']
        low,high,_,step=PARAMETERS[dimension]
        plus,minus=dict(values),dict(values);plus[dimension]=min(high,plus[dimension]+step);minus[dimension]=max(low,minus[dimension]-step)
        a,b=controller(obs,plus,bias=bias),controller(obs,minus,bias=bias)
        actual_contrast=abs(a['final_accel_mps2']-b['final_accel_mps2'])
        previous=old_rows[record['slot_id'],item['feedback_id']]
        assert equal(actual_contrast,previous['stored_contrast_mps2'])
        assert target['window_end_time_s']<=event['observed_at_time_s']<event['arrived_at_time_s']
        duration=target['window_end_time_s']-target['snapshot']['source_time_s'];assert equal(duration,3.)
        category='not_held_uninformative'
        if item['reason']=='held_uninformative':
            assert actual_contrast==0.
            if dimension=='following_margin_s':
                assert equal(a['a_policy_mps2'],b['a_policy_mps2'])
                assert obs['gap_m']-2-obs['ego_speed_mps']*plus[dimension]>=0
                assert obs['gap_m']-2-obs['ego_speed_mps']*minus[dimension]>=0
                category='headway_penalty_inactive'
            elif dimension=='progress_speed_mps':
                assert not equal(a['a_policy_mps2'],b['a_policy_mps2'])
                assert equal(a['candidate_accel_mps2'],b['candidate_accel_mps2'])
                if equal(max(-3.,min(2.,a['a_policy_mps2']+bias)),max(-3.,min(2.,b['a_policy_mps2']+bias))):
                    category='fixed_acceleration_cap_masks_progress'
                else:
                    category='comfort_rate_limit_masks_progress'
            elif dimension=='comfort_jerk_mps3':
                clipped=max(-3.,min(2.,a['a_policy_mps2']+bias))
                assert abs(clipped-obs['previous_accel_mps2'])<=min(plus[dimension],minus[dimension])*.2+1e-12
                category='comfort_limit_not_active'
            category_count[category]+=1
        start=obs['source_frame'];n=round(duration/.2);assert n==15
        frames=[trace.get(f) for f in range(start,start+n)]
        complete=all(x is not None for x in frames)
        assert complete,'Delivered feedback requires its already-closed physical window'
        sensitivity=[];versions=set()
        for offset,ex in enumerate(frames):
            assert ex['observation']['source_frame']==start+offset
            assert ex['outcome']['outcome_time_s']<=target['window_end_time_s']+1e-9
            versions.add(ex['effective_snapshot']['profile_version'])
            c=local_contrasts(ex['observation'],values,bias=ex['controller']['bias_mps2'])[dimension]
            sensitivity.append(c)
        max_contrast=max(c for c in sensitivity if c is not None) if any(c is not None for c in sensitivity) else None
        positive_window=any(c is not None and c>=.01 for c in sensitivity)
        if item['reason']=='held_uninformative':window_count[category+':'+str(positive_window)]+=1
        row=dict(unit_id=record['unit_id'],slot_id=record['slot_id'],feedback_id=item['feedback_id'],batch_status=record['batch_status'],
            dimension=dimension,direction=event['direction'],status=item['status'],reason=item['reason'],category=category,
            source_frame=start,window_end_time_s=target['window_end_time_s'],feedback_arrival_time_s=event['arrived_at_time_s'],
            original_observation=obs,source_values=values,source_bias=bias,source_profile_version=target['snapshot']['profile_version'],
            source_context_group=target['snapshot']['context_group_id'],plus_policy=a['a_policy_mps2'],minus_policy=b['a_policy_mps2'],
            plus_clipped=max(-3.,min(2.,a['a_policy_mps2']+bias)),minus_clipped=max(-3.,min(2.,b['a_policy_mps2']+bias)),
            plus_candidate=a['candidate_accel_mps2'],minus_candidate=b['candidate_accel_mps2'],source_contrast=actual_contrast,
            observed_window_profile_versions=sorted(versions),closed_window_frame_count=len(frames),
            observed_path_sensitivity_mps2=sensitivity,observed_path_max_contrast=max_contrast,
            observed_path_has_contrast_at_least_001=positive_window,
            observation_is_not_counterfactual_rollout=True)
        rows.append(row)
        if item['status']=='pending':groups[dimension].append(row)
    for dimension,items in groups.items():
        context_ids={r['source_context_group'] for r in items};decisions_count=len({r['source_frame'] for r in items})
        assert len(context_ids)==1
        pending_groups.append(dict(unit_id=record['unit_id'],dimension=dimension,feedback_count=len(items),
            distinct_contexts=len(context_ids),distinct_decisions=decisions_count,
            source_versions=sorted({r['source_profile_version'] for r in items}),
            rule_block='insufficient_independent_contexts',would_be_blocked_even_if_model_proposed_update=True))
assert len(rows)==49 and sum(category_count.values())==25
assert dict(category_count)=={'headway_penalty_inactive':20,'comfort_rate_limit_masks_progress':3,'fixed_acceleration_cap_masks_progress':1,'comfort_limit_not_active':1}
assert sum(g['feedback_count'] for g in pending_groups)==9
assert not socket_attempts
report=dict(status='R1_RECORDED_CONTEXT_APPLICABILITY_REVIEW_COMPLETE',method_revision_implemented=False,
    prior_evidence_manifest=ref(PREVIOUS/'manifest.json'),source_sha256=source_hashes(),input_databases=input_databases,
    feedback_rows=len(rows),held_zero_contrast=25,held_categories=dict(category_count),
    closed_window_diagnostics=dict(window_count),pending_feedback=9,pending_groups=pending_groups,rows=rows,
    boundaries=['Recorded-state window sensitivity is a post-window support diagnostic, not an alternative action rollout or an outcome prediction.',
                'A zero source contrast cannot be fixed by changing .01 to any strictly positive lower threshold.',
                'P1 behavior signs refer to observed behavior versus a hidden target, not direct equality between control parameters and behavior targets.',
                'No existing feedback is relabeled P2/explicit_preference; no pending/held state is modified.'],
    new_model_calls=0,new_simulator_rollouts=0,production_source_changes=0,blocked_socket_attempts=0)
(HERE/'r1-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:report[k] for k in ['status','feedback_rows','held_categories','closed_window_diagnostics','pending_feedback','new_model_calls','new_simulator_rollouts','production_source_changes']},ensure_ascii=False))
