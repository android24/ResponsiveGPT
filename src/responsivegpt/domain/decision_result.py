"""Response validity is separate from risk, violation and action semantics."""

from dataclasses import dataclass
import hashlib
import json
import math


class InvalidResponse(ValueError):
    def __init__(self, message, raw):
        super().__init__("invalid_response: " + message)
        self.raw = raw
        self.raw_sha256 = hashlib.sha256(
            json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str).encode()
        ).hexdigest()


@dataclass(frozen=True)
class DecisionResult:
    status: str
    native_success: bool
    raw_sha256: str
    schema_version: str = "reactive_validation_v2"


def require_finite_json(value, raw=None):
    try:
        json.dumps(value, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise InvalidResponse(
            "nonfinite or non-JSON value", value if raw is None else raw
        ) from exc


def validate_reactive_core(obj):
    if not isinstance(obj, dict):
        raise InvalidResponse("decision must be an object", obj)
    require_finite_json(obj)
    if type(obj.get("is_potential_violation")) is not bool:
        raise InvalidResponse("violation must be a boolean", obj)
    if obj.get("risk_level") not in {"low", "medium", "high", "unknown"}:
        raise InvalidResponse("risk enum missing or invalid", obj)
    c = obj.get("confidence")
    if type(c) not in (int, float) or not math.isfinite(c) or not 0 <= c <= 1:
        raise InvalidResponse("confidence missing or invalid", obj)
    # Legacy reason/rationale and evidence aliases are optional, explicit v1
    # adaptations; they never infer a risk or a traffic violation.
    for key in ("reason", "rationale", "recommended_action", "warning"):
        if key in obj and not isinstance(obj[key], str):
            raise InvalidResponse(key + " must be text", obj)
    for key in ("used_evidence_ids", "evidence_ids"):
        if key in obj and (
            not isinstance(obj[key], list)
            or any(not isinstance(x, str) for x in obj[key])
        ):
            raise InvalidResponse(key + " must be string IDs", obj)
    if "evidence_support_level" in obj and obj["evidence_support_level"] not in {
        "strong",
        "medium",
        "weak",
        "none",
    }:
        raise InvalidResponse("invalid evidence support enum", obj)
