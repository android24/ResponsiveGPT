"""Typed feedback never derives learning authority from its raw text."""
from dataclasses import dataclass, asdict
from .preference_state import SCHEMA_VERSION, PARAMETERS, identifier, number, content_hash

@dataclass(frozen=True)
class FeedbackEvent:
    schema_version: str
    feedback_id: str
    user_id: str
    target_decision_id: str
    observed_at_time_s: float
    arrived_at_time_s: float
    source: str
    kind: str
    scope: str
    dimension: str | None
    direction: int
    expires_at_time_s: float | None
    raw_text: str

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) != set(cls.__dataclass_fields__):
            raise ValueError('Feedback fields do not match frozen schema')
        if value['schema_version'] != SCHEMA_VERSION:
            raise ValueError('Unsupported feedback schema')
        if not all(identifier(value[k]) for k in ('feedback_id','user_id','target_decision_id')):
            raise ValueError('Invalid feedback identity')
        if value['source'] not in ('controlled_simulation','model_inference'):
            raise ValueError('Unsupported feedback source')
        if value['kind'] not in ('explicit_preference','behavior_comparison','environment_notice'):
            raise ValueError('Unsupported feedback kind')
        if value['scope'] not in ('persistent','temporary','environment','uncertain'):
            raise ValueError('Unsupported feedback scope')
        if value['dimension'] not in (*PARAMETERS, None) or type(value['direction']) is not int or value['direction'] not in (-1,0,1):
            raise ValueError('Invalid typed feedback direction/dimension')
        if value['scope'] in ('persistent','temporary') and value['dimension'] is None:
            raise ValueError('Preference dimension required')
        if not isinstance(value['raw_text'], str):
            raise ValueError('Invalid raw text')
        if not all(number(value[k]) and value[k] >= 0 for k in ('observed_at_time_s','arrived_at_time_s')):
            raise ValueError('Invalid feedback clock')
        expiry = value['expires_at_time_s']
        if value['scope'] == 'temporary':
            if not number(expiry) or not value['arrived_at_time_s'] < expiry <= value['arrived_at_time_s'] + 60:
                raise ValueError('Invalid temporary TTL')
        elif expiry is not None:
            raise ValueError('Expiry outside temporary scope')
        if value['kind'] == 'environment_notice' and (value['scope'] != 'environment' or value['direction'] != 0):
            raise ValueError('Environment feedback cannot authorize preference learning')
        return cls(**value)

    def to_dict(self):
        return asdict(self)

    @property
    def content_hash(self):
        return content_hash(self.to_dict())

def legacy_feedback(text):
    if not isinstance(text, str):
        raise ValueError('Legacy feedback must be text')
    return {'status': 'held', 'reason': 'untyped_legacy_feedback', 'scope': 'uncertain', 'raw_text': text}
