"""Source-frame freshness and bounded refresh policy for slow planning."""

import math


PLANNING_POLICY_VERSION = "planning_fresh_only_source_frames_v1"


def nonnegative_frame(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
        return int(number) if math.isfinite(number) and number >= 0 and number.is_integer() else None
    except (TypeError, ValueError, OverflowError):
        return None


def planning_policy(args) -> dict:
    return {
        "protocol": PLANNING_POLICY_VERSION,
        "clock": "source_frame_index",
        "expiry_boundary": "age_greater_than_valid_for_frames",
        "expired_hint_policy": "suppress_without_extending_validity",
        "refresh_clock": "elapsed_since_last_attempt",
        "enabled": bool(getattr(args, "use_planning_thread", 0)),
        "peek": bool(getattr(args, "planning_peek", 1)),
        "mode": str(getattr(args, "planning_mode", "interval_risk") or "interval_risk"),
        "interval_frames": int(getattr(args, "planning_interval", 20)),
        "min_gap_frames": int(getattr(args, "planning_min_gap", 10)),
        "risk_threshold": float(getattr(args, "planning_risk_threshold", 0.45)),
    }


def planning_freshness(current_frame, last_update_frame, valid_for_frames) -> dict:
    current = nonnegative_frame(current_frame)
    updated = nonnegative_frame(last_update_frame)
    validity = nonnegative_frame(valid_for_frames)
    age = current - updated if current is not None and updated is not None else None
    if last_update_frame is None:
        state = "missing"
    elif age is None or age < 0:
        state = "invalid_clock"
    elif validity is None:
        state = "invalid_validity"
    else:
        state = "fresh" if age <= validity else "stale"
    return {"protocol": PLANNING_POLICY_VERSION, "state": state,
            "current_frame": current, "last_update_frame": updated,
            "planning_age_frames": age, "valid_for_frames": validity}


def hint_metadata_is_fresh(metadata, current_frame) -> bool:
    if not isinstance(metadata, dict) or metadata.get("protocol") != PLANNING_POLICY_VERSION:
        return False
    actual = planning_freshness(current_frame, metadata.get("last_update_frame"),
                                metadata.get("valid_for_frames"))
    return (metadata.get("hint_admitted") is True and actual["state"] == "fresh"
            and all(metadata.get(key) == value for key, value in actual.items()))


def planning_refresh_decision(*, enabled, runnable, mode, current_frame, last_attempt_frame,
                              interval, min_gap, risk_due, stale_due, phase_changed,
                              risk_phase, call_budget_exhausted, api_budget_exhausted) -> dict:
    current = nonnegative_frame(current_frame)
    last = nonnegative_frame(last_attempt_frame)
    elapsed = current - last if current is not None and last is not None else None
    reasons = []
    blocked = ""
    if not enabled:
        blocked = "planning_disabled"
    elif not runnable:
        blocked = "planning_not_executed"
    elif current is None or (last_attempt_frame is not None and (elapsed is None or elapsed < 0)):
        blocked = "invalid_source_clock"
    elif mode not in {"interval", "risk", "interval_risk"}:
        raise ValueError(f"Unknown planning mode: {mode}")
    elif last_attempt_frame is None:
        reasons.append("first_frame")
    else:
        if mode in {"interval", "interval_risk"} and interval > 0 and elapsed >= interval:
            reasons.append("interval_due")
        if mode in {"risk", "interval_risk"} and risk_due:
            reasons.append("risk_due")
        if mode == "interval_risk":
            if stale_due:
                reasons.append("stale_due")
            if phase_changed:
                reasons.append(f"phase_changed:{risk_phase}")
    if reasons:
        if call_budget_exhausted:
            blocked = "planning_call_budget_exhausted"
        elif api_budget_exhausted:
            blocked = "planning_api_budget_exhausted"
        elif elapsed is not None and elapsed < min_gap:
            blocked = "planning_min_gap"
    return {"due": bool(reasons), "allowed": bool(reasons) and not blocked,
            "blocked_reason": blocked, "refresh_reasons": reasons,
            "elapsed_since_last_attempt_frames": elapsed,
            "effective_interval_frames": interval, "effective_min_gap_frames": min_gap}
