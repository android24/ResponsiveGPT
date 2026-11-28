"""Prompt-admission telemetry, not a measure of causal planning benefit."""

from collections import Counter

from ..application.planning_policy import PLANNING_POLICY_VERSION, hint_metadata_is_fresh


def compute_planning_freshness_metrics(records: list[dict], *, enabled: bool) -> dict:
    native = [row for row in records if row.get("decision_source") in {"llm", "llm_cache_hit"}]
    injected = [row for row in native if row.get("decision", {}).get("_planning_hint_used")]
    invalid = [row for row in injected if not hint_metadata_is_fresh(
        row.get("planning_admission"), row.get("scene", {}).get("frame_index"))]
    return {
        "protocol": PLANNING_POLICY_VERSION,
        "scope": "evaluation_frames_and_successful_native_decisions",
        "planning_enabled": enabled,
        "evaluation_frames": len(records),
        "state_distribution": dict(Counter(row.get("planning_admission", {}).get("state", "unrecorded")
                                            for row in records)),
        "hint_admitted_frames": sum(bool(row.get("planning_hint")) for row in records),
        "suppression_reason_distribution": dict(Counter(
            row["planning_admission"]["suppression_reason"] for row in records
            if row.get("planning_admission", {}).get("suppression_reason"))),
        "expired_hint_suppressed_frames": sum(
            row.get("planning_admission", {}).get("state") == "stale" and not row.get("planning_hint")
            for row in records),
        "refresh_due_frames": sum(bool(row.get("planning_refresh", {}).get("due")) for row in records),
        "refresh_blocked_reason_distribution": dict(Counter(
            row["planning_refresh"]["blocked_reason"] for row in records
            if row.get("planning_refresh", {}).get("due") and row["planning_refresh"].get("blocked_reason"))),
        "successful_native_decisions": len(native),
        "native_hint_injected_decisions": len(injected),
        "native_invalid_hint_injections": len(invalid),
        "native_hint_injection_rate": len(injected) / len(native) if native else None,
        "native_invalid_hint_injection_rate": len(invalid) / len(injected) if injected else None,
        "causal_planning_benefit_available": False,
    }
