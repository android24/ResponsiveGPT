"""Materialize immutable state once; scene defaults never replace learned values."""
from dataclasses import dataclass
from ..domain.preference_state import SCHEMA_VERSION, PARAMETERS, content_hash, identifier, number

@dataclass(frozen=True)
class EffectiveSnapshot:
    user_id: str
    profile_version: int
    profile_hash: str
    intent_version: int
    risk_version: str
    context_group_id: str
    source_time_s: float
    coordinates: tuple
    composition_reasons: tuple

    @property
    def values(self):
        return dict(self.coordinates)

    def to_dict(self):
        body = {'schema_version': SCHEMA_VERSION, 'user_id': self.user_id,
                'profile_version': self.profile_version, 'profile_hash': self.profile_hash,
                'intent_version': self.intent_version, 'risk_version': self.risk_version,
                'context_group_id': self.context_group_id, 'source_time_s': self.source_time_s,
                'values': self.values, 'composition_reasons': list(self.composition_reasons)}
        digest = content_hash(body)
        return {**body, 'effective_hash': digest, 'snapshot_id': digest}

    @property
    def effective_hash(self):
        return self.to_dict()['effective_hash']

    def cache_context(self):
        return {'user_id': self.user_id, 'protocol': 'preference_session_w4_v1',
                'profile_version': self.profile_version, 'effective_snapshot_hash': self.effective_hash}

    def bind_cache_context(self, context):
        context = dict(context or {})
        if context.get('user_id') != self.user_id:
            raise ValueError('Snapshot cache owner mismatch')
        # The calling method/protocol is part of identity, not a snapshot field.
        # Retain it rather than replacing online/frozen/ablation identities.
        return {**context, **{k:v for k,v in self.cache_context().items() if k != 'protocol'},
                'protocol':context.get('protocol', self.cache_context()['protocol'])}

    def legacy_projection(self):
        # This is a view for existing prompt builders, never another authority.
        return {'user_id': self.user_id, 'driver_type': 'typed_preference',
                'longitudinal': {'preferred_time_headway': self.values['following_margin_s']},
                'preference_values': self.values, 'effective_snapshot': self.to_dict()}

    @classmethod
    def from_dict(cls, body):
        fields={'schema_version','user_id','profile_version','profile_hash','intent_version','risk_version',
                'context_group_id','source_time_s','values','composition_reasons','effective_hash','snapshot_id'}
        if not isinstance(body,dict) or set(body)!=fields or body['schema_version']!=SCHEMA_VERSION:
            raise ValueError('Invalid effective snapshot schema')
        if (type(body['profile_version']) is not int or body['profile_version']<0
            or type(body['intent_version']) is not int or body['intent_version']<0
            or not number(body['source_time_s']) or body['source_time_s']<0
            or not isinstance(body['values'],dict) or set(body['values'])!=set(PARAMETERS)
            or any(not number(v) or not PARAMETERS[k][0]<=v<=PARAMETERS[k][1] for k,v in body['values'].items())):
            raise ValueError('Invalid effective snapshot types/bounds')
        obj=cls(body['user_id'],body['profile_version'],body['profile_hash'],body['intent_version'],body['risk_version'],
                body['context_group_id'],body['source_time_s'],tuple(body['values'].items()),tuple(body['composition_reasons']))
        if obj.to_dict()!=body:
            raise ValueError('Effective snapshot hash mismatch')
        return obj

def materialize(state, intents, *, intent_version, source_time_s, context_group_id,
                risk_version='longitudinal_braking_constraint_v1', scene_defaults=None):
    if not number(source_time_s) or source_time_s < 0 or not identifier(context_group_id) or not identifier(risk_version):
        raise ValueError('Invalid snapshot clock/context')
    if type(intent_version) is not int or intent_version < 0:
        raise ValueError('Invalid intent version')
    values = state.values
    reasons = ['persistent_preference']
    # State is complete by contract. Defaults can only fill genuinely missing
    # coordinates; unknown/legacy absolute overlays are explicitly rejected.
    if scene_defaults is not None:
        if not isinstance(scene_defaults, dict) or set(scene_defaults) - set(PARAMETERS):
            raise ValueError('Unsupported scene defaults; migrate legacy absolute overlays explicitly')
        for key, value in scene_defaults.items():
            if not number(value) or not PARAMETERS[key][0] <= value <= PARAMETERS[key][1]:
                raise ValueError('Invalid scene default')
            values.setdefault(key, value)
        reasons.append('scene_defaults_fill_missing_only')
    for intent in intents:
        if intent['user_id'] != state.user_id:
            raise ValueError('Wrong intent owner')
        if intent['start_time_s'] <= source_time_s < intent['expires_at_time_s']:
            key = intent['dimension']; low, high, _, step = PARAMETERS[key]
            delta = intent['delta']
            if not number(delta) or abs(delta) > step:
                raise ValueError('Invalid intent delta')
            values[key] = min(high, max(low, values[key] + delta))
            reasons.append('temporary:' + intent['feedback_id'])
    return EffectiveSnapshot(state.user_id, state.version, state.content_hash, intent_version,
                             risk_version, context_group_id, float(source_time_s), tuple(values.items()), tuple(reasons))
