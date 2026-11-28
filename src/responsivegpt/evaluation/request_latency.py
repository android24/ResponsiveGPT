"""Exact nearest-rank quantiles over unique measured local request durations."""

import math
from .metric_observation import finite

LATENCY_VERSION = "request_latency_v2_nearest_rank"


def nearest_rank(values, q):
    if not 0 < q <= 1:
        raise ValueError("Quantile must be in (0,1]")
    values = sorted(v for v in values if finite(v) and v >= 0)
    return values[max(0, math.ceil(q * len(values)) - 1)] if values else None


def pooled_request_latency(records):
    unique = {}
    for record in records:
        key = (record.get("run_id"), record.get("attempt_id"))
        if not all(isinstance(v, str) and v for v in key):
            raise ValueError("Latency needs run_id and attempt_id")
        comparable = {
            k: record.get(k)
            for k in ("latency_ms", "latency_status", "state", "context", "phase")
        }
        if key in unique and {k: unique[key].get(k) for k in comparable} != comparable:
            raise ValueError("Conflicting duplicate attempt latency")
        unique[key] = record
    valid = []
    unknown = censored = 0
    outcomes = {}
    for r in unique.values():
        state = r.get("state")
        outcomes[state] = outcomes.get(state, 0) + 1
        if (
            r.get("latency_status") == "observed"
            and finite(r.get("latency_ms"))
            and r["latency_ms"] >= 0
            and state not in {"prepared", "dispatch_started"}
        ):
            valid.append(r["latency_ms"])
        elif r.get("latency_status") == "censored":
            censored += 1
        else:
            unknown += 1
    total = len(unique)
    return {
        "latency_version": LATENCY_VERSION,
        "status": (
            "observed"
            if valid and len(valid) == total
            else "observed_partial" if valid else "not_computable"
        ),
        "p50_ms": nearest_rank(valid, 0.5),
        "p95_ms": nearest_rank(valid, 0.95),
        "valid_count": len(valid),
        "total_count": total,
        "unknown_count": unknown,
        "censored_count": censored,
        "coverage": len(valid) / total if total else None,
        "outcomes": outcomes,
        "reason": None if valid else "no measured duration for an ended request",
        "population": "unique local ended requests with measured elapsed duration, including failures; unmeasured/censored reported separately",
    }
