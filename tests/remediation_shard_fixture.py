"""Synthetic structural run artifacts; never independent driving evidence."""

import csv
import hashlib
import json
from pathlib import Path

from responsivegpt.application.call_identity import semantic_hash
from responsivegpt.evaluation.run_logger import RunLogger
from responsivegpt.evaluation.metric_observation import METRIC_VERSION
from responsivegpt.experiments.aggregation_identity import build_aggregation_identity
from responsivegpt.experiments.selection_manifest import (
    SelectionConfig,
    build_selection_manifest,
    manifest_hash,
)
from responsivegpt.infrastructure.atomic_io import atomic_json, append_json_record


def shard_row(
    root,
    slot,
    *,
    count=4,
    num_shards=2,
    changes=None,
    latencies=(),
    partition=None,
    source_range=None
):
    root = Path(root)
    root.mkdir(exist_ok=True, parents=True)
    source = root / "source.csv"
    source.write_text("recordingId\n" + "".join(str(i) + "\n" for i in range(count)))
    values = {
        "dataset": "highd",
        "mode": "episode",
        "profile_name": "balanced",
        "baseline_variant": "responsivegpt_full",
        "use_profile_learner": 0,
        "start_index": 0,
        "end_index": None,
        "shard_id": slot,
        "num_shards": num_shards,
        "limit": 0,
        "episode_order_seed": 0,
        "repeat_seed": 0,
        "source_frame_rate_hz": 25,
    }
    if source_range is not None:
        values.update(
            start_index=source_range[0],
            end_index=source_range[1],
            shard_id=None,
            num_shards=None,
        )
    if partition is not None:
        values["aggregation_partition_json"] = json.dumps(partition, sort_keys=True)
    values.update(changes or {})
    config = SelectionConfig.from_mapping(values)
    run_identity = {
        "method_version": "synthetic_replay_fixture_v1",
        "source_hash": "a" * 64,
        "protocol_hash": "b" * 64,
        "model": {"model": "synthetic"},
        "initial_profile_hash": "c" * 64,
        "knowledge_hash": "d" * 64,
        "summary_hash": hashlib.sha256(source.read_bytes()).hexdigest(),
    }
    identity = build_aggregation_identity(values, run_identity, source_count=count)
    run = root / ("run_" + str(slot) + "_" + str(len(list(root.glob("run_*")))))
    logger = RunLogger(
        run_dir=str(run), identity={"role": "synthetic_aggregation_fixture"}
    )
    manifest = build_selection_manifest(
        count, config, source_sha256=run_identity["summary_hash"]
    )
    ids = config.indices(count)
    manifest.update(planned_execution_ids=ids, executed_ids=ids)
    manifest["sha256"] = manifest_hash(manifest)
    atomic_json(run / "selection_manifest.json", manifest)
    logger.write_config(
        {
            "aggregation_identity": identity,
            "summary_csv": str(source),
            "run_id": logger.run_id,
        }
    )
    if not ids:
        (run / "episode_summary.jsonl").write_text("")
    for i in ids:
        append_json_record(
            run / "episode_summary.jsonl",
            {"event_index": i, "metric_version": METRIC_VERSION},
        )
    summary = {
        "dataset": "highd",
        "mode": "episode",
        "total_events": len(ids),
        "total_frames": len(ids),
        "reactive_frames": len(ids),
        "llm_calls": 0,
        "non_llm_frames": len(ids),
        "precision": 0.0,
        "recall": 0.0,
        "f1": 0.0,
        "accuracy": 0.0,
        "llm_policy": "none",
        "selection_version": manifest["selection_version"],
        "metric_version": METRIC_VERSION,
        "aggregation_identity": identity,
        "empty_selection": not bool(ids),
        "technical_complete": True,
        "evaluation_valid": False,
        "claim_supported": False,
        "qualification_version": "execution_qualification_v1",
        "result_readiness": "ENGINEERING_ONLY",
    }
    atomic_json(run / "summary.json", summary)
    for i, value in enumerate(latencies):
        outcome = "parsed"
        if isinstance(value, tuple):
            value, outcome = value
        row = logger.ledger.prepare(
            logical_key=str(i),
            context="reactive",
            phase="synthetic",
            identity={"fixture": True},
            request={},
            reservation=100,
            model="synthetic",
        )
        logger.ledger.dispatch(row["attempt_id"])
        if outcome == "unknown":
            logger.ledger.record_unknown(
                row["attempt_id"], TimeoutError("synthetic"), latency_ms=value
            )
        else:
            logger.ledger.record_response(
                row["attempt_id"],
                {"fixture": True},
                usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                latency_ms=value,
            )
            logger.ledger.mark(row["attempt_id"], "parsed")
    run_id = logger.run_id
    logger.close()
    return {
        "run_dir": str(run),
        "run_id": run_id,
        "aggregation_identity_json": json.dumps(identity, sort_keys=True),
        "method_version": identity["method_version"],
        "metric_version": METRIC_VERSION,
        "dataset": "highd",
        "mode": "episode",
        "baseline_variant": values["baseline_variant"],
        "use_profile_learner": values["use_profile_learner"],
        "profile_name": "balanced",
        "execution_valid": True,
        "technical_complete": True,
        "evaluation_valid": False,
        "dry_run": False,
        "inspect_only": False,
        "pilot": False,
        "total_events": len(ids),
        "total_frames": len(ids),
        "llm_attempts": len(latencies),
        "shard_id": slot,
        "num_shards": num_shards,
        "reactive_latency_ms_p95": max(
            (v[0] if isinstance(v, tuple) else v for v in latencies), default=None
        ),
    }
