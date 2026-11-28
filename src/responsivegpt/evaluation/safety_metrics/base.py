from dataclasses import dataclass,field
from typing import Optional


@dataclass(frozen=True)
class FrameSafetyMetrics:
    frame_index: Optional[int]

    # raw physical states
    distance_m: Optional[float]
    rel_speed_mps: Optional[float]
    ego_speed_mps: Optional[float]
    lead_speed_mps: Optional[float]

    ego_x: Optional[float]
    ego_y: Optional[float]
    other_x: Optional[float]
    other_y: Optional[float]

    ego_vx: Optional[float]
    ego_vy: Optional[float]
    other_vx: Optional[float]
    other_vy: Optional[float]

    # instantaneous kinematic risk
    ttc_s: Optional[float]
    thw_s: Optional[float]
    drac_mps2: Optional[float]

    # future / spatial interaction risk
    ttca_s: Optional[float]
    dcpa_m: Optional[float]
    predicted_ttc_s: Optional[float]
    min_future_distance_m: Optional[float]

    # flags
    closing: Optional[bool]
    unsafe_ttc: Optional[bool]
    unsafe_thw: Optional[bool]
    unsafe_drac: Optional[bool]
    unsafe_dcpa: Optional[bool]
    unsafe_future_distance: Optional[bool]

    # composite
    physical_risk_index: Optional[float]
    physical_risk_level: str
    source_time_s:Optional[float]=None
    frame_rate_hz:Optional[float]=None
    metric_version:str='responsivegpt_metrics_v2_clock_missingness'
    metric_observations:dict=field(default_factory=dict)


@dataclass(frozen=True)
class EpisodeSafetyMetrics:
    num_frames: int

    # instantaneous aggregates
    min_ttc_s: Optional[float]
    avg_ttc_s: Optional[float]
    min_thw_s: Optional[float]
    avg_thw_s: Optional[float]
    max_drac_mps2: Optional[float]
    avg_drac_mps2: Optional[float]

    # future / spatial aggregates
    min_dcpa_m: Optional[float]
    avg_dcpa_m: Optional[float]
    min_predicted_ttc_s: Optional[float]
    min_future_distance_m: Optional[float]
    avg_future_distance_m: Optional[float]

    # exposure ratios
    unsafe_ttc_ratio: Optional[float]
    unsafe_thw_ratio: Optional[float]
    unsafe_drac_ratio: Optional[float]
    unsafe_dcpa_ratio: Optional[float]
    unsafe_future_distance_ratio: Optional[float]

    # composite risk
    avg_physical_risk_index: Optional[float]
    max_physical_risk_index: Optional[float]
    physical_risk_exposure: Optional[float]

    # event-level flags
    has_critical_ttc: Optional[bool]
    has_critical_drac: Optional[bool]
    has_critical_spatial_risk: Optional[bool]
    metric_version:str='responsivegpt_metrics_v2_clock_missingness'
    metric_observations:dict=field(default_factory=dict)


@dataclass(frozen=True)
class LLMPhysicsAlignment:
    num_frames: int
    llm_violation_rate: Optional[float]
    avg_physical_risk_index: Optional[float]
    max_physical_risk_index: Optional[float]
    alignment_accuracy: Optional[float]
    overreaction_rate: Optional[float]
    underreaction_rate: Optional[float]
    mean_risk_level_error: Optional[float]
    metric_version:str='responsivegpt_metrics_v2_clock_missingness'
    metric_observations:dict=field(default_factory=dict)


@dataclass(frozen=True)
class BehaviorSafetyMetrics:
    num_frames: int
    reaction_delay_frames: Optional[int]
    reaction_success_rate: Optional[float]
    reaction_censored: bool
    first_risky_frame_pos: Optional[int]
    reaction_observation_window_frames: Optional[int]
    trigger_delay_frames: Optional[int]
    decision_flip_count: int
    decision_flip_rate: float
    risk_level_variance: Optional[float]
    reaction_delay_steps:Optional[int]=None
    reaction_delay_source_frames:Optional[int]=None
    reaction_delay_s:Optional[float]=None
    reaction_observation_window_steps:Optional[int]=None
    reaction_observation_window_s:Optional[float]=None
    trigger_delay_steps:Optional[int]=None
    trigger_delay_s:Optional[float]=None
    clock_status:str='unknown'
    reaction_status:str='unknown'
    metric_version:str='responsivegpt_metrics_v2_clock_missingness'
    metric_observations:dict=field(default_factory=dict)
