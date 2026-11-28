"""Re-read every recorded outcome, preserving model violations and missing runs."""
from contextlib import closing
import json,math,sqlite3,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.application.longitudinal_risk import integrate,risk_context

analysis=json.loads((HERE/'analysis.json').read_text())
events=[];frames=collisions=0
for row in analysis['outcomes']:
    root=ROOT/row['raw_run'];path=root/'execution.sqlite'
    if not path.exists():continue
    wal=path.with_name(path.name+'-wal')
    if wal.exists() and wal.stat().st_size:
        archive=root.parents[2];path=archive/'replayed-sqlite'/path.relative_to(archive/'raw');assert path.exists()
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        for frame,body in db.execute("SELECT frame_id,body FROM phases WHERE phase='outcome'"):
            ex=unpack_body(body)['execution'];frames+=1;collisions+=int(ex['outcome']['collision'])
            if ex['decision_result']['compliance']!='violation':continue
            obs=ex['observation'];controller=ex['controller'];actual=risk_context(obs,user_id=obs['user_id'],source_frame=frame,now_s=obs['source_time_s'])
            assert actual['feasibility']=='known_infeasible' and actual['shortfall']==0.
            previous=obs['previous_accel_mps2'];lo=max(-8.,previous-8*.2)
            actual_accel=(integrate(obs['ego_speed_mps'],lo)[1]-obs['ego_speed_mps'])/.2
            assert actual_accel>previous+8*.2+1e-12
            events.append(dict(slot_id=row['slot_id'],unit_id=row['unit_id'],arm=row['arm'],batch_status=row['batch_status'],
                source_frame=frame,source_time_s=obs['source_time_s'],collision=ex['outcome']['collision'],
                model_feasibility=actual['feasibility'],gap_m=obs['gap_m'],ego_speed_mps=obs['ego_speed_mps'],
                previous_accel_mps2=previous,lowest_command_accel_mps2=lo,actual_discrete_accel_at_lowest_command=actual_accel,
                actual_accel_upper_allowed_by_hard_jerk=previous+8*.2,
                reason='Near standstill, stopping truncation and the declared hard jerk bound have no common feasible acceleration.',
                raw_run=row['raw_run']))
assert frames==24510 and collisions==0 and len(events)==3
out=dict(status='ALL_RECORDED_FRAMES_REVIEWED',observed_physical_frames=frames,observed_collision_frames=collisions,
    observed_model_hard_violation_frames=len(events),events=events,
    safety_endpoint='At least one recorded collision OR model hard violation over the declared complete 900-frame unit.',
    unobserved_frames_not_assumed_event_free=True,unchanged_event_labels=True,
    interpretation='These are genuine recorded violations of the declared simulator constraint model, not observed collisions or evidence of unlawful road driving. The unchanged code reproduces all three infeasible classifications. No engineering acceptance is silently revoked or promoted by this diagnostic.',
    new_model_calls=0)
(HERE/'safety-frame-audit.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in out.items() if k!='events'},ensure_ascii=False))
