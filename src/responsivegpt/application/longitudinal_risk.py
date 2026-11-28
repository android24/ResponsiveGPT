"""Frozen W0 one-dimensional model. Checks only; no simulator or future reads.

These are model constraints, not a collision probability or a DRF/RSS guarantee.
The explicit observation port avoids guessing a following gap from map geometry.
"""
from dataclasses import dataclass, asdict, replace
from ..domain.preference_state import SCHEMA_VERSION, PARAMETERS, content_hash, number

MODEL_VERSION = 'longitudinal_braking_constraint_v1'
CONTROLLER_VERSION = 'longitudinal_controller_w0_v1'
DT = .2
TOL = 1e-6


@dataclass(frozen=True)
class LongitudinalObservation:
    user_id: str
    source_frame: int
    source_time_s: float
    gap_m: float
    ego_speed_mps: float
    lead_speed_mps: float
    previous_accel_mps2: float

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) != set(cls.__dataclass_fields__):
            raise ValueError('Explicit current longitudinal observation fields required')
        if not isinstance(value['user_id'], str) or not value['user_id']:
            raise ValueError('Invalid observation user')
        if type(value['source_frame']) is not int or value['source_frame'] < 0:
            raise ValueError('Invalid source frame')
        if any(not number(value[k]) for k in set(value)-{'user_id','source_frame'}):
            raise ValueError('Nonfinite or missing observation')
        if (value['source_time_s'] < 0 or not 0 <= value['ego_speed_mps'] <= 30
                or not 0 <= value['lead_speed_mps'] <= 30
                or not -8 <= value['previous_accel_mps2'] <= 2):
            raise ValueError('Observation outside declared model domain')
        return cls(**value)

    def to_dict(self):
        return asdict(self)


def integrate(v, a):
    if a < 0 and v + a * DT < 0:
        return v*v/(-2*a), 0.0
    return v*DT + .5*a*DT*DT, v+a*DT


def margin(obs, a):
    de, ve = integrate(obs.ego_speed_mps, a)
    dl, vl = integrate(obs.lead_speed_mps, -8)
    gap = obs.gap_m + dl - de
    return min(gap-2, gap-2-.8*ve, gap-2-max(0, (ve*ve-vl*vl)/16))


def risk_context(observation, *, user_id, source_frame, now_s):
    result = dict(schema_version=SCHEMA_VERSION, user_id=user_id, source_frame=source_frame,
                  model_version=MODEL_VERSION, risk_level='unknown', shortfall=None,
                  feasibility='unknown', feasible_accel_interval=None, validity='unknown', reasons=[])
    try:
        obs = LongitudinalObservation.parse(observation)
        if obs.user_id != user_id or obs.source_frame != source_frame:
            raise ValueError('wrong_user_or_frame')
        if not number(now_s) or not 0 <= now_s-obs.source_time_s <= DT+1e-12:
            raise ValueError('stale_or_future_observation')
    except (TypeError, ValueError) as exc:
        result['reasons'] = [str(exc)]
        return result
    previous = obs.previous_accel_mps2
    lo = max(-8., previous-8*DT)
    hi = min(2., previous+8*DT, (30-obs.ego_speed_mps)/DT)
    # Both commanded and actual discrete acceleration must obey hard jerk.
    actual_lo = (integrate(obs.ego_speed_mps, lo)[1]-obs.ego_speed_mps)/DT
    interval = None
    if lo <= hi and actual_lo <= previous+8*DT+1e-12 and margin(obs, lo) >= -TOL:
        if margin(obs, hi) < -TOL:
            upper = hi
            # Every gap constraint is nonincreasing in commanded acceleration;
            # no discretization/grid is used to declare the continuous set empty.
            for _ in range(80):
                mid = (lo+upper)/2
                if margin(obs, mid) >= -TOL:
                    lo = mid
                else:
                    upper = mid
            hi = lo
        interval = [max(-8., previous-8*DT), hi]
    required = 2+max(0, (obs.ego_speed_mps**2-obs.lead_speed_mps**2)/16)
    result.update(shortfall=max(0, required-obs.gap_m)/max(required, 2), validity='valid',
                  feasibility='known_feasible' if interval else 'known_infeasible',
                  feasible_accel_interval=interval,
                  risk_level='high' if obs.gap_m < required or interval is None else 'low',
                  reasons=['monotone_interval_endpoints_verified'] if interval else ['empty_common_constraint_set'])
    return result


def controller(observation, values, *, bias=0.):
    obs = LongitudinalObservation.parse(observation)
    if not number(bias) or not -1 <= bias <= 1 or set(values) != set(PARAMETERS):
        raise ValueError('Invalid controller proposal/preferences')
    for key, value in values.items():
        low, high, _, _ = PARAMETERS[key]
        if not number(value) or not low <= value <= high:
            raise ValueError('Preference out of bounds')
    a_policy = .4*(values['progress_speed_mps']-obs.ego_speed_mps) + .2*min(
        0, obs.gap_m-2-obs.ego_speed_mps*values['following_margin_s'])
    clipped = min(2., max(-3., a_policy+bias))
    comfort = values['comfort_jerk_mps3']*DT
    candidate = min(obs.previous_accel_mps2+comfort, max(obs.previous_accel_mps2-comfort, clipped))
    risk = risk_context(observation, user_id=obs.user_id, source_frame=obs.source_frame, now_s=obs.source_time_s)
    interval = risk['feasible_accel_interval']
    reasons = []
    if interval is None:
        final = max(-8., obs.previous_accel_mps2-8*DT)
        status = 'best_effort_infeasible'
        reasons.append('empty_common_constraint_set')
    else:
        final = max(interval[0], min(interval[1], candidate))
        status = 'candidate_only'
        if abs(final-candidate) > 1e-12:
            reasons.append('common_constraint_projection')
            if abs(final-obs.previous_accel_mps2) > comfort+1e-12:
                reasons.append('comfort_override')
            if risk['risk_level'] != 'high':
                risk['risk_level'] = 'medium'
    return dict(controller_version=CONTROLLER_VERSION, risk=risk, bias_mps2=bias,
                a_policy_mps2=a_policy, candidate_accel_mps2=candidate, final_accel_mps2=final,
                execution_status=status, intervention_reasons=reasons)


def local_contrasts(observation, values, *, bias=0.):
    """Same observation/bias/common checker; never roll out future behavior."""
    contrasts = {}
    for dimension, (low, high, _, step) in PARAMETERS.items():
        plus, minus = dict(values), dict(values)
        plus[dimension] = min(high, plus[dimension]+step)
        minus[dimension] = max(low, minus[dimension]-step)
        a = controller(observation, plus, bias=bias)
        b = controller(observation, minus, bias=bias)
        contrasts[dimension] = (abs(a['final_accel_mps2']-b['final_accel_mps2'])
            if a['risk']['feasibility'] == b['risk']['feasibility'] == 'known_feasible' else None)
    return contrasts


def context_group_id(program, initial_state):
    """Only effective environment program and initial state define independence."""
    if program not in ('constant', 'brake_recover', 'pulse'):
        raise ValueError('Unknown frozen environment program')
    fields = {'ego_speed_mps', 'lead_speed_mps', 'gap_m', 'previous_accel_mps2'}
    if not isinstance(initial_state, dict) or set(initial_state) != fields:
        raise ValueError('Environment initial state required; no seed/user/episode aliases')
    LongitudinalObservation.parse(dict(initial_state, user_id='context', source_frame=0, source_time_s=0.))
    return content_hash({'program':program, 'initial_state':initial_state})
