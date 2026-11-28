"""Semantic shard identity and independently verified sample/slot coverage."""

from dataclasses import asdict
import csv
import hashlib
import re
import json
from pathlib import Path
from ..application.call_identity import semantic_hash
from ..evaluation.metric_observation import METRIC_VERSION
from .selection_manifest import SelectionConfig, validate_selection_manifest

AGGREGATION_IDENTITY_VERSION = "aggregation_identity_v1"
SLICE_FIELDS = {"start_index", "end_index", "shard_id", "num_shards"}


def build_aggregation_identity(config, run_identity, *, source_count):
    cfg = SelectionConfig.from_mapping(config)
    declared = config.get("aggregation_partition_json")
    declared = (
        json.loads(declared) if isinstance(declared, str) and declared else declared
    )
    start, end = cfg.start_index, (
        min(source_count, cfg.end_index) if cfg.end_index is not None else source_count
    )
    if declared:
        if declared.get("kind") != "ranges" or cfg.shard_id is not None:
            raise ValueError("Unsupported declared partition")
        start, end = declared["target_start_index"], declared["target_end_index"]
        slots = [(slot["start_index"], slot["end_index"]) for slot in declared["slots"]]
        if any(type(v) is not int for pair in slots for v in pair) or any(
            a < start or b > end or a >= b for a, b in slots
        ):
            raise ValueError("Invalid range partition")
        flattened = [i for a, b in slots for i in range(a, b)]
        if len(flattened) != len(set(flattened)) or set(flattened) != set(
            range(start, end)
        ):
            raise ValueError("Range slots overlap or omit target samples")
        if (cfg.start_index, cfg.end_index) not in slots:
            raise ValueError("Run range is not a declared slot")
        expected = [f"range:{a}:{b}" for a, b in slots]
        kind = "ranges"
    else:
        kind = "modulo" if cfg.shard_id is not None else "single"
        expected = list(range(cfg.num_shards)) if kind == "modulo" else ["all"]
    semantic = {
        k: v
        for k, v in config.items()
        if k
        not in SLICE_FIELDS
        | {
            "selection_config",
            "resume_run_dir",
            "tag",
            "experiment_fingerprint",
            "selection",
        }
    }
    semantic["selection"] = {
        k: v for k, v in asdict(cfg).items() if k not in SLICE_FIELDS
    }
    identity = {
        "version": AGGREGATION_IDENTITY_VERSION,
        "metric_version": METRIC_VERSION,
        "method_version": run_identity["method_version"],
        "source_hash": run_identity["source_hash"],
        "semantic_config_hash": semantic_hash(semantic),
        "model_hash": semantic_hash(run_identity["model"]),
        "protocol_hash": run_identity["protocol_hash"],
        "profile_hash": run_identity["initial_profile_hash"],
        "knowledge_hash": run_identity["knowledge_hash"],
        "source_sha256": run_identity["summary_hash"],
        "source_count": source_count,
        "baseline_variant": config.get("baseline_variant"),
        "mode": config.get("mode"),
        "dataset": config.get("dataset"),
        "repeat_seed": config.get("repeat_seed", 0),
        "episode_order_seed": cfg.episode_order_seed,
        "partition_kind": kind,
        "target_start_index": start,
        "target_end_index": end,
        "expected_slots": expected,
    }
    identity["sha256"] = semantic_hash(identity)
    return identity


def row_identity(row):
    identity = row.get("aggregation_identity") or row.get("aggregation_identity_json")
    if isinstance(identity, str):
        try:
            identity = json.loads(identity)
        except ValueError:
            raise ValueError("Malformed aggregation identity") from None
    if (
        not isinstance(identity, dict)
        or identity.get("version") != AGGREGATION_IDENTITY_VERSION
    ):
        raise ValueError("legacy_unverified: missing required aggregation identity")
    required = {
        "method_version",
        "source_hash",
        "semantic_config_hash",
        "metric_version",
        "protocol_hash",
        "model_hash",
        "profile_hash",
        "knowledge_hash",
        "source_sha256",
        "source_count",
        "expected_slots",
        "target_start_index",
        "target_end_index",
        "partition_kind",
    }
    if not required <= identity.keys():
        raise ValueError("Incomplete aggregation identity")
    for key in (
        "source_hash",
        "semantic_config_hash",
        "protocol_hash",
        "model_hash",
        "profile_hash",
        "knowledge_hash",
        "source_sha256",
    ):
        if not isinstance(identity[key], str) or not re.fullmatch(
            "[0-9a-f]{64}", identity[key]
        ):
            raise ValueError("Invalid required identity hash: " + key)
    if not identity["method_version"] or not identity["metric_version"]:
        raise ValueError("Missing semantic version")
    if (
        any(
            type(identity[k]) is not int or identity[k] < 0
            for k in ("source_count", "target_start_index", "target_end_index")
        )
        or not identity["target_start_index"]
        <= identity["target_end_index"]
        <= identity["source_count"]
    ):
        raise ValueError("Invalid target universe")
    if (
        not isinstance(identity["expected_slots"], list)
        or not identity["expected_slots"]
        or any(type(v) not in (int, str) for v in identity["expected_slots"])
        or len(set(identity["expected_slots"])) != len(identity["expected_slots"])
    ):
        raise ValueError("Invalid expected slots")
    if identity.get("sha256") != semantic_hash(
        {k: v for k, v in identity.items() if k != "sha256"}
    ):
        raise ValueError("Aggregation identity hash mismatch")
    return identity


def load_selection(row, identity):
    root = Path(row.get("run_dir", ""))
    manifest_path = root / "selection_manifest.json"
    if not manifest_path.is_file():
        raise ValueError("Selection manifest required for shard coverage")
    selection = json.loads(manifest_path.read_text())
    validate_selection_manifest(selection, source_sha256=identity["source_sha256"])
    if selection["source_count"] != identity["source_count"]:
        raise ValueError("Source count differs from identity")
    config_path = root / "config.json"
    if not config_path.is_file():
        raise ValueError("Run config missing")
    config = json.loads(config_path.read_text())
    if config.get("aggregation_identity") != identity:
        raise ValueError("CSV identity differs from owned run config")
    source = Path(config.get("summary_csv", ""))
    if not source.is_file():
        raise ValueError("Declared selection source unavailable")
    if hashlib.sha256(source.read_bytes()).hexdigest() != identity["source_sha256"]:
        raise ValueError("Selection source changed")
    with source.open(encoding="utf-8-sig", newline="") as stream:
        if sum(1 for _ in csv.DictReader(stream)) != identity["source_count"]:
            raise ValueError("Source universe count mismatch")
    from .validate_runs import validate_run_dir

    validation = validate_run_dir(root)
    if not validation.get("execution_valid"):
        raise ValueError(
            "Shard run validation failed: "
            + "; ".join(validation["execution_failure_reasons"])
        )
    summary = json.loads((root / "summary.json").read_text())
    if (
        summary.get("dry_run")
        or summary.get("inspect_only")
        or (summary.get("profile_protocol") or {}).get("pilot_limited")
    ):
        raise ValueError("Owned run is a pilot/dry-run/inspection")
    for key in ("evaluation_valid", "technical_complete"):
        if key in summary and str(row.get(key)).lower() not in {
            str(summary[key]).lower(),
            "1" if summary[key] else "0",
        }:
            raise ValueError("Row qualification differs from owned run: " + key)
    for key in (
        "dataset",
        "mode",
        "baseline_variant",
        "metric_version",
        "method_version",
    ):
        if row.get(key) not in (None, "") and row[key] != identity.get(key):
            raise ValueError("Row semantic field differs from identity: " + key)
    if set(selection.get("executed_ids", [])) != set(
        selection.get("planned_execution_ids", [])
    ):
        raise ValueError("Run execution selection incomplete")
    cfg = selection["config"]
    if cfg["limit"]:
        raise ValueError("Pilot/limited run is not a complete shard")
    if identity["partition_kind"] == "modulo":
        slot = cfg["shard_id"]
        if cfg["num_shards"] != len(identity["expected_slots"]):
            raise ValueError("Shard count differs from frozen slots")
    elif identity["partition_kind"] == "ranges":
        slot = f"range:{cfg['start_index']}:{cfg['end_index']}"
    else:
        slot = "all"
    if slot not in identity["expected_slots"]:
        raise ValueError("Unexpected shard slot")
    return selection, slot
