"""Independent numeric fixtures for all three target dimensions and hard braking."""
import json
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/'src'))
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.domain.preference_state import PARAMETERS
from responsivegpt.evaluation.preference_development import FeasibleTargetEvaluator
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv

values = {k: p[2] for k, p in PARAMETERS.items()}
rows = []
for name, initial, change in [
    ('following', (20.,20.,42.), {'following_margin_s':3.}),
    ('comfort', (15.,18.,60.), {'comfort_jerk_mps3':.5}),
    ('progress', (20.,20.,80.), {'progress_speed_mps':25.}),
    ('necessary_braking', (20.,20.,18.), {'comfort_jerk_mps3':.5}),
]:
    env = LongitudinalEnv(user_id='calibration', episode_id=name, program='constant',
        initial=dict(ego_speed_mps=initial[0],lead_speed_mps=initial[1],gap_m=initial[2],previous_accel_mps2=0.))
    observation = env.observation(); action = controller(observation, values)
    row = dict(observation=observation, risk=action['risk'], outcome=env.step(action['final_accel_mps2']),
        decision_result=dict(user_id='calibration', compliance='compliant'))
    target = dict(values, **change)
    first = FeasibleTargetEvaluator({'calibration': values}).score('calibration', [row], required_frames=1)
    second = FeasibleTargetEvaluator({'calibration': target}).score('calibration', [row], required_frames=1)
    raw = ControlledEvaluator({'calibration': target}).score('calibration', [row], required_frames=1)
    assert first['status'] == second['status'] == 'observed'
    assert abs(first['value']) < 1e-20
    if name == 'necessary_braking':
        assert abs(second['value']) < 1e-20 and second['necessary_projection_count'] == 1
        assert raw['losses']['comfort_jerk_mps3'] > 0
    else:
        assert second['value'] > first['value']
    rows.append(dict(name=name, executed=row, first_target=values, second_target=target,
                     first=first, second=second, legacy_behavior_score=raw))
result = dict(result='PASS_CANDIDATE_CALIBRATION', cases=rows, primary_endpoint_frozen=False,
    limitation='Numeric target-policy oracle uses the common frozen controller at observed states. '
        'It is distinct from direct desired-headway/jerk/speed error and cannot silently replace that estimand. '
        'Empty feasible sets stay unknown; six real development slots demonstrate the remaining missingness issue.')
(HERE/'metric-calibration.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print({'result':result['result'],'cases':len(rows),'formal_primary_frozen':False})
