"""Explicit valid mock inputs for regression tests of unrelated mechanisms."""

from copy import deepcopy


def planning_fixture(overrides=None):
    result = {
        "risk_forecast": {"risk_level": "unknown"},
        "recommended_strategy": {"strategy": "unknown"},
        "confidence": 0.8,
        "diagnostics": {"fallback": False},
    }
    result.update(deepcopy(overrides or {}))
    return result
