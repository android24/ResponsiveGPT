"""Disclosed longitudinal RESPOND-style personalization + transparent baseline.

Retain a source-backed front-risk pattern memory and low-risk deployment gate.
Signed P1 feedback is not an observed alternative action: the shared controller
constructs a bounded candidate correction. No new user truth/event is created.
The transparent profile writer remains available, making this a stronger task
adaptation, not a numerical reproduction of the original multi-lane framework.
"""
from dataclasses import replace
import json
from .g6_matched_controls import full_feedback_history
from .longitudinal_risk import controller, risk_context
from ..domain.preference_state import PARAMETERS, content_hash

VERSION = 'respond_style_pattern_plus_transparent_v1'


def sign(value):
    return 0 if abs(value) <= 1e-9 else 1 if value > 0 else -1


def pattern_key(observation, values, *, bias=0.):
    checked = controller(observation, values, bias=bias)
    return dict(model=checked['risk']['model_version'], risk_level=checked['risk']['risk_level'],
        front_relative_speed_direction=sign(observation['ego_speed_mps']-observation['lead_speed_mps']))


def pattern_view(store, snapshot, observation):
    if (observation['user_id'] != snapshot.user_id or observation['source_time_s'] != snapshot.source_time_s):
        raise ValueError('Pattern memory owner/clock mismatch')
    current = pattern_key(observation, snapshot.values)
    risk = risk_context(observation,user_id=snapshot.user_id,source_frame=observation['source_frame'],now_s=snapshot.source_time_s)
    view = dict(version=VERSION,user_id=snapshot.user_id,snapshot_hash=snapshot.effective_hash,
        current_pattern=current, deployment='suppressed', selected=None, supports=[],learnable=False)
    if current['risk_level'] != 'low' or risk['feasibility'] != 'known_feasible':
        view['reason']='personalized_pattern_only_in_low_risk_regime'; return view
    history = full_feedback_history(store,snapshot)
    for item in history['items']:
        event = item['feedback']; origin = item['original_observation']; original = item['original_snapshot']
        if (event['scope'] != 'persistent' or event['direction'] == 0 or origin is None
                or event['kind'] not in ('behavior_comparison','explicit_preference')):
            continue
        # Stored decision observations/values are learner-visible provenance,
        # not evaluator targets or invented driver takeover trajectories.
        with store.connection() as db:
            row = db.execute('SELECT body FROM decisions WHERE user_id=? AND decision_id=?',
                (snapshot.user_id,event['target_decision_id'])).fetchone()
        original_body = json.loads(row['body'])
        bias = original_body['controller_bias']
        if pattern_key(origin,original['values'],bias=bias) != current:
            continue
        dimension = event['dimension']; low, high, _, step = PARAMETERS[dimension]
        shifted = dict(original['values']); shifted[dimension]=max(low,min(high,shifted[dimension]+step*event['direction']))
        before = controller(origin,original['values'],bias=bias); after = controller(origin,shifted,bias=bias)
        if before['risk']['feasibility'] != 'known_feasible' or after['risk']['feasibility'] != 'known_feasible':
            continue
        correction = after['final_accel_mps2']-before['final_accel_mps2']
        if abs(correction)<.01:
            continue
        current_values=dict(snapshot.values)
        current_values[dimension]=max(low,min(high,current_values[dimension]+step*event['direction']))
        current_before=controller(observation,snapshot.values)
        current_after=controller(observation,current_values)
        current_correction=current_after['final_accel_mps2']-current_before['final_accel_mps2']
        # A historic comfort correction is not reused with its old acceleration
        # sign after the vehicle switches between acceleration and braking.
        if abs(current_correction)<.01:
            continue
        candidate = dict(feedback_id=event['feedback_id'],event_sha256=item['event_sha256'],
            original_decision_id=event['target_decision_id'],source_time_s=event['arrived_at_time_s'],
            dimension=dimension,pattern=current,derived_correction_mps2=correction,
            current_correction_mps2=current_correction,preferred_bias_mps2=max(-1.,min(1.,current_correction)),
            adaptation='controller-derived candidate from signed feedback; not an observed alternative action')
        view['supports'].append(candidate)
    if view['supports']:
        view['selected']=view['supports'][-1]
        view['deployment']='matched_low_risk_pattern'
    else:
        view['reason']='no_owned_matching_informative_pattern'
    return view


def install_pattern_policy(session, observation_getter):
    """Keep original model response, record the explicit memory selection policy."""
    original_step = session.reactive.step

    def step(scene, driver_type, feedback, **kwargs):
        snapshot = kwargs['effective_snapshot']
        view = pattern_view(session.committer.store,snapshot,observation_getter())
        result = original_step(scene,driver_type,feedback,**kwargs)
        decision = dict(result.decision)
        # Invalid native outputs keep the ordinary invalid-response path. Memory
        # never turns an invalid or absent provider response into native success.
        if view['selected'] is not None and decision.get('native_status') == 'valid':
            native = dict(decision['control_proposal'])
            selected = dict(native,longitudinal_bias_mps2=view['selected']['preferred_bias_mps2'])
            decision.update(control_proposal=selected,native_control_proposal=native,
                control_policy_source=VERSION,pattern_memory=view,pattern_policy_sha256=content_hash(view))
        else:
            decision.update(control_policy_source='native_control',pattern_memory=view,pattern_policy_sha256=content_hash(view))
        return replace(result,decision=decision)

    session.reactive.step=step
