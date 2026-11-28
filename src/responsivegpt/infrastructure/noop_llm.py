"""A zero-cost LLM telemetry shim used by deterministic baselines."""

from __future__ import annotations

from contextlib import nullcontext


class _NoOpCache:
    def stats(self) -> dict:
        return {
            "enabled": False,
            "hits": 0,
            "misses": 0,
            "writes": 0,
        }


class NoOpLLM:
    """Implements runner telemetry without accepting any model request."""

    def __init__(self):
        self.cache = _NoOpCache()
        self.last_cache_hit = False

    def configure_budget(self, *_args, **_kwargs) -> None:
        return None

    def budget_status(self, _context: str) -> dict:
        return {
            "max_attempts": 0,
            "max_tokens": 0,
            "attempts": 0,
            "total_tokens": 0,
            "attempts_exhausted": False,
            "tokens_exhausted": False,
            "exhausted": False,
            "token_overshoot": 0,
        }

    def budget_exhausted(self, _context: str) -> bool:
        return False

    def usage_context(self, _name: str):
        return nullcontext()

    def phase_usage_context(self, _name: str):
        return nullcontext()

    @staticmethod
    def _percentile(values: list[float], q: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        return float(ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))) )])

    def usage_summary(self) -> dict:
        return {}

    def phase_usage_summary(self) -> dict:
        return {}

    def export_usage_state(self) -> dict:
        return {}

    def import_usage_state(self, _state: dict) -> None:
        return None

    def complete_json(self, *_args, **_kwargs) -> dict:
        raise RuntimeError("NoOpLLM cannot serve a model request")
