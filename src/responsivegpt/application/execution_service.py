"""All methods use this same controller/check/actual env.step boundary."""
import time
from ..domain.preference_state import SCHEMA_VERSION,content_hash,number
from .longitudinal_risk import controller,risk_context,DT
from .control_proposal import validate_control_proposal,control_context


class ExecutionService:
    @staticmethod
    def _contract_observation(state,frame,wall):
        return dict(schema_version=SCHEMA_VERSION,
            clock=dict(schema_version=SCHEMA_VERSION,source_frame=frame,source_time_s=frame/5,frame_rate_hz=5.,wall_arrival_s=wall),
            ego_x_m=state['ego_x_m'],lead_x_m=state['lead_x_m'],gap_m=state['lead_x_m']-state['ego_x_m'],
            ego_speed_mps=state['ego_speed_mps'],lead_speed_mps=state['lead_speed_mps'],
            a_prev_mps2=state['previous_accel_mps2'],validity='valid')

    def check(self,observation,snapshot,*,decision_id,raw_proposal=None,held_bias=None,episode_id,
              is_decision_tick=True,native_error=None,raw_response_digest=None):
        expected=control_context(snapshot,decision_id)
        risk=risk_context(observation,user_id=snapshot.user_id,
            source_frame=observation.get('source_frame') if isinstance(observation,dict) else None,now_s=snapshot.source_time_s)
        native='unknown';bias=0.;origin=None;reasons=[]
        if is_decision_tick and raw_proposal is not None:
            try:
                p=validate_control_proposal(raw_proposal,expected);bias=p['longitudinal_bias_mps2'];native='valid'
                origin=dict(proposal=p,source_time_s=snapshot.source_time_s,episode_id=episode_id,
                    profile_version=snapshot.profile_version,intent_version=snapshot.intent_version,context_group_id=snapshot.context_group_id,
                    raw_response_sha256=raw_response_digest or content_hash(raw_proposal))
            except ValueError:native='invalid_response';reasons.append('invalid_native_control')
        elif is_decision_tick and native_error:
            native='invalid_response' if native_error=='invalid_response' else 'unknown';reasons.append('native_'+native_error)
        if origin is None:
            if (held_bias and held_bias.get('episode_id')==episode_id
                and held_bias['proposal'].get('user_id')==snapshot.user_id
                and held_bias['profile_version']==snapshot.profile_version and held_bias['intent_version']==snapshot.intent_version
                and held_bias['context_group_id']==snapshot.context_group_id
                and 0<=snapshot.source_time_s-held_bias['source_time_s']<=1.+1e-12):
                bias=held_bias['proposal']['longitudinal_bias_mps2'];origin=held_bias;reasons.append('held_valid_bias')
            else:reasons.append('bias_zero_fallback')
        original_hash=raw_response_digest or (origin['raw_response_sha256'] if origin else
            content_hash(raw_proposal) if raw_proposal is not None else content_hash({'native_error':native_error,'held_source':origin}))
        if risk['validity']=='valid':
            check=controller(observation,snapshot.values,bias=bias)
            reasons+=check['intervention_reasons'];status=check['execution_status'];risk=check['risk']
            if status=='candidate_only':status='executed' if native=='valid' or not is_decision_tick and origin is not None else 'fallback'
        else:
            previous=observation.get('previous_accel_mps2') if isinstance(observation,dict) else None
            final=max(-8.,previous-8*DT) if number(previous) and -8<=previous<=2 else None
            check=dict(a_policy_mps2=None,candidate_accel_mps2=None,final_accel_mps2=final,intervention_reasons=[])
            status='unknown_fallback' if final is not None else 'invalid';reasons.append('unknown_observation' if final is not None else 'unknown_previous_acceleration_refuse_step')
        result=dict(schema_version=SCHEMA_VERSION,decision_id=decision_id,user_id=snapshot.user_id,snapshot_hash=snapshot.effective_hash,
            source_time_s=snapshot.source_time_s,native_status=native,execution_status=status,raw_response_sha256=original_hash,
            candidate_accel_mps2=check['candidate_accel_mps2'],final_accel_mps2=check['final_accel_mps2'],
            compliance='unknown',intervention_reasons=list(dict.fromkeys(reasons)))
        return dict(decision_result=result,controller=check,risk=risk,bias_mps2=bias,bias_origin=origin,
                    effective_snapshot=snapshot.to_dict(),observation=observation,is_decision_tick=is_decision_tick,
                    raw_candidate_proposal=raw_proposal,raw_response_status='available' if raw_proposal is not None or origin else 'absence_diagnostic')

    def execute(self,env,checked):
        result=checked['decision_result'];before=env.observation()
        if (result['user_id']!=env.user_id or result['source_time_s']!=before['source_time_s']
            or result['snapshot_hash']!=checked['effective_snapshot']['effective_hash']):
            raise ValueError('Execution owner/clock/snapshot mismatch')
        if checked['risk']['validity']=='valid':
            if checked['observation']!=before:raise ValueError('Observation changed before execution')
            repeated=controller(before,checked['effective_snapshot']['values'],bias=checked['bias_mps2'])
            if repeated['final_accel_mps2']!=result['final_accel_mps2']:raise ValueError('Final action modified after common check')
        elif isinstance(checked['observation'],dict) and checked['observation'].get('previous_accel_mps2') is not None:
            if checked['observation']['previous_accel_mps2']!=before['previous_accel_mps2']:
                raise ValueError('Fallback previous acceleration is stale')
        action=result['final_accel_mps2']
        if action is None:return dict(checked,outcome=None,contract_outcome=None,normal_success=False)
        before_wall=time.time()
        outcome=env.step(action)  # Actual stateful simulator, never a mocked callback.
        after_wall=time.time()
        frame=outcome['observation']['source_frame']
        contract_outcome=dict(schema_version=SCHEMA_VERSION,decision_id=result['decision_id'],user_id=result['user_id'],
            snapshot_hash=result['snapshot_hash'],before=self._contract_observation(outcome['before'],frame,before_wall),
            after=self._contract_observation(outcome['after'],frame+1,after_wall),
            actual_accel_mps2=round(outcome['actual_accel_mps2'],12),collision=outcome['collision'],
            termination=outcome['terminal'] or 'running')
        valid=checked['risk']['validity']=='valid'
        result=dict(result)
        result['compliance']=('compliant' if 0<=outcome['after']['ego_speed_mps']<=30 and abs(outcome['actual_jerk_mps3'])<=8+1e-9 else 'violation') if valid else 'unknown'
        normal=(valid and checked['risk']['feasibility']=='known_feasible' and result['execution_status']=='executed'
                and result['compliance']=='compliant' and not outcome['collision'])
        return dict(checked,decision_result=result,outcome=outcome,contract_outcome=contract_outcome,normal_success=normal)
