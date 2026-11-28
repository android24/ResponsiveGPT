"""Export native action traces against a frozen task bundle, without imputation."""

import argparse
from copy import deepcopy
import json
from pathlib import Path

from ..application.action_contract import ACTION_PROTOCOL, ACTION_INPUT_PROTOCOL, canonical_hash, observation_snapshot
from ..application.baselines import artifact_sha256, recording_id_from_metadata, is_dilu_method
from .import_dilu_seed import write_artifact
from .prepare_action_annotations import load_bundle


def export_predictions(bundle_paths, runs_manifest, output_json, *, single_run_check=False):
    if Path(output_json).exists():
        raise FileExistsError(output_json)
    bundles = [load_bundle(path) for path in bundle_paths]
    tasks, conditions = {}, {}
    for bundle in bundles:
        for task in bundle["tasks"]:
            key = (task["dataset"], task["summary_sha256"], task["recording_id"],
                   task["event_index"], task["frame_index"], task["profile"])
            if key in tasks:
                raise ValueError("Overlapping task bundles")
            tasks[key] = task
            conditions[(task["dataset"], task["profile"], task["summary_sha256"])] = bundle["interval_frames"]
    runs = json.loads(Path(runs_manifest).read_text(encoding="utf-8"))["runs"]
    methods, registered, backbones = {}, set(), {}
    input_protocols = set()
    for selection in runs:
        method = selection["method"]
        if not isinstance(method, str) or not method.strip():
            raise ValueError("Explicit method identifier required")
        root = Path(selection["run_dir"])
        config = json.loads((root / "config.json").read_text(encoding="utf-8"))
        summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
        checkpoint = json.loads((root / "episode_checkpoint.json").read_text(encoding="utf-8"))
        input_protocol = checkpoint.get("action_input_protocol")
        input_protocols.add(input_protocol)
        if input_protocol not in {None, ACTION_INPUT_PROTOCOL} or len(input_protocols) > 1:
            raise ValueError("Action comparators use different or unsupported input protocols")
        if (checkpoint.get("completed") is not True or checkpoint.get("failed_events")
                or summary.get("dry_run") is not False or summary.get("inspect_only") is not False):
            raise ValueError("Only completed, non-dry, non-inspect runs can supply predictions")
        summary_hash = artifact_sha256(config["summary_csv"])
        if checkpoint.get("action_summary_sha256") != summary_hash:
            raise ValueError("Run summary differs from the identity frozen at execution")
        condition = (config["dataset"], config["profile_name"], summary_hash)
        if condition not in conditions or (method, condition) in registered:
            raise ValueError("Run does not match a frozen condition, or repeats were pooled without separate arms")
        registered.add((method, condition))
        protocol = config["baseline_protocol"]
        if config["baseline_variant"] == "responsivegpt_full":
            if not protocol.get("action_output"):
                raise ValueError("Historical risk-only full runs are not action predictions")
            interval = protocol.get("action_decision_interval_frames")
        elif is_dilu_method(config["baseline_variant"]):
            interval = protocol["dilu"]["decision_interval_frames"]
        else:
            raise ValueError("No explicit shared action contract for this comparator; do not map risk labels")
        if interval != conditions[condition]:
            raise ValueError("Decision cadence differs from the frozen action task cadence")
        generation = checkpoint.get("action_generation") or {}
        if not generation.get("model") or not generation.get("endpoint_host") or generation.get("fallback_model"):
            raise ValueError("A frozen single-backbone generation configuration is required")
        backbone = (generation["model"], generation["endpoint_host"], generation.get("seed"),
                    generation.get("transport"), generation.get("thinking_mode_requested"))
        if condition in backbones and backbone != backbones[condition]:
            raise ValueError("Action comparators use different chat backbones, providers or seeds")
        backbones[condition] = backbone
        artifact = methods.setdefault(method, {"output_contract": "explicit_discrete_action", "predictions": [], "runs": [],
                                              "baseline_variant": config["baseline_variant"]})
        if artifact["baseline_variant"] != config["baseline_variant"]:
            raise ValueError("A method arm cannot mix different baseline implementations")
        controls_protocol = deepcopy(protocol)
        if controls_protocol.get("dilu"):
            controls_protocol["dilu"].pop("decision_model", None)
        controls = {key: config.get(key) for key in (
            "input_policy", "planning_policy", "method_version", "profile_name", "feedback", "limit",
            "repeat_seed", "episode_order_seed", "ablation", "llm_call_policy", "planning_thread", "rag",
            "max_reactive_api_attempts", "max_reactive_tokens", "max_planning_api_attempts", "max_planning_tokens",
            "comparison_assets")}
        controls["baseline_protocol"] = controls_protocol
        controls["cache_enabled"] = {key: value for key, value in config.get("cache", {}).items() if key.endswith("_enabled")}
        assets = config.get("comparison_assets") or {}
        controls_version = "action_comparison_controls_v1" if (
            assets.get("source_sha256") and assets.get("initial_profile_sha256") and config.get("method_version")) else None
        seen = {r["task_id"] for r in artifact["predictions"]}
        completed = set(checkpoint["completed_event_indices"])
        with (root / "decisions.jsonl").open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                if (row.get("experiment_phase") not in (None, "evaluation")
                        or row.get("decision_source") not in {"llm", "llm_cache_hit"}
                        or row["event_index"] not in completed):
                    continue
                key = (config["dataset"], summary_hash, recording_id_from_metadata(row["metadata"]),
                       row["event_index"], row["scene"]["frame_index"], config["profile_name"])
                if key not in tasks:
                    continue
                task = tasks[key]
                if row.get("action_input_protocol") != input_protocol:
                    raise ValueError("Action trace input protocol differs from its checkpoint")
                if row.get("sequence_sha256") != task["clip_sha256"]:
                    raise ValueError("Run clip differs from the frozen annotation source")
                decision = row["decision"]
                contract = decision.get("_action_contract") or {}
                if (contract.get("version") != ACTION_PROTOCOL
                        or contract.get("origin") != "native_model_action"
                        or contract.get("source_frame_index") != task["frame_index"]
                        or contract.get("observation_sha256") != task["observation_sha256"]
                        or canonical_hash(observation_snapshot(row["scene"])) != task["observation_sha256"]
                        or contract.get("available_actions") != task["available_actions"]
                        or type(decision.get("action_id")) is not int
                        or decision["action_id"] not in task["available_actions"]):
                    raise ValueError("Native action trace/observation mismatch; no reconstruction from prose")
                if task["task_id"] in seen:
                    raise ValueError("Duplicate action prediction")
                seen.add(task["task_id"])
                artifact["predictions"].append({"task_id": task["task_id"],
                    "observation_sha256": task["observation_sha256"], "action_id": decision["action_id"]})
        artifact["runs"].append({"run_dir": str(root), "dataset": config["dataset"], "profile": config["profile_name"],
            "generation": generation,
            "dilu_memory_sha256": (protocol.get("dilu") or {}).get("memory_sha256"),
            "dilu_embedding": (protocol.get("dilu") or {}).get("embedding"),
            "method_controls_sha256": canonical_hash(controls),
            "method_controls_version": controls_version,
            "action_input_protocol": input_protocol,
            "experiment_fingerprint": config.get("experiment_fingerprint"),
            "config_sha256": artifact_sha256(root / "config.json"),
            "decisions_sha256": artifact_sha256(root / "decisions.jsonl"),
            "checkpoint_sha256": artifact_sha256(root / "episode_checkpoint.json")})
    if single_run_check and len(runs) != 1:
        raise ValueError("A single-run check cannot pool runs")
    if len(methods) < 2 and not single_run_check:
        raise ValueError("At least two explicitly named action methods required")
    for artifact in methods.values():
        artifact["run_fingerprint"] = canonical_hash(artifact["runs"])
        artifact["coverage"] = len(artifact["predictions"]) / len(tasks)
    payload = {"schema_version": "action_predictions_v1", "methods": methods,
               "action_input_protocol": next(iter(input_protocols)),
               "historical_unversioned_inputs": None in input_protocols,
               "single_run_check": single_run_check,
               "bundle_sha256": [b["bundle_sha256"] for b in bundles], "expected_tasks": len(tasks),
               "full_coverage": all(m["coverage"] == 1. for m in methods.values()),
               "comparison_scope": "controlled_fixed_cadence_action_quality_not_trigger_efficiency",
               "generation_scope": "matched_configured_backbone_provider_seed_not_identical_prompt_or_sampling_policy"}
    write_artifact(output_json, payload)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle_paths", nargs="+", required=True)
    parser.add_argument("--runs_manifest", required=True)
    parser.add_argument("--output_json", required=True)
    args = parser.parse_args()
    result = export_predictions(args.bundle_paths, args.runs_manifest, args.output_json)
    print(json.dumps({"full_coverage": result["full_coverage"], "expected_tasks": result["expected_tasks"],
                      "coverage": {k: v["coverage"] for k, v in result["methods"].items()}}, indent=2))
    if not result["full_coverage"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
