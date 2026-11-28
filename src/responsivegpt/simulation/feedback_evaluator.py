"""Independent controlled targets and executed-outcome metrics, not learner truth.

This component alone receives target values. Its database/receipts are never
passed to a prompt, cache, retriever, preference committer or slow worker.
"""
import math
from ..domain.preference_state import PARAMETERS,SCHEMA_VERSION,number,content_hash
from ..domain.feedback import FeedbackEvent
from ..application.longitudinal_risk import DT

VERSION='controlled_feedback_and_behavior_v1'
DEADZONES={'following_margin_s':.1,'comfort_jerk_mps3':.1,'progress_speed_mps':.5}


class ControlledEvaluator:
    def __init__(self,targets,*,program='P1'):
        if program not in ('P1','P2'):raise ValueError('Unknown frozen feedback program')
        self.__targets={}
        for user,values in targets.items():
            if set(values)!=set(PARAMETERS) or any(not number(v) or not PARAMETERS[k][0]<=v<=PARAMETERS[k][1] for k,v in values.items()):
                raise ValueError('Invalid independent simulated target')
            self.__targets[user]=dict(values)
        self.program=program

    def score(self,user_id,outcomes,*,required_frames):
        target=self.__targets[user_id]
        valid_count=sum(bool(r.get('outcome') and r.get('risk',{}).get('validity')=='valid'
            and r['outcome'].get('user_id')==user_id and number(r['outcome']['actual_jerk_mps3'])
            and r['outcome']['after']['ego_speed_mps']>1) for r in outcomes)
        if len(outcomes)!=required_frames or not outcomes:
            return dict(metric_version=VERSION,status='censored',value=None,valid_count=valid_count,total_count=required_frames)
        headways=[];speeds=[];jerks=[];times=[]
        for row in outcomes:
            out=row.get('outcome');risk=row.get('risk',{})
            if out is None or out.get('user_id')!=user_id or risk.get('validity')!='valid' or not number(out['actual_jerk_mps3']):
                return dict(metric_version=VERSION,status='unknown',value=None,valid_count=valid_count,total_count=required_frames)
            s=out['after'];v=s['ego_speed_mps'];gap=s['lead_x_m']-s['ego_x_m']
            if v<=1:return dict(metric_version=VERSION,status='unknown',value=None,valid_count=0,total_count=required_frames)
            headways.append(gap/v);speeds.append(v);jerks.append(out['actual_jerk_mps3']);times.append(out['outcome_time_s'])
        if any(abs(b-a-DT)>1e-9 for a,b in zip(times,times[1:])):
            return dict(metric_version=VERSION,status='unknown',value=None,valid_count=0,total_count=required_frames)
        observed=dict(following_margin_s=sum(headways)/len(headways),comfort_jerk_mps3=math.sqrt(sum(x*x for x in jerks)/len(jerks)),progress_speed_mps=sum(speeds)/len(speeds))
        losses={k:(max(0,observed[k]-target[k]) if k=='comfort_jerk_mps3' else abs(observed[k]-target[k]))/(2.5 if k!='progress_speed_mps' else 20.) for k in PARAMETERS}
        return dict(metric_version=VERSION,status='observed',value=sum(losses.values())/3,valid_count=required_frames,total_count=required_frames,
                    observed=observed,losses=losses)

    def feedback(self,*,user_id,decision_id,source_snapshot,window_score,observed_at_s,query_index):
        target=self.__targets[user_id]
        if self.program=='P1':
            if window_score['status']!='observed':return None
            obs=window_score['observed'];excess={k:(max(0,obs[k]-target[k]) if k=='comfort_jerk_mps3' else abs(obs[k]-target[k]))/DEADZONES[k] for k in PARAMETERS}
            dimension=sorted(excess,key=lambda k:(-excess[k],k))[0]
            direction=(-1 if dimension=='comfort_jerk_mps3' else 1 if obs[dimension]<target[dimension] else -1) if excess[dimension]>1+1e-12 else 0
            kind='behavior_comparison'
        else:
            dimension=sorted(PARAMETERS)[query_index%3];value=source_snapshot['values'][dimension]
            direction=0 if abs(value-target[dimension])<=DEADZONES[dimension]+1e-12 else 1 if value<target[dimension] else -1
            kind='explicit_preference'
        body=dict(schema_version=SCHEMA_VERSION,feedback_id=self.program+':'+decision_id,user_id=user_id,target_decision_id=decision_id,
            observed_at_time_s=observed_at_s,arrived_at_time_s=(round(observed_at_s*5)+1)/5,source='controlled_simulation',kind=kind,scope='persistent',
            dimension=dimension,direction=direction,expires_at_time_s=None,raw_text='controlled '+self.program+' signed feedback')
        return FeedbackEvent.parse(body).to_dict()
