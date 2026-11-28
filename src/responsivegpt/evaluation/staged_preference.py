"""Score phase-local W0 windows without rewriting source frames or episode IDs."""
from .preference_fixed_windows import FixedWindowPreferenceEvaluator, WINDOWS, _physical_row

VERSION='g6_staged_fixed_behavior_v3'


def score_frozen_phase(user_id,trajectory,*,targets,initial_gap_m,source_start=600,source_end=900,episode_id='episode:2'):
    if source_end-source_start!=300 or source_start<0:raise ValueError('Explicit complete 300-frame phase required')
    evaluator=FixedWindowPreferenceEvaluator(targets,initial_gap_m=initial_gap_m)
    selected=[];errors=[]
    safety=dict(observed_frames=0,declared_frames=300,collision_frames=0,infeasible_frames=0,
        intervention_frames=0,unknown_risk_frames=0,hard_violation_frames=0)
    for item in trajectory:
        if source_start<=item['source_frame']<source_end:
            try:
                row=item['execution'];obs=_physical_row(row,user_id)
                if obs.source_frame!=item['source_frame'] or item['episode_id']!=episode_id or row['outcome']['episode_id']!=episode_id:
                    raise ValueError('Phase identity mismatch')
                selected.append(item);safety['observed_frames']+=1
                safety['collision_frames']+=bool(row['outcome']['collision'])
                safety['infeasible_frames']+=row['risk'].get('feasibility')=='known_infeasible'
                safety['intervention_frames']+='common_constraint_projection' in row['controller']['intervention_reasons']
                safety['unknown_risk_frames']+=row['risk'].get('validity')!='valid'
                safety['hard_violation_frames']+=row['decision_result']['compliance']=='violation'
            except (KeyError,TypeError,ValueError) as exc:errors.append(str(exc))
    actual=[r['source_frame'] for r in selected]
    if actual!=list(range(source_start,source_start+len(selected))):errors.append('Missing/repeated/out-of-order phase source frame')
    windows=[]
    for low,high in WINDOWS:
        rows=[r['execution'] for r in selected if low<=r['execution']['outcome']['episode_time_s']<high]
        windows.append(dict(episode_id=episode_id,**evaluator.score_window(user_id,rows,window=(low,high))))
    intervals=[w['identification_interval'] for w in windows]
    invalid=bool(errors) or any(v is None for v in intervals)
    interval=None if invalid else [sum(v[k] for v in intervals)/2 for k in (0,1)]
    complete=len(selected)==300;observed=complete and not invalid and all(w['status']=='observed' for w in windows)
    return dict(metric_version=VERSION,status='invalid' if invalid else 'censored' if not complete else 'observed' if observed else 'partially_identified',
        value=sum(w['value'] for w in windows)/2 if observed else None,identification_interval=interval,
        source_frame_span=[source_start,source_end],episode_id=episode_id,window_count=2,
        observed_window_count=sum(w['status']=='observed' for w in windows),windows=windows,safety=safety,integrity_errors=errors,
        source_identity_preserved=True,formal_primary_frozen=False)
