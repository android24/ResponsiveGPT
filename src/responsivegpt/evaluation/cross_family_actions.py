"""Paired method effects across two backbones on the same frozen action tasks."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random
from statistics import mean

from .action_benchmark import evaluate_actions, validate_labels
from ..application.action_contract import ACTION_INPUT_PROTOCOL
from ..experiments.import_dilu_seed import write_artifact


def _generation(artifact, *, family):
    expected_variant = {"full": "responsivegpt_full", "dilu": "dilu_style_memory"}
    if set(artifact.get("methods", {})) != set(expected_variant):
        raise ValueError("Cross-family evaluation requires exactly full and dilu method arms")
    if artifact.get("comparison_scope") != "controlled_fixed_cadence_action_quality_not_trigger_efficiency":
        raise ValueError("Use shared-endpoint replay exports, not simulator or reconstructed predictions")
    generations = set()
    for method, rows in artifact["methods"].items():
        if rows.get("baseline_variant") != expected_variant[method] or not rows.get("runs"):
            raise ValueError("Method implementation or generation provenance is missing")
        for run in rows["runs"]:
            generation = run.get("generation", {})
            model = generation.get("model", "")
            transport = generation.get("transport")
            if generation.get("fallback_model") or not generation.get("endpoint_host"):
                raise ValueError("Cross-family arms require one frozen provider/model without fallback")
            if family == "gpt":
                valid = model.startswith("gpt-") and transport == "openai_chat"
            else:
                valid = (model.startswith("claude-") and transport == "anthropic_messages"
                         and generation.get("thinking_mode_requested") == "disabled"
                         and generation.get("seed") is None and generation.get("seed_supported") is False)
            if not valid:
                raise ValueError("Backbone family, transport or thinking/seed declaration mismatch")
            generations.add((model, generation["endpoint_host"], transport,
                             generation.get("thinking_mode_requested"), generation.get("seed")))
    if len(generations) != 1:
        raise ValueError("Methods within a family use different backbones or generation controls")
    return dict(zip(("model", "endpoint_host", "transport", "thinking_mode_requested", "seed"), generations.pop()))


def evaluate_cross_family(labels, gpt_predictions, claude_predictions, *, bootstrap_samples=2000, seed=20261023):
    tasks = validate_labels(labels)
    inputs = {"gpt": gpt_predictions, "claude": claude_predictions}
    if (gpt_predictions.get("bundle_sha256") != claude_predictions.get("bundle_sha256")
            or not gpt_predictions.get("bundle_sha256")
            or gpt_predictions.get("action_input_protocol") != ACTION_INPUT_PROTOCOL
            or gpt_predictions.get("action_input_protocol") != claude_predictions.get("action_input_protocol")
            or gpt_predictions.get("historical_unversioned_inputs") is not False
            or claude_predictions.get("historical_unversioned_inputs") is not False):
        raise ValueError("Cross-family exports must share the exact versioned frozen task bundles")
    generation = {family: _generation(data, family=family) for family, data in inputs.items()}
    if generation["gpt"]["endpoint_host"] != generation["claude"]["endpoint_host"]:
        raise ValueError("This controlled comparison requires the same API provider")
    memories = set()
    for data in inputs.values():
        for run in data["methods"]["dilu"]["runs"]:
            digest, embedding = run.get("dilu_memory_sha256"), run.get("dilu_embedding")
            if not digest or not isinstance(embedding, dict) or not embedding.get("model_digest"):
                raise ValueError("Cross-family DiLu exports require frozen seed and embedding provenance")
            memories.add((digest, json.dumps(embedding, sort_keys=True)))
    if len(memories) != 1:
        raise ValueError("Cross-family comparison changed the initial DiLu memory or embedding model")
    for method in ("full", "dilu"):
        controls = []
        for data in inputs.values():
            rows = {}
            for run in data["methods"][method]["runs"]:
                key = (run.get("dataset"), run.get("profile"))
                digest = run.get("method_controls_sha256")
                if (not all(key) or key in rows or not digest
                        or run.get("method_controls_version") != "action_comparison_controls_v1"):
                    raise ValueError("Missing or duplicate frozen execution controls")
                rows[key] = digest
            controls.append(rows)
        if controls[0] != controls[1]:
            raise ValueError("Cross-family comparison changed method settings, source code or knowledge/profile assets")
    # Existing action validation checks observation hashes, explicit action IDs and duplicates.
    reports = {family: evaluate_actions(labels, data, reference_method="dilu",
                                       bootstrap_samples=bootstrap_samples, seed=seed)
               for family, data in inputs.items()}
    full_coverage = all(report["all_methods_full_coverage"] for report in reports.values())
    result = {"schema_version": "cross_family_action_evaluation_v1", "generation": generation,
              "all_four_arms_full_coverage": full_coverage, "formal_model_family_generalization_proven": False,
              "inference_status": "paired_descriptive_ci" if full_coverage else "blocked_missing_predictions",
              "conditions": [], "family_reports": reports,
              "scope": "two_tested_backbones_shared_action_quality_not_universal_family_or_causal_safety",
              "limitations": ["Two individual models do not isolate a pure model-family causal effect",
                              "Provider labels do not verify immutable underlying model weights",
                              "GPT seed support and Claude lack of a sampling seed remain disclosed",
                              "Intervals condition on fitted systems and frozen memory; no retraining inside bootstrap"]}
    if not full_coverage:
        for report in reports.values():
            for condition in report["conditions"]:
                for paired in condition["paired"]:
                    paired.update(recording_cluster_bootstrap_ci95=None,
                                  inference_status="blocked_missing_cross_family_predictions")
        return result
    predictions = {family: {method: {row["task_id"]: row["action_id"] for row in artifact["predictions"]}
                            for method, artifact in data["methods"].items()} for family, data in inputs.items()}
    groups = defaultdict(lambda: defaultdict(list))
    for task_id, task in tasks.items():
        accepted = task["acceptable_actions"]
        effects = {family: int(rows["full"][task_id] in accepted) - int(rows["dilu"][task_id] in accepted)
                   for family, rows in predictions.items()}
        groups[(task["dataset"], task["profile"])][task["recording_id"]].append(effects)
    rng = random.Random(seed)
    for (dataset, profile), recordings in sorted(groups.items()):
        values = [{family: mean(row[family] for row in rows) for family in inputs}
                  for _, rows in sorted(recordings.items())]
        differences = [row["claude"] - row["gpt"] for row in values]
        ci = None
        if len(values) >= 2:
            draws = sorted(mean(rng.choices(differences, k=len(values))) for _ in range(bootstrap_samples))
            ci = [draws[int(.025 * (bootstrap_samples - 1))], draws[int(.975 * (bootstrap_samples - 1))]]
        result["conditions"].append({"dataset": dataset, "profile": profile, "recordings": len(values),
            "method_effect": {family: mean(row[family] for row in values) for family in inputs},
            "effect_definition": "full_minus_dilu_acceptable_action_rate_recording_macro",
            "claude_minus_gpt_method_effect": mean(differences),
            "recording_cluster_bootstrap_ci95": ci, "bootstrap_samples": bootstrap_samples, "seed": seed,
            "inference_status": "paired_descriptive_ci" if ci is not None else "insufficient_recordings"})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels_json", required=True)
    parser.add_argument("--gpt_predictions_json", required=True)
    parser.add_argument("--claude_predictions_json", required=True)
    parser.add_argument("--output_json", required=True)
    args = parser.parse_args()
    paths = [args.labels_json, args.gpt_predictions_json, args.claude_predictions_json]
    contents = [Path(path).read_bytes() for path in paths]
    result = evaluate_cross_family(*(json.loads(content) for content in contents))
    result["source_sha256"] = {str(path): hashlib.sha256(content).hexdigest() for path, content in zip(paths, contents)}
    write_artifact(args.output_json, result)
    print(json.dumps({k: result[k] for k in ("all_four_arms_full_coverage", "inference_status")}))
    if not result["all_four_arms_full_coverage"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
