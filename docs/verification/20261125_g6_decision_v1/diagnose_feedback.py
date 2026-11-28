"""Audit original feedback/decision pairs; no counterfactual trajectory or new API call."""
from collections import Counter,defaultdict
from contextlib import closing
import json,math,sqlite3,sys
from pathlib import Path

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.application.longitudinal_risk import local_contrasts,controller

analysis=json.loads((HERE/'analysis.json').read_text())
rows=[];by_dimension=defaultdict(Counter);completed=Counter();records_by_unit=[]
for record in analysis['outcomes']:
    if record['arm']!='full':continue
    root=ROOT/record['raw_run'];dbpath=root/'preferences.sqlite'
    if not dbpath.exists():continue
    wal=dbpath.with_name(dbpath.name+'-wal')
    if wal.exists() and wal.stat().st_size:
        archive=root.parents[2];dbpath=archive/'replayed-sqlite'/dbpath.relative_to(archive/'raw')
        assert dbpath.exists()
    per_unit=Counter()
    with closing(sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.row_factory=sqlite3.Row
        decisions={r['decision_id']:json.loads(r['body']) for r in db.execute('SELECT decision_id,body FROM decisions')}
        for r in db.execute('SELECT feedback_id,body,status,reason,consumed_version,validated_version FROM feedback ORDER BY rowid'):
            feedback=json.loads(r['body']);dimension=feedback['dimension'];decision=decisions[feedback['target_decision_id']]
            obs=decision['longitudinal_observation'];values=decision['snapshot']['values'];bias=decision['controller_bias']
            fresh=local_contrasts(obs,values,bias=bias);stored=decision['local_contrasts_mps2']
            for k,value in fresh.items():
                assert (value is None and stored[k] is None) or math.isclose(value,stored[k],rel_tol=1e-12,abs_tol=1e-12)
            contrast=stored[dimension];reason=r['reason'];status=r['status']
            if reason=='held_uninformative':assert contrast is None or contrast<.01
            if status in ('committed','pending'):
                assert feedback['kind']=='behavior_comparison' and contrast is not None and contrast>=.01
            key=status+':'+reason;per_unit[key]+=1;by_dimension[dimension][key]+=1
            if record['batch_status']=='COMPLETED':completed[key]+=1
            plus,minus=dict(values),dict(values)
            steps={'following_margin_s':.1,'comfort_jerk_mps3':.1,'progress_speed_mps':.5}
            plus[dimension]+=steps[dimension];minus[dimension]-=steps[dimension]
            # Diagnostic request contexts only; this does not evaluate a future rollout.
            a=controller(obs,plus,bias=bias);b=controller(obs,minus,bias=bias)
            rows.append(dict(unit_id=record['unit_id'],slot_id=record['slot_id'],batch_status=record['batch_status'],
                feedback_id=r['feedback_id'],target_decision_id=feedback['target_decision_id'],dimension=dimension,
                direction=feedback['direction'],status=status,reason=reason,stored_contrast_mps2=contrast,
                source_frame=obs['source_frame'],source_profile_version=decision['snapshot']['profile_version'],
                profile_values=values,controller_bias=bias,
                plus_policy=a['a_policy_mps2'],minus_policy=b['a_policy_mps2'],
                plus_candidate=a['candidate_accel_mps2'],minus_candidate=b['candidate_accel_mps2'],
                plus_final=a['final_accel_mps2'],minus_final=b['final_accel_mps2'],
                both_immediate_candidates_equal=math.isclose(a['candidate_accel_mps2'],b['candidate_accel_mps2'],abs_tol=1e-12),
                both_final_accels_equal=math.isclose(a['final_accel_mps2'],b['final_accel_mps2'],abs_tol=1e-12)))
    records_by_unit.append(dict(unit_id=record['unit_id'],batch_status=record['batch_status'],feedback_counts=dict(per_unit),
        freeze_profile=record['freeze_profile']))
complete=[r for r in records_by_unit if r['batch_status']=='COMPLETED']
assert len(complete)==6 and sum(completed.values())==48
no_update=sum(r['freeze_profile']['version']==0 for r in complete)
assert no_update==3
held=[r for r in rows if r['reason']=='held_uninformative']
out=dict(status='ORIGINAL_CONTEXT_RECOMPUTATION_MATCHED_STORED_GATES',feedback_rows=len(rows),
    completed_full_runs=6,completed_full_feedback=sum(completed.values()),completed_feedback_statuses=dict(completed),
    completed_no_persistent_update_runs=no_update,
    completed_following_margin_unchanged=sum(r['freeze_profile']['values']['following_margin_s']==2. for r in complete),
    completed_comfort_preference_unchanged=sum(r['freeze_profile']['values']['comfort_jerk_mps3']==1.5 for r in complete),
    by_dimension={d:dict(c) for d,c in by_dimension.items()},held_feedback_count=len(held),
    held_with_equal_immediate_candidates=sum(r['both_immediate_candidates_equal'] for r in held),
    held_with_equal_final_accels=sum(r['both_final_accels_equal'] for r in held),
    records_by_unit=records_by_unit,rows=rows,
    observation='Stored gate values agree with current unchanged implementation. Three of six complete Full runs never changed persistent preference; all six retained following margin 2.0 and comfort threshold 1.5.',
    hypothesis='Instantaneous action contrast and cross-context consensus may delay useful feedback integration relative to a multi-second behavior window. This is a method limitation hypothesis, not an identified causal effect or a demonstrated code defect.',
    claim_limits=['No threshold adjusted. No feedback reclassified. No hypothetical trajectory claimed as an observed action consequence.',
                  'Feedback count and commit count differ: multiple feedback IDs can contribute to one profile version.'],
    new_model_calls=0)
(HERE/'feedback-chain-diagnostic.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in out.items() if k not in ('records_by_unit','rows')},ensure_ascii=False))
