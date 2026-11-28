"""W0 ControlProposal parsing; no preference or execution write authority."""
from ..domain.preference_state import SCHEMA_VERSION,number,identifier,content_hash

FIELDS={'schema_version','decision_id','user_id','snapshot_hash','longitudinal_bias_mps2'}


def control_context(snapshot,decision_id):
    if not identifier(decision_id):raise ValueError('Decision identity required')
    return dict(schema_version=SCHEMA_VERSION,decision_id=decision_id,user_id=snapshot.user_id,
                snapshot_hash=snapshot.effective_hash)


def validate_control_proposal(raw,expected):
    if (not isinstance(raw,dict) or set(raw)!=FIELDS or set(expected)!=FIELDS-{'longitudinal_bias_mps2'}
        or any(raw[k]!=v for k,v in expected.items())
        or not number(raw['longitudinal_bias_mps2']) or not -1<=raw['longitudinal_bias_mps2']<=1):
        raise ValueError('Invalid control fields, owner/snapshot, or bias')
    return dict(raw)


def control_prompt(expected):
    return ('\n[Control Output Contract]\nThis call returns ONLY the frozen ControlProposal JSON, '
        'superseding the risk-classification output format above. Do not change preferences or safety limits. '
        'Copy these identity fields exactly, and add longitudinal_bias_mps2 as a finite number in [-1,1]. '
        'Use current observations and available evidence only. No other fields.\n'+__import__('json').dumps(expected,sort_keys=True))


def control_decision(raw,expected,*,raw_digest=None):
    proposal=validate_control_proposal(raw,expected)
    return dict(control_proposal=proposal,response_status='valid',native_status='valid',native_success=True,
                raw_response_sha256=raw_digest or content_hash(raw))


def response_digest(model,raw):
    ledger=getattr(model,'request_ledger',None);source=getattr(model,'_cache_source',None)
    if ledger is not None and source and source.get('run_id')==ledger.run_id:
        saved=ledger.response_object(source['attempt_id'])
        text=saved['provider_response']['choices'][0]['message']['content']
        return __import__('hashlib').sha256(text.encode()).hexdigest()
    return content_hash(raw)


def legacy_bias(action_id):
    """Explicit v1 compatibility; lane-change IDs are unavailable, never coerced."""
    if type(action_id) is not int or action_id not in (1,3,4):
        raise ValueError('Unavailable longitudinal action')
    return {1:0.,3:1.,4:-1.}[action_id]
