from .base import EpisodeSafetyMetrics
from .utils import safe_mean, safe_min, safe_max, is_valid_number
from ..metric_observation import observe, flag_observation


def aggregate_episode_safety_metrics(frame_metrics_list):
    rows = list(frame_metrics_list)
    n = len(rows)

    def values(name):
        return [getattr(m, name, None) for m in rows]

    observations = {}
    ratios = {}
    for key in ("ttc", "thw", "drac", "dcpa", "future_distance"):
        name = "unsafe_" + key + "_ratio"
        observation = flag_observation(values("unsafe_" + key))
        observations[name] = observation
        ratios[name] = observation["value"]
    exposure = observe(values("physical_risk_index"), unit="UPRI_diagnostic")
    observations["physical_risk_exposure"] = exposure

    def critical(name, predicate):
        data = values(name)
        valid = [v for v in data if is_valid_number(v)]
        if any(predicate(v) for v in valid):
            return True
        return False if n > 0 and len(valid) == n else None

    ttc = critical("ttc_s", lambda v: v < 1.5)
    drac = critical("drac_mps2", lambda v: v > 6)
    spatial = [
        critical("dcpa_m", lambda v: v < 1.5),
        critical("min_future_distance_m", lambda v: v < 1.5),
    ]
    return EpisodeSafetyMetrics(
        num_frames=n,
        min_ttc_s=safe_min(values("ttc_s")),
        avg_ttc_s=safe_mean(values("ttc_s")),
        min_thw_s=safe_min(values("thw_s")),
        avg_thw_s=safe_mean(values("thw_s")),
        max_drac_mps2=safe_max(values("drac_mps2")),
        avg_drac_mps2=safe_mean(values("drac_mps2")),
        min_dcpa_m=safe_min(values("dcpa_m")),
        avg_dcpa_m=safe_mean(values("dcpa_m")),
        min_predicted_ttc_s=safe_min(values("predicted_ttc_s")),
        min_future_distance_m=safe_min(values("min_future_distance_m")),
        avg_future_distance_m=safe_mean(values("min_future_distance_m")),
        **ratios,
        avg_physical_risk_index=exposure["value"],
        max_physical_risk_index=safe_max(values("physical_risk_index")),
        physical_risk_exposure=exposure["value"],
        has_critical_ttc=ttc,
        has_critical_drac=drac,
        has_critical_spatial_risk=(
            True
            if True in spatial
            else False if all(v is False for v in spatial) else None
        ),
        metric_observations=observations
    )
