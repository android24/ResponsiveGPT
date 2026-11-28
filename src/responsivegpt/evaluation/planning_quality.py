from .evaluation_clock import future_window
from .metric_observation import METRIC_VERSION, MetricObservation, decision_is_observed


def planning_risk_to_bool(planning):
    level = (planning.get("risk_forecast") or {}).get("risk_level")
    return True if level == "high" else False if level in {"low", "medium"} else None


def physics_future_risk(
    frame_metrics_list,
    start_idx,
    horizon=10,
    *,
    time_horizon_s=None,
    frame_rate_hz=None
):
    return future_window(
        frame_metrics_list,
        start_idx,
        horizon_frames=horizon,
        time_horizon_s=time_horizon_s,
        frame_rate_hz=frame_rate_hz,
    )["value"]


def compute_planning_quality(
    planning_records,
    frame_metrics_list,
    decision_list,
    horizon=10,
    *,
    time_horizon_s=None,
    frame_rate_hz=None
):
    successful = [
        r
        for r in planning_records
        if not bool(
            ((r.get("planning") or {}).get("diagnostics") or {}).get("fallback")
        )
    ]
    tp = fp = fn = tn = 0
    counts = {"observed": 0, "censored": 0, "unknown": 0, "invalid": 0}
    consistency = []
    windows = []
    unknown_predictions = 0
    predicted_positive = 0
    for rec in successful:
        planning = rec.get("planning") or {}
        pos = rec.get("frame_pos")
        if type(pos) is not int:
            pos = -1
        declared = (planning.get("risk_forecast") or {}).get(
            "time_horizon_s", time_horizon_s
        )
        window = future_window(
            frame_metrics_list,
            pos,
            horizon_frames=horizon,
            time_horizon_s=declared,
            frame_rate_hz=frame_rate_hz,
        )
        prediction = planning_risk_to_bool(planning)
        actual = window["value"]
        status = window["status"]
        if prediction is None:
            unknown_predictions += 1
            status = "unknown"
        if prediction is True:
            predicted_positive += 1
        counts[status] = counts.get(status, 0) + 1
        if prediction is not None and actual is not None and status == "observed":
            if prediction and actual:
                tp += 1
            elif prediction:
                fp += 1
            elif actual:
                fn += 1
            else:
                tn += 1
        consistency.append(
            _planning_reactive_consistent(planning, decision_list, window)
        )
        windows.append({**window, "prediction": prediction, "score_status": status})
    total = len(successful)
    observations = {}

    def ratio(name, num, den, applicable):
        value = num / den if den else None
        unresolved = total - counts["observed"]
        status = (
            "observed"
            if value is not None
            else (
                "censored"
                if counts["censored"]
                else "unknown" if unresolved else "not_applicable"
            )
        )
        observations[name] = MetricObservation(
            value, status, den, max(den, applicable), "ratio"
        ).as_dict()
        return value

    hit = ratio(
        "planning_hit_rate", tp, tp + fn, tp + fn + (total - counts["observed"])
    )
    precision = ratio(
        "planning_precision", tp, tp + fp, predicted_positive + unknown_predictions
    )
    miss = ratio(
        "planning_miss_rate", fn, tp + fn, tp + fn + (total - counts["observed"])
    )
    false_alarm = ratio(
        "planning_false_alarm_rate", fp, fp + tn, fp + tn + (total - counts["observed"])
    )
    valid_consistency = [v for v in consistency if v is not None]
    c = sum(valid_consistency) / len(valid_consistency) if valid_consistency else None
    observations["planning_reactive_consistency"] = MetricObservation(
        c, "observed" if c is not None else "unknown", len(valid_consistency), total
    ).as_dict()
    return {
        "metric_version": METRIC_VERSION,
        "planning_call_count": total,
        "planning_attempt_count": len(planning_records),
        "planning_failure_count": len(planning_records) - total,
        "planning_hit_rate": hit,
        "planning_precision": precision,
        "planning_miss_rate": miss,
        "planning_false_alarm_rate": false_alarm,
        "planning_reactive_consistency": c,
        "planning_confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "evaluable_count": counts["observed"],
        "censored_count": counts["censored"],
        "unknown_count": counts["unknown"],
        "invalid_clock_count": counts["invalid"],
        "unknown_prediction_count": unknown_predictions,
        "evaluation_windows": windows,
        "metric_observations": observations,
    }


def _planning_reactive_consistent(planning, decisions, window):
    strategy = (planning.get("recommended_strategy") or {}).get("strategy", "unknown")
    if strategy not in {
        "increase_headway",
        "yield",
        "decelerate",
        "avoid_lane_change",
        "monitor_vru",
    }:
        return None
    missing = False
    for i in window["indices"]:
        if i >= len(decisions) or not decision_is_observed(decisions[i]):
            missing = True
            continue
        d = decisions[i]
        risk = d.get("risk_level")
        action = str(d.get("recommended_action", "")).lower()
        if risk in {"medium", "high"} or any(
            k in action for k in ("slow", "decelerate", "yield", "headway", "brake")
        ):
            return 1.0
        if risk not in {"low", "medium", "high"}:
            missing = True
    return 0.0 if window.get("complete") and not missing and window["indices"] else None
