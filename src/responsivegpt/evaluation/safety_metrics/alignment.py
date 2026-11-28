from .base import LLMPhysicsAlignment
from .utils import safe_mean, safe_max
from ..metric_observation import (
    finite,
    observe,
    physical_risk_state,
    decision_is_observed,
)


def llm_risk_level_to_score(decision):
    if not decision_is_observed(decision):
        return None
    return {"low": 1.0, "medium": 2.0, "high": 3.0}.get(decision.get("risk_level"))


def physics_risk_index_to_score(value):
    return 1 + 2 * max(0, min(1, value)) if finite(value) else None


def compute_llm_physics_alignment(frame_metrics_list, decision_list):
    n = max(len(frame_metrics_list), len(decision_list))
    matches = []
    over = []
    under = []
    errors = []
    violations = []
    risk_values = []
    for i in range(n):
        m = frame_metrics_list[i] if i < len(frame_metrics_list) else None
        d = decision_list[i] if i < len(decision_list) else {}
        actual = physical_risk_state(m)
        score = llm_risk_level_to_score(d)
        predicted = score == 3 if score is not None else None
        violation = d.get("is_potential_violation") if decision_is_observed(d) else None
        violations.append(float(violation) if type(violation) is bool else None)
        if actual is not None and predicted is not None:
            matches.append(float(actual == predicted))
            over.append(float(predicted and not actual))
            under.append(float(not predicted and actual))
        else:
            matches.append(None)
            over.append(None)
            under.append(None)
        risk = getattr(m, "physical_risk_index", None)
        risk_values.append(risk)
        phy_score = physics_risk_index_to_score(risk)
        errors.append(
            abs(score - phy_score)
            if score is not None and phy_score is not None
            else None
        )
    obs = {
        key: observe(value, total_count=n)
        for key, value in [
            ("alignment_accuracy", matches),
            ("overreaction_rate", over),
            ("underreaction_rate", under),
            ("mean_risk_level_error", errors),
            ("llm_violation_rate", violations),
        ]
    }
    return LLMPhysicsAlignment(
        num_frames=n,
        llm_violation_rate=obs["llm_violation_rate"]["value"],
        avg_physical_risk_index=safe_mean(risk_values),
        max_physical_risk_index=safe_max(risk_values),
        alignment_accuracy=obs["alignment_accuracy"]["value"],
        overreaction_rate=obs["overreaction_rate"]["value"],
        underreaction_rate=obs["underreaction_rate"]["value"],
        mean_risk_level_error=obs["mean_risk_level_error"]["value"],
        metric_observations=obs,
    )
