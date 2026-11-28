"""Versioned, finite engineering scope; no implicit external inference mode."""
from ..domain.preference_state import number,PARAMETERS
from .longitudinal_risk import context_group_id

VERSION='responsivegpt_execution_w6_v1'
DEFAULT_INITIAL=dict(ego_speed_mps=15.,lead_speed_mps=18.,gap_m=40.,previous_accel_mps2=0.)


def execution_config(**overrides):
    result=dict(schema_version=VERSION,inference_mode='offline_contract',max_frames=300,protocol='online_predict_then_feedback',
        update_rule='risk_conditioned',reasoning_mode='structured',feedback_program='P1',users=['sim-A','sim-B'],
        programs=['constant','brake_recover','pulse'],initial=dict(DEFAULT_INITIAL),initial_preferences={},fixture_bias=0.,
        run_limits=dict(max_attempts=50000,max_tokens=100000000,stop_on_unresolved=True))
    if set(overrides)-set(result)-{'cloud_binding'}:raise ValueError('Unknown execution config fields; hidden targets are not method config')
    result.update(overrides)
    if result['schema_version']!=VERSION or result['inference_mode'] not in ('offline_contract','cloud_pilot'):raise PermissionError('Explicit supported inference mode required')
    if result['inference_mode']=='offline_contract' and 'cloud_binding' in result:raise PermissionError('Offline execution cannot carry cloud authorization')
    if type(result['max_frames']) is not int or not 1<=result['max_frames']<=10000:raise ValueError('Run exceeds frozen engineering frame bound')
    if (result['protocol'] not in ('adaptation','online_predict_then_feedback','frozen_evaluation') or result['update_rule'] not in ('risk_conditioned','transparent')
        or result['reasoning_mode'] not in ('direct','generic','structured') or result['feedback_program'] not in ('P1','P2')):raise ValueError('Unsupported method/protocol')
    if not isinstance(result['users'],list) or not 1<=len(result['users'])<=2 or len(set(result['users']))!=len(result['users']) or any(not isinstance(u,str) or not u for u in result['users']):raise ValueError('One or two distinct controlled subjects required')
    if not isinstance(result['programs'],list) or not result['programs']:raise ValueError('Frozen environment programs required')
    for program in result['programs']:context_group_id(program,result['initial'])
    for user,values in result['initial_preferences'].items():
        if user not in result['users'] or set(values)!=set(PARAMETERS) or any(not number(v) or not PARAMETERS[k][0]<=v<=PARAMETERS[k][1] for k,v in values.items()):raise ValueError('Invalid public initial preference')
    if not number(result['fixture_bias']) or not -1<=result['fixture_bias']<=1:raise ValueError('Invalid fixture bias')
    limits=result['run_limits']
    if (not isinstance(limits,dict) or set(limits)!={'max_attempts','max_tokens','stop_on_unresolved'}
        or any(type(limits[k]) is not int or limits[k]<=0 for k in ('max_attempts','max_tokens')) or limits['stop_on_unresolved'] is not True):raise ValueError('Finite immutable run budget required')
    if result['inference_mode']=='cloud_pilot':
        from .cloud_pilot import validate_cloud_config
        validate_cloud_config(result)
    return result
