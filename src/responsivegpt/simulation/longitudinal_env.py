"""The W0 simulator. The agent sees current observation, never program futures."""
from dataclasses import dataclass,asdict
from ..application.longitudinal_risk import DT,integrate,context_group_id
from ..domain.preference_state import number,identifier,content_hash

VERSION='two_vehicle_longitudinal_v1'


def lead_acceleration(program, frame):
    if program=='constant':return 0.
    if program=='brake_recover':
        return -3. if 75<=frame<85 else 1. if 125<=frame<155 else 0.
    if program=='pulse':
        return -1. if 75<=frame<95 else 1. if 95<=frame<115 else 0.
    raise ValueError('Unknown frozen lead program')


def bounded_travel(v,a):
    """Exact stop and upper-speed-bound crossing within the step."""
    if a>0 and v+a*DT>30:
        t=(30-v)/a
        return v*t+.5*a*t*t+30*(DT-t),30.
    return integrate(v,a)


@dataclass(frozen=True)
class VehicleState:
    ego_x_m:float
    ego_speed_mps:float
    previous_accel_mps2:float
    lead_x_m:float
    lead_speed_mps:float
    local_frame:int
    terminal:str|None=None

    def to_dict(self):return asdict(self)


class LongitudinalEnv:
    def __init__(self,*,user_id,episode_id,program,initial,source_offset=0,state=None):
        if not identifier(user_id) or not identifier(episode_id) or type(source_offset) is not int or source_offset<0:
            raise ValueError('Invalid environment owner/clock')
        self.user_id,self.episode_id,self.program,self.source_offset=user_id,episode_id,program,source_offset
        self.context_group_id=context_group_id(program,initial)
        self.initial=dict(initial)
        initial_state=VehicleState(0.,initial['ego_speed_mps'],initial['previous_accel_mps2'],initial['gap_m'],initial['lead_speed_mps'],0)
        self.state=initial_state if state is None else VehicleState(**state)
        s=self.state
        if (any(not number(getattr(s,k)) for k in ('ego_x_m','ego_speed_mps','previous_accel_mps2','lead_x_m','lead_speed_mps'))
            or not 0<=s.ego_speed_mps<=30 or not 0<=s.lead_speed_mps<=30 or not -8<=s.previous_accel_mps2<=2
            or type(s.local_frame) is not int or not 0<=s.local_frame<=300
            or s.terminal not in (None,'collision','time_limit_survival','invalid')):
            raise ValueError('Invalid simulation state')

    def observation(self):
        s=self.state;frame=self.source_offset+s.local_frame
        return dict(user_id=self.user_id,source_frame=frame,source_time_s=frame/5,
            gap_m=s.lead_x_m-s.ego_x_m,ego_speed_mps=s.ego_speed_mps,
            lead_speed_mps=s.lead_speed_mps,previous_accel_mps2=s.previous_accel_mps2)

    def step(self,final_acceleration):
        if self.state.terminal:
            raise ValueError('Terminal environment cannot step')
        if not number(final_acceleration) or not -8<=final_acceleration<=2:
            raise ValueError('Only a finite physically bounded final action may execute')
        before=self.state;o=self.observation()
        de,ve=bounded_travel(before.ego_speed_mps,final_acceleration)
        lead_a=lead_acceleration(self.program,before.local_frame)
        dl,vl=bounded_travel(before.lead_speed_mps,lead_a)
        actual=(ve-before.ego_speed_mps)/DT;jerk=(actual-before.previous_accel_mps2)/DT
        gap=before.lead_x_m+dl-before.ego_x_m-de
        frame=before.local_frame+1
        terminal='collision' if gap<=0 else 'time_limit_survival' if frame>=300 else None
        # Canonicalize only binary floating-point noise in the next observation;
        # the raw velocity-difference acceleration remains in the outcome.
        previous=round(actual,12)
        self.state=VehicleState(before.ego_x_m+de,ve,previous,before.lead_x_m+dl,vl,frame,terminal)
        return dict(schema_version=VERSION,user_id=self.user_id,episode_id=self.episode_id,
            before=before.to_dict(),after=self.state.to_dict(),observation=o,executed_accel_mps2=final_acceleration,
            actual_accel_mps2=actual,actual_jerk_mps3=jerk,lead_actual_accel_mps2=(vl-before.lead_speed_mps)/DT,
            outcome_time_s=(self.source_offset+frame)/5,episode_time_s=frame/5,
            collision=gap<=0,terminal=terminal,state_hash=content_hash(self.state.to_dict()))
