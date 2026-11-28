import argparse
import csv
from collections import defaultdict
from pathlib import Path

from .io_utils import load_json, write_csv
import json
import math
import sqlite3
import uuid
from .io_utils import write_json
from .aggregation_identity import row_identity, load_selection
from ..application.call_identity import semantic_hash
from ..evaluation.request_latency import pooled_request_latency
from ..evaluation.metric_observation import pool_observations
from .analysis_provenance import write_analysis_provenance


ROLLUP_FIELDS = [
    "dataset",
    "profile_name",
    "rag_variant",
    "rag_mode",
    "planning_variant",
    "llm_policy_variant",
    "frame_selection",
    "num_shards_completed",
    "num_shards_expected",
    "shard_coverage",
    "total_events",
    "total_frames",
    "candidate_frames",
    "selected_frames",
    "reactive_frames",
    "llm_calls",
    "llm_cache_hits",
    "llm_cache_misses",
    "llm_cache_hit_rate",
    "llm_attempts",
    "non_llm_frames",
    "planning_calls",
    "planning_cache_hits",
    "planning_cache_misses",
    "planning_cache_hit_rate",
    "planning_llm_attempts",
    "planning_reuse_frames",
    "planning_reuse_rate",
    "phase_transition_count",
    "risk_phase_transition_rate",
    "rag_cache_hits",
    "rag_cache_misses",
    "rag_cache_hit_rate",
    "llm_error_count",
    "timeout_count",
    "connection_error_count",
    "rate_limit_count",
    "fallback_frame_count",
    "fallback_frame_rate",
    "llm_error_cooldown_frames",
    "llm_error_cooldown_activations",
    "llm_error_cooldown_skipped_frames",
    "rag_evidence_debounce_frames",
    "rag_evidence_change_raw_count",
    "rag_evidence_change_confirmed_count",
    "rag_evidence_change_debounced_frames",
    "grounding_refresh_debounce_frames",
    "grounding_refresh_raw_count",
    "grounding_refresh_confirmed_count",
    "grounding_refresh_debounced_frames",
    "max_reactive_api_attempts",
    "max_reactive_tokens",
    "max_planning_api_attempts",
    "max_planning_tokens",
    "reactive_request_budget_exhausted",
    "reactive_token_budget_exhausted",
    "planning_request_budget_exhausted",
    "planning_token_budget_exhausted",
    "reactive_token_overshoot",
    "planning_token_overshoot",
    "llm_budget_exhausted_frames",
    "planning_budget_exhausted_frames",
    "precision",
    "recall",
    "f1",
    "accuracy",
    "avg_underreaction_rate",
    "avg_overreaction_rate",
    "avg_reaction_delay_frames",
    "avg_reaction_delay_source_frames",
    "avg_reaction_delay_steps",
    "avg_reaction_delay_s",
    "avg_decision_flip_rate",
    "reactive_llm_call_rate",
    "reactive_llm_attempt_rate",
    "planning_call_rate",
    "non_llm_frame_rate",
    "reactive_total_tokens",
    "planning_total_tokens",
    "reactive_latency_ms_p50",
    "reactive_latency_ms_p95",
    "planning_latency_ms_p50",
    "planning_latency_ms_p95",
    "retrieval_coverage",
    "evidence_usage_rate",
    "grounded_decision_rate",
    "hallucinated_citation_rate",
    "raw_invalid_citation_attempt_rate",
    "output_invalid_citation_frame_rate",
    "citation_precision",
    "avg_evidence_per_frame",
]


ROLLUP_FIELDS += [
    "mode",
    "baseline_variant",
    "use_profile_learner",
    "method_version",
    "metric_version",
    "aggregation_identity_hash",
    "aggregation_status",
    "technical_complete",
    "evaluation_valid",
    "claim_supported",
    "selected_sample_count",
    "expected_sample_count",
    "executed_sample_count",
    "sample_coverage",
    "metric_observations_json",
    "request_latency_json",
    "source_run_dirs_json",
]


def _read_csv(path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _number(value):
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (ValueError, TypeError):
        return None
    return value if math.isfinite(value) else None


def _true(value):
    return value is True or str(value).lower() in {"true", "1"}


def _weighted_mean(rows, metric, weight="total_frames"):
    pairs = [(_number(r.get(metric)), _number(r.get(weight))) for r in rows]
    pairs = [(v, w) for v, w in pairs if v is not None and w is not None and w > 0]
    return sum(v * w for v, w in pairs) / sum(w for _, w in pairs) if pairs else None


def _group_key(row):
    try:
        return ("verified", row_identity(row)["sha256"])
    except ValueError:
        # Legacy descriptive rows are never merged by empty method fields.
        fields = [
            "dataset",
            "mode",
            "profile_name",
            "baseline_variant",
            "use_profile_learner",
            "method_version",
            "metric_version",
            "repeat_seed",
            "episode_order_seed",
            "planning_variant",
            "rag_variant",
            "rag_mode",
            "llm_policy_variant",
            "frame_selection",
        ]
        return (
            "legacy_unverified",
            semantic_hash({k: row.get(k) for k in fields}),
            str(row.get("run_dir") or row.get("job_id") or semantic_hash(row)),
        )


def _latency_records(rows):
    records = []
    unavailable = 0
    for row in rows:
        path = Path(row["run_dir"]) / "requests.sqlite"
        if not path.is_file():
            unavailable += 1
            continue
        db = sqlite3.connect("file:" + str(path) + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            owner = db.execute("SELECT run_id FROM owner").fetchone()
            columns = {r[1] for r in db.execute("PRAGMA table_info(attempts)")}
            projection = "attempt_id,context,phase,state,latency_ms" + (
                ",latency_status" if "latency_status" in columns else ""
            )
            if owner is None:
                raise ValueError("Raw request ledger has no owner")
            if row.get("run_id") not in (None, "", owner["run_id"]):
                raise ValueError("Raw request ledger owner differs from row")
            for item in db.execute("SELECT " + projection + " FROM attempts"):
                r = dict(item)
                r["run_id"] = owner["run_id"]
                r.setdefault(
                    "latency_status",
                    (
                        "observed"
                        if r.get("latency_ms", 0) > 0
                        and r.get("state") not in {"prepared", "dispatch_started"}
                        else "unknown"
                    ),
                )
                records.append(r)
        finally:
            db.close()
    return records, unavailable


def _rollup_group(rows):
    if not rows:
        raise ValueError("Empty shard group")
    identities = [row_identity(r) for r in rows]
    identity = identities[0]
    if any(i != identity for i in identities):
        raise ValueError(
            "Cannot merge different method/config/protocol/metric/model/seed identities"
        )
    seen = set()
    selected = set()
    executed = set()
    for row in rows:
        if not _true(row.get("execution_valid")) or not _true(
            row.get("technical_complete")
        ):
            raise ValueError("Failed or incomplete run cannot be a completed shard")
        if any(_true(row.get(k)) for k in ("dry_run", "inspect_only", "pilot")):
            raise ValueError("Pilot/dry-run/inspect cannot be a completed shard")
        manifest, slot = load_selection(row, identity)
        if slot in seen:
            raise ValueError("Duplicate shard slot")
        seen.add(slot)
        ids = set(manifest["selected_ids"])
        if ids & selected:
            raise ValueError("Overlapping shard sample identities")
        selected.update(ids)
        executed.update(manifest["executed_ids"])
    target = set(range(identity["target_start_index"], identity["target_end_index"]))
    if not selected <= target:
        raise ValueError("Shard sample outside declared target")
    complete = seen == set(identity["expected_slots"]) and selected == target
    first = rows[0]
    out = {
        k: first.get(k)
        for k in (
            "dataset",
            "mode",
            "profile_name",
            "baseline_variant",
            "use_profile_learner",
            "rag_variant",
            "rag_mode",
            "planning_variant",
            "llm_policy_variant",
            "frame_selection",
        )
    }
    counts = [
        "total_events",
        "total_frames",
        "candidate_frames",
        "selected_frames",
        "reactive_frames",
        "llm_calls",
        "llm_cache_hits",
        "llm_cache_misses",
        "llm_attempts",
        "non_llm_frames",
        "planning_calls",
        "planning_cache_hits",
        "planning_cache_misses",
        "planning_llm_attempts",
        "planning_reuse_frames",
        "phase_transition_count",
        "rag_cache_hits",
        "rag_cache_misses",
        "llm_error_count",
        "timeout_count",
        "connection_error_count",
        "rate_limit_count",
        "fallback_frame_count",
        "llm_error_cooldown_activations",
        "llm_error_cooldown_skipped_frames",
        "rag_evidence_change_raw_count",
        "rag_evidence_change_confirmed_count",
        "rag_evidence_change_debounced_frames",
        "grounding_refresh_raw_count",
        "grounding_refresh_confirmed_count",
        "grounding_refresh_debounced_frames",
        "max_reactive_api_attempts",
        "max_reactive_tokens",
        "max_planning_api_attempts",
        "max_planning_tokens",
        "reactive_token_overshoot",
        "planning_token_overshoot",
        "llm_budget_exhausted_frames",
        "planning_budget_exhausted_frames",
        "reactive_total_tokens",
        "planning_total_tokens",
    ]
    for field in counts:
        values = [_number(r.get(field)) for r in rows]
        if any(v is not None and (v < 0 or not v.is_integer()) for v in values):
            raise ValueError("Invalid count field: " + field)
        out[field] = int(sum(v for v in values if v is not None))

    def ratio(a, b):
        return a / b if b else None

    for prefix in ("llm", "planning", "rag"):
        out[prefix + "_cache_hit_rate"] = ratio(
            out[prefix + "_cache_hits"],
            out[prefix + "_cache_hits"] + out[prefix + "_cache_misses"],
        )
    for name, num, den in [
        ("planning_reuse_rate", "planning_reuse_frames", "reactive_frames"),
        ("risk_phase_transition_rate", "phase_transition_count", "reactive_frames"),
        ("fallback_frame_rate", "fallback_frame_count", "reactive_frames"),
        ("reactive_llm_call_rate", "llm_calls", "reactive_frames"),
        ("reactive_llm_attempt_rate", "llm_attempts", "reactive_frames"),
        ("planning_call_rate", "planning_calls", "reactive_frames"),
        ("non_llm_frame_rate", "non_llm_frames", "reactive_frames"),
    ]:
        out[name] = ratio(out[num], out[den])
    for name in (
        "llm_error_cooldown_frames",
        "rag_evidence_debounce_frames",
        "grounding_refresh_debounce_frames",
    ):
        out[name] = max((_number(r.get(name)) or 0 for r in rows), default=0)
    for name in (
        "reactive_request_budget_exhausted",
        "reactive_token_budget_exhausted",
        "planning_request_budget_exhausted",
        "planning_token_budget_exhausted",
    ):
        out[name] = any(_true(r.get(name)) for r in rows)
    # Recompute classification ratios from actual sufficient statistics.
    confusion = [
        load_json(Path(r["run_dir"]) / "summary.json").get("confusion_matrix")
        for r in rows
    ]
    keys = ("tp", "fp", "fn", "tn")
    if all(
        isinstance(c, dict) and all(type(c.get(k)) is int and c[k] >= 0 for k in keys)
        for c in confusion
    ):
        cm = {k: sum(c[k] for c in confusion) for k in keys}
        out["precision"] = ratio(cm["tp"], cm["tp"] + cm["fp"])
        out["recall"] = ratio(cm["tp"], cm["tp"] + cm["fn"])
        out["f1"] = ratio(2 * cm["tp"], 2 * cm["tp"] + cm["fp"] + cm["fn"])
        out["accuracy"] = ratio(cm["tp"] + cm["tn"], sum(cm.values()))
    else:
        for name in ("precision", "recall", "f1", "accuracy"):
            out[name] = None
    metric_observations = {}
    for field in (
        "avg_underreaction_rate",
        "avg_overreaction_rate",
        "avg_reaction_delay_frames",
        "avg_reaction_delay_source_frames",
        "avg_reaction_delay_steps",
        "avg_reaction_delay_s",
        "avg_decision_flip_rate",
        "retrieval_coverage",
        "evidence_usage_rate",
        "grounded_decision_rate",
        "hallucinated_citation_rate",
        "raw_invalid_citation_attempt_rate",
        "output_invalid_citation_frame_rate",
        "citation_precision",
        "avg_evidence_per_frame",
    ):
        observations = []
        for r in rows:
            raw = (
                r.get("metric_observations") or r.get("metric_observations_json") or {}
            )
            raw = json.loads(raw) if isinstance(raw, str) else raw
            observation = raw.get(field)
            if observation:
                observations.append(observation)
        pooled = pool_observations(observations)
        out[field] = pooled["value"]
        metric_observations[field] = pooled
    raw_latency, unavailable = _latency_records(rows)
    latency = {}
    for context in ("reactive", "planning", "retrieval", "all"):
        result = pooled_request_latency(
            [r for r in raw_latency if context == "all" or r["context"] == context]
        )
        if unavailable:
            result["status"] = "not_computable"
            result["p50_ms"] = result["p95_ms"] = None
            result["reason"] = "one or more shards have no raw request samples"
        latency[context] = result
        if context in ("reactive", "planning"):
            out[context + "_latency_ms_p50"] = result["p50_ms"]
            out[context + "_latency_ms_p95"] = result["p95_ms"]
    out.update(
        method_version=identity["method_version"],
        metric_version=identity["metric_version"],
        aggregation_identity_hash=identity["sha256"],
        aggregation_status="complete" if complete else "incomplete",
        technical_complete=complete,
        evaluation_valid=complete
        and bool(target)
        and all(_true(r.get("evaluation_valid")) for r in rows),
        claim_supported=False,
        num_shards_completed=len(seen),
        num_shards_expected=len(identity["expected_slots"]),
        shard_coverage=len(seen) / len(identity["expected_slots"]),
        selected_sample_count=len(selected),
        expected_sample_count=len(target),
        executed_sample_count=len(executed),
        sample_coverage=len(selected) / len(target) if target else None,
        metric_observations_json=json.dumps(metric_observations, sort_keys=True),
        request_latency_json=json.dumps(latency, sort_keys=True),
        source_run_dirs_json=json.dumps([r["run_dir"] for r in rows]),
    )
    return out


def aggregate_shards(experiment_dir, *, output_dir=None):
    root = Path(experiment_dir)
    rows = _read_csv(root / "aggregate_summary.csv")
    if not rows:
        raise SystemExit("aggregate_summary.csv not found or empty: " + str(root))
    destination = (
        Path(output_dir)
        if output_dir is not None
        else Path(__file__).resolve().parents[3]
        / "analysis_outputs"
        / ("shards_metrics_v2_" + uuid.uuid4().hex)
    )
    destination.mkdir(parents=True, exist_ok=False)
    groups = defaultdict(list)
    rejected = []
    for row in rows:
        try:
            row_identity(row)
        except ValueError as exc:
            rejected.append(
                {
                    "job_id": row.get("job_id"),
                    "run_dir": row.get("run_dir"),
                    "reason": str(exc),
                }
            )
            continue
        groups[_group_key(row)].append(row)
    out = []
    for key, group in sorted(groups.items()):
        try:
            out.append(_rollup_group(group))
        except (ValueError, OSError, sqlite3.Error) as exc:
            rejected.append(
                {
                    "aggregation_identity": key,
                    "reason": str(exc),
                    "run_dirs": [r.get("run_dir") for r in group],
                }
            )
    write_csv(destination / "shard_rollup_summary.csv", out, fieldnames=ROLLUP_FIELDS)
    write_json(
        destination / "shard_rollup_rejections.json",
        {
            "rejected": rejected,
            "accepted_groups": len(out),
            "scope": "legacy rows never implicitly merged; technical completion is separate from evaluation/scientific support",
        },
    )
    write_analysis_provenance(
        destination,
        [
            {"job_id": r.get("job_id"), "run_dir": r.get("run_dir")}
            for r in rows
            if r.get("run_dir")
        ],
    )
    print("Shard analysis saved to: " + str(destination))
    return out


def main():
    parser = argparse.ArgumentParser(
        description="Aggregate identity-verified disjoint shards and raw request quantiles."
    )
    parser.add_argument("--experiment_dir", required=True)
    parser.add_argument("--output_dir")
    args = parser.parse_args()
    rows = aggregate_shards(args.experiment_dir, output_dir=args.output_dir)
    print("Wrote " + str(len(rows)) + " verified shard groups")


if __name__ == "__main__":
    main()
