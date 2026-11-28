"""G6 fixed W0 behavior windows, with explicit safety/missingness qualification.

The original physical behavior formula is unchanged. Constraint-limited windows
are not called preference failures and are not dropped: they retain an identified
interval and their place in every paired unit. All-frame safety remains separate.
The target-policy action error from development v1 remains a distinct diagnostic.
"""
import math
from ..domain.preference_state import number
from ..application.longitudinal_risk import DT, MODEL_VERSION, LongitudinalObservation, risk_context
from ..simulation.feedback_evaluator import ControlledEvaluator, VERSION as BEHAVIOR_VERSION

VERSION = 'g6_fixed_w0_behavior_windows_v2'
WINDOWS = ((3., 12.), (42., 57.))


def physical_loss_bound(target, initial_gap_m, window_end_s):
    """Declared physical bounds; neither realized actions nor learned profiles.

    Speeds are [0,30], observation headway requires v>1, commanded/previous
    accelerations are [-8,2]. Allow jerk 50, not just compliant jerk 8, so the
    missingness bound does not assume away a possible hard-jerk violation.
    """
    low_gap, high_gap = initial_gap_m-30*window_end_s, initial_gap_m+30*window_end_s
    h = max(abs(low_gap-target['following_margin_s']), abs(high_gap-target['following_margin_s']),
            target['following_margin_s'])/2.5
    j = max(0., 10/DT-target['comfort_jerk_mps3'])/2.5
    v = max(target['progress_speed_mps'], 30-target['progress_speed_mps'])/20.
    return (h+j+v)/3


def _physical_row(row, user_id):
    """Reject corrupt records rather than assigning them a finite scientific bound."""
    obs = LongitudinalObservation.parse(row['observation']); out = row['outcome']
    if (obs.user_id != user_id or out['user_id'] != user_id or out['observation'] != row['observation']
            or obs.source_time_s != obs.source_frame/5
            or not number(out['outcome_time_s']) or abs(out['outcome_time_s']-(obs.source_frame+1)/5)>1e-9
            or out['after']['local_frame'] != out['before']['local_frame']+1
            or not number(out['episode_time_s']) or abs(out['episode_time_s']-out['after']['local_frame']/5)>1e-9):
        raise ValueError('Behavior owner/clock mismatch')
    a, jerk = out['actual_accel_mps2'], out['actual_jerk_mps3']
    state = out['after']
    if (not number(a) or not -8-1e-9 <= a <= 2+1e-9 or not number(jerk) or abs(jerk)>50+1e-9
            or not number(state['ego_speed_mps']) or not 0 <= state['ego_speed_mps'] <= 30
            or not number(state['lead_x_m']) or not number(state['ego_x_m'])):
        raise ValueError('Outside declared physical domain')
    return obs


class FixedWindowPreferenceEvaluator:
    def __init__(self, targets, *, initial_gap_m):
        self.__behavior = ControlledEvaluator(targets)
        self.__targets = {user:dict(values) for user,values in targets.items()}
        if not number(initial_gap_m) or initial_gap_m <= 0:
            raise ValueError('Positive declared initial gap required')
        self.initial_gap_m = initial_gap_m

    def score_window(self, user_id, rows, *, window):
        if user_id not in self.__targets or tuple(window) not in WINDOWS:
            raise ValueError('Owned target and original W0 window required')
        low, high = window; required = round((high-low)*5)
        bound = physical_loss_bound(self.__targets[user_id], self.initial_gap_m, high)
        # Work on all expected frames, not a post-hoc selection of easy ones.
        reasons = []; integrity = []; forced = []; local_frames = []
        expected = list(range(round(low*5), round(high*5)))
        for index, row in enumerate(rows):
            try:
                obs = _physical_row(row, user_id); out = row['outcome']
                local_frames.append(out['after']['local_frame'])
                derived = risk_context(row['observation'], user_id=user_id, source_frame=obs.source_frame, now_s=obs.source_time_s)
                supplied = row['risk']
                if (supplied.get('validity') != 'valid' or supplied.get('user_id') != user_id
                        or supplied.get('source_frame') != obs.source_frame or supplied.get('model_version') != MODEL_VERSION):
                    reasons.append('unknown_or_foreign_risk')
                if derived['feasibility'] != 'known_feasible':
                    forced.append(index); reasons.append('empty_common_feasible_set')
                if 'common_constraint_projection' in row['controller']['intervention_reasons']:
                    forced.append(index); reasons.append('necessary_common_constraint_intervention')
                if out['collision']:
                    reasons.append('collision_in_preference_window')
            except (KeyError, TypeError, ValueError) as exc:
                integrity.append(dict(index=index, reason=str(exc)))
        if local_frames != expected:
            reasons.append('missing_repeated_or_out_of_order_window_frame')
        raw = self.__behavior.score(user_id, rows, required_frames=required)
        if raw['status'] != 'observed':
            reasons.append('raw_behavior_'+raw['status'])
        status = 'invalid' if integrity else 'censored' if len(rows)!=required else 'constraint_limited' if forced else 'unknown' if reasons else 'observed'
        value = raw['value'] if status == 'observed' else None
        if value is not None and not -1e-12 <= value <= bound+1e-9:
            integrity.append(dict(reason='physical_bound_inconsistent_with_observation')); status='invalid'; value=None
        interval = None if integrity else [value,value] if value is not None else [0.,bound]
        return dict(metric_version=VERSION, raw_metric_version=BEHAVIOR_VERSION, window_s=list(window),
            status=status, value=value, identification_interval=interval, physical_loss_upper_bound=bound,
            valid_count=raw['valid_count'], total_count=required, raw_behavior=raw,
            constraint_limited_frame_count=len(set(forced)), reasons=sorted(set(reasons)), integrity_errors=integrity)

    def score_run(self, user_id, trajectory, *, expected_frames=600, expected_episodes=2):
        if (type(expected_frames) is not int or expected_frames <= 0 or type(expected_episodes) is not int
                or expected_episodes <= 0 or user_id not in self.__targets):
            raise ValueError('Explicit finite unit/episode denominator required')
        grouped = {}; safety = dict(collision_frames=0, infeasible_frames=0, intervention_frames=0,
            unknown_risk_frames=0, hard_violation_frames=0, observed_frames=len(trajectory), declared_frames=expected_frames)
        integrity = []; source_frames = []
        for item in trajectory:
            try:
                row = item['execution']; obs = _physical_row(row,user_id)
                if item['source_frame'] != obs.source_frame or row['outcome']['episode_id'] != item['episode_id']:
                    raise ValueError('Trajectory source index mismatch')
                source_frames.append(obs.source_frame)
                grouped.setdefault(item['episode_id'],[]).append(row)
                out = row['outcome']; risk = row['risk']
                safety['collision_frames'] += bool(out['collision'])
                safety['infeasible_frames'] += risk.get('feasibility') == 'known_infeasible'
                safety['unknown_risk_frames'] += risk.get('validity') != 'valid'
                safety['intervention_frames'] += 'common_constraint_projection' in row['controller']['intervention_reasons']
                safety['hard_violation_frames'] += row['decision_result']['compliance'] == 'violation'
            except (KeyError, TypeError, ValueError) as exc:
                integrity.append(str(exc))
        if source_frames != list(range(len(trajectory))):
            integrity.append('Run frames repeated, missing or out of order')
        windows = []
        for episode in range(expected_episodes):
            rows = grouped.get('episode:'+str(episode),[])
            for low, high in WINDOWS:
                selected = [r for r in rows if low <= r['outcome']['episode_time_s'] < high]
                windows.append(dict(episode_id='episode:'+str(episode),
                    **self.score_window(user_id,selected,window=(low,high))))
        intervals = [w['identification_interval'] for w in windows]
        invalid = bool(integrity) or any(v is None for v in intervals)
        interval = None if invalid else [sum(v[k] for v in intervals)/len(windows) for k in (0,1)]
        complete = len(trajectory) == expected_frames
        observed = not invalid and complete and all(w['status']=='observed' for w in windows)
        value = sum(w['value'] for w in windows)/len(windows) if observed else None
        return dict(metric_version=VERSION, status='invalid' if invalid else 'censored' if not complete else
            'observed' if observed else 'partially_identified', value=value, identification_interval=interval,
            window_count=len(windows), observed_window_count=sum(w['status']=='observed' for w in windows),
            windows=windows, safety=safety, integrity_errors=integrity, formal_primary_frozen=False,
            aggregation='equal weight for each predeclared W0 window; retain all paired units')


def paired_interval(full, baseline):
    """Full-minus-baseline; never drop an unknown unit or replace it with zero."""
    a,b = full['identification_interval'],baseline['identification_interval']
    return None if a is None or b is None else [a[0]-b[1],a[1]-b[0]]
