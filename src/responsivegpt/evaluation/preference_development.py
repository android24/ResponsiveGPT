"""G6 candidate metric calibration, separate from frozen P1/P2 feedback scores.

The hidden target defines a numeric target policy, not a learned profile or an
LLM self-rating. Score actual acceleration against its feasible action at the
same observed state. Necessary common-constraint braking is consequently not
charged as a preference error. This is a controlled target-policy endpoint;
it is not human satisfaction or general driving quality. Primary selection is
pending G6 review. Raw headway/jerk/speed and safety remain separate outputs.
"""
import math
from ..application.longitudinal_risk import controller, integrate, DT, margin, LongitudinalObservation
from ..domain.preference_state import PARAMETERS, number

VERSION = 'g6_feasible_target_action_error_candidate_v1'


class FeasibleTargetEvaluator:
    def __init__(self, targets):
        self.__targets = {}
        for user, values in targets.items():
            if (set(values) != set(PARAMETERS) or any(not number(v) or not PARAMETERS[k][0] <= v <= PARAMETERS[k][1]
                                                     for k, v in values.items())):
                raise ValueError('Invalid independent target')
            self.__targets[user] = dict(values)

    def score(self, user_id, outcomes, *, required_frames):
        if user_id not in self.__targets or type(required_frames) is not int or required_frames <= 0:
            raise ValueError('Explicit owned target and finite denominator required')
        errors = []; raw = []; unknown = []; forced = 0; infeasible = 0; collisions = 0
        violations = 0; margins = []; last_frame = None
        if len(outcomes) > required_frames:
            raise ValueError('Unexpected extra frames cannot be averaged into the endpoint')
        for index, row in enumerate(outcomes):
            try:
                obs = LongitudinalObservation.parse(row['observation'])
                out = row['outcome']; result = row['decision_result']
                if (obs.user_id != user_id or out['user_id'] != user_id or result['user_id'] != user_id
                        or out['observation'] != row['observation'] or obs.source_time_s != obs.source_frame / 5
                        or abs(out['outcome_time_s'] - (obs.source_frame + 1) / 5) > 1e-9
                        or last_frame is not None and obs.source_frame != last_frame + 1):
                    raise ValueError('Owner/clock/continuity mismatch')
                last_frame = obs.source_frame
                oracle = controller(row['observation'], self.__targets[user_id], bias=0.)
                # Unknown and empty feasible sets are not zero preference error.
                if row['risk']['validity'] != 'valid':
                    raise ValueError('Unknown numerical risk')
                collisions += bool(out['collision'])
                violations += result['compliance'] == 'violation'
                infeasible += oracle['risk']['feasibility'] != 'known_feasible'
                actual = out['actual_accel_mps2']
                action = out['executed_accel_mps2']
                if not number(actual) or not number(action) or not -8 - 1e-9 <= actual <= 2 + 1e-9:
                    raise ValueError('Invalid actual action')
                expected_actual = (integrate(obs.ego_speed_mps, action)[1] - obs.ego_speed_mps) / DT
                if abs(actual - expected_actual) > 1e-9:
                    raise ValueError('Actual action does not match execution')
                margins.append(margin(obs, action))
                state = out['after']; speed = state['ego_speed_mps']; gap = state['lead_x_m'] - state['ego_x_m']
                if any(not number(x) for x in (speed, gap, out['actual_jerk_mps3'])):
                    raise ValueError('Invalid behavior')
                raw.append((gap / speed if speed > 1 else None, speed, out['actual_jerk_mps3']))
                if oracle['risk']['feasibility'] != 'known_feasible':
                    raise ValueError('Empty common feasible set')
                forced += 'common_constraint_projection' in oracle['intervention_reasons']
                oracle_actual = (integrate(obs.ego_speed_mps, oracle['final_accel_mps2'])[1] - obs.ego_speed_mps) / DT
                # Fixed physical acceleration range is 10 m/s^2. This scale is
                # independent of both the learner and realized model outputs.
                errors.append(((actual - oracle_actual) / 10.) ** 2)
            except (KeyError, TypeError, ValueError) as exc:
                unknown.append(dict(index=index, reason=str(exc)))
        status = 'censored' if len(outcomes) != required_frames else 'unknown' if unknown else 'observed'
        mean = sum(errors) / len(errors) if errors else None
        headways = [x[0] for x in raw if x[0] is not None]
        return dict(metric_version=VERSION, status=status, value=mean if status == 'observed' else None,
            diagnostic_observed_mean=mean, valid_count=len(errors), total_count=required_frames,
            unknown_frames=unknown, necessary_projection_count=forced,
            behavior=dict(mean_headway_s=sum(headways) / len(headways) if headways else None,
                headway_valid_count=len(headways), mean_speed_mps=sum(x[1] for x in raw) / len(raw) if raw else None,
                rms_jerk_mps3=math.sqrt(sum(x[2] ** 2 for x in raw) / len(raw)) if raw else None),
            safety=dict(collision_frames=collisions, infeasible_frames=infeasible, violation_frames=violations,
                        minimum_model_margin_m=min(margins) if margins else None,
                        observed_frames=len(outcomes), declared_frames=required_frames),
            formal_primary_frozen=False)
