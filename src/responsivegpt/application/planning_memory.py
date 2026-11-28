import json
from .planning_schema import validate_planning_output, default_planning_output
from .planning_policy import planning_freshness, nonnegative_frame
from .call_identity import semantic_hash


class PlanningMemory:
    """
    Reactive Thread 可以读取这里的 compact planning insight。
    注意：这里只保存压缩结论，不保存长 chain-of-thought。
    """

    def __init__(self):
        self.current = default_planning_output("init")
        self.last_update_frame = None
        self.history = []
        self.context_hash = None

    def bind_identity(self, context: dict):
        """A live hint is reusable only within its original private context."""
        if not isinstance(context, dict):
            raise ValueError("Planning context must be an object")
        identity = semantic_hash(context)
        changed = self.context_hash != identity and (
            self.context_hash is not None or self.last_update_frame is not None
        )
        if changed:
            self.current = default_planning_output("private planning context changed")
            self.last_update_frame = None
            self.history.clear()
        self.context_hash = identity
        return changed

    def update(self, planning_output: dict, frame_index: int):
        validated = validate_planning_output(planning_output)
        if validated.get("diagnostics", {}).get("fallback"):
            return False
        frame_index = nonnegative_frame(frame_index)
        if frame_index is None:
            return False
        if self.last_update_frame is not None and frame_index < self.last_update_frame:
            return False
        self.current = validated
        self.last_update_frame = frame_index
        self.history.append(
            {
                "frame_index": frame_index,
                "planning": validated,
            }
        )
        if len(self.history) > 64:
            del self.history[:-64]
        return True

    def get(self) -> dict:
        return self.current

    def to_reactive_hint(self, current_frame=None, max_chars: int = 1200) -> str:
        status = self.freshness(current_frame)
        if status["state"] != "fresh":
            return ""
        p = self.current or default_planning_output("empty")
        age = status["planning_age_frames"]

        rf = p.get("risk_forecast", {})
        rs = p.get("recommended_strategy", {})
        rg = p.get("reactive_guidance", {})
        sc = p.get("staleness_control", {})

        hint = {
            "planning_age_frames": age,
            "risk_level": rf.get("risk_level"),
            "risk_trend": rf.get("risk_trend"),
            "main_risk_factors": rf.get("main_risk_factors", []),
            "metric_evidence": rf.get("metric_evidence", {}),
            "strategy": rs.get("strategy"),
            "priority": rs.get("priority"),
            "must_check": rg.get("must_check", []),
            "avoid_actions": rg.get("avoid_actions", []),
            "preferred_actions": rg.get("preferred_actions", []),
            "safety_constraints": rg.get("safety_constraints", []),
            "fast_rule_hint": rg.get("fast_rule_hint", ""),
            "valid_for_frames": sc.get("valid_for_frames"),
            "staleness_risk": sc.get("staleness_risk"),
            "confidence": p.get("confidence", 0.0),
        }

        text = json.dumps(hint, ensure_ascii=False)
        # Remove optional fields whole; never cut JSON or its freshness fields.
        for key in (
            "metric_evidence",
            "main_risk_factors",
            "must_check",
            "avoid_actions",
            "preferred_actions",
            "safety_constraints",
            "fast_rule_hint",
        ):
            if len(text) <= max_chars:
                break
            hint.pop(key, None)
            text = json.dumps(hint, ensure_ascii=False)
        return text if len(text) <= max_chars else ""

    def freshness(self, current_frame) -> dict:
        return planning_freshness(
            current_frame,
            self.last_update_frame,
            self.current.get("staleness_control", {}).get("valid_for_frames"),
        )

    def admission(self, current_frame, *, enabled=True, peek=True) -> dict:
        status = self.freshness(current_frame)
        reason = (
            "planning_disabled"
            if not enabled
            else "planning_peek_disabled" if not peek else ""
        )
        if not reason and status["state"] != "fresh":
            reason = status["state"]
        return {**status, "hint_admitted": not reason, "suppression_reason": reason}

    def is_stale(self, current_frame: int) -> bool:
        return self.freshness(current_frame)["state"] != "fresh"
