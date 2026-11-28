"""Frozen W0 longitudinal coordinates; environment constraints are separate."""
from dataclasses import dataclass
import hashlib
import json
import math

SCHEMA_VERSION = 'responsivegpt_contracts_v1'
METHOD_VERSION = 'responsivegpt_risk_conditioned_feedback_v1'
# minimum, maximum, initial, maximum single-update step
PARAMETERS = {
    'following_margin_s': (1.0, 3.5, 2.0, 0.1),
    'comfort_jerk_mps3': (0.5, 3.0, 1.5, 0.1),
    'progress_speed_mps': (10.0, 30.0, 20.0, 0.5),
}

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)

def content_hash(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def number(value):
    return type(value) in (int, float) and math.isfinite(value)

def identifier(value):
    return isinstance(value, str) and bool(value.strip())

def values_checked(values):
    if not isinstance(values, dict) or set(values) != set(PARAMETERS):
        raise ValueError('Expected exactly the frozen preference dimensions')
    for dimension, value in values.items():
        low, high, _, _ = PARAMETERS[dimension]
        if not number(value) or not low <= value <= high:
            raise ValueError('Invalid preference coordinate: ' + dimension)
    return {key: float(values[key]) for key in PARAMETERS}

@dataclass(frozen=True)
class PreferenceState:
    user_id: str
    version: int
    coordinates: tuple

    @classmethod
    def create(cls, user_id, values=None, version=0):
        if not identifier(user_id) or type(version) is not int or version < 0:
            raise ValueError('Invalid preference identity/version')
        values = values_checked(values if values is not None else {k: p[2] for k,p in PARAMETERS.items()})
        return cls(user_id, version, tuple(values.items()))

    @property
    def values(self):
        return dict(self.coordinates)

    @property
    def content_hash(self):
        return content_hash({'user_id': self.user_id, 'values': self.values})

    def to_dict(self):
        return {'schema_version': SCHEMA_VERSION, 'user_id': self.user_id, 'version': self.version,
                'content_hash': self.content_hash, 'values': self.values}
