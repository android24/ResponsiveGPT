from .base import BehaviorSafetyMetrics
from .utils import safe_var
from ..metric_observation import observe, physical_risk_state, decision_is_observed
from ..evaluation_clock import EvaluationClock


def _decision_violation(decision):
    v = (
        decision.get("is_potential_violation")
        if decision_is_observed(decision)
        else None
    )
    return v if type(v) is bool else None


def _risk_level_score(decision):
    return (
        {"low": 1.0, "medium": 2.0, "high": 3.0}.get(decision.get("risk_level"))
        if decision_is_observed(decision)
        else None
    )


def compute_behavior_safety_metrics(
    frame_metrics_list, decision_list, trigger_list_by_frame=None, *, frame_rate_hz=None
):
    n = min(len(frame_metrics_list), len(decision_list))
    metrics = frame_metrics_list[:n]
    decisions = decision_list[:n]
    clock = EvaluationClock.from_metrics(metrics, frame_rate_hz=frame_rate_hz)
    states = [physical_risk_state(m) for m in metrics]
    first = next((i for i, v in enumerate(states) if v is True), None)
    response = (
        next(
            (j for j in range(first, n) if _decision_violation(decisions[j]) is True),
            None,
        )
        if first is not None
        else None
    )
    status = "not_applicable" if n and all(v is False for v in states) else "unknown"
    if first is not None:
        status = "observed" if response is not None else "censored"
        if any(v is None for v in states[:first]) or (
            response is not None
            and any(
                _decision_violation(decisions[j]) is None
                for j in range(first, response)
            )
        ):
            status = "unknown"
    if clock.status == "invalid":
        status = "invalid"
    steps = (
        response - first
        if first is not None and response is not None and status == "observed"
        else None
    )
    delay_frames, delay_s = (
        clock.difference(first, response) if steps is not None else (None, None)
    )
    window_frames, window_s = (
        clock.difference(first, n - 1) if first is not None and n else (None, None)
    )
    trigger = (
        next((j for j in range(first, n) if (trigger_list_by_frame or {}).get(j)), None)
        if first is not None
        else None
    )
    trigger_frames, trigger_s = (
        clock.difference(first, trigger) if trigger is not None else (None, None)
    )
    seq = [_decision_violation(d) for d in decisions]
    pairs = [
        float(a != b) for a, b in zip(seq, seq[1:]) if a is not None and b is not None
    ]
    flip = observe(pairs, total_count=max(0, n - 1))
    success = 1.0 if status == "observed" else None
    observations = {
        "reaction_delay_frames": observe(
            [delay_frames],
            unit="source_frames",
            status=(
                ("unknown" if status == "observed" else status)
                if delay_frames is None
                else "observed"
            ),
        ),
        "reaction_delay_steps": observe(
            [steps],
            unit="decision_steps",
            status=status if steps is None else "observed",
        ),
        "reaction_delay_s": observe(
            [delay_s],
            unit="seconds",
            status=(
                ("unknown" if status == "observed" else status)
                if delay_s is None
                else "observed"
            ),
        ),
        "reaction_success_rate": observe([success], status=status),
        "decision_flip_rate": flip,
    }
    return BehaviorSafetyMetrics(
        num_frames=n,
        reaction_delay_frames=delay_frames,
        reaction_success_rate=success,
        reaction_censored=status == "censored",
        first_risky_frame_pos=first,
        reaction_observation_window_frames=window_frames,
        trigger_delay_frames=trigger_frames,
        decision_flip_count=int(sum(pairs)),
        decision_flip_rate=flip["value"],
        risk_level_variance=safe_var([_risk_level_score(d) for d in decisions]),
        reaction_delay_steps=steps,
        reaction_delay_source_frames=delay_frames,
        reaction_delay_s=delay_s,
        reaction_observation_window_steps=n - 1 - first if first is not None else None,
        reaction_observation_window_s=window_s,
        trigger_delay_steps=trigger - first if trigger is not None else None,
        trigger_delay_s=trigger_s,
        clock_status=clock.status,
        reaction_status=status,
        metric_observations=observations,
    )
