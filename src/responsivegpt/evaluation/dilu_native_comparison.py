"""Audit paired held-out native runs; small technical pilots are not efficacy claims."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean

from ..application.dilu_memory import DiLuMemory
from ..application.dilu_protocol import DILU_CANDIDATE_SCHEMA, UPSTREAM_COMMIT
from ..experiments.import_dilu_seed import write_artifact
from ..experiments.run_dilu_closed_loop import official_environment_config


def _load(path):
    return json.loads(Path(path).read_bytes())


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _run(path, split):
    path = Path(path)
    config, summary = _load(path / "config.json"), _load(path / "summary.json")
    args = config.get("arguments", {})
    seeds = args.get("seeds", [])
    episodes = summary.get("episodes", [])
    if (config.get("protocol") != "dilu_native_model_substitution_v1"
            or config.get("upstream_commit") != UPSTREAM_COMMIT
            or config.get("native_reference_execution") is not True
            or config.get("retrieval_backend") != "chromadb_0.3.29"
            or args.get("mode") != "llm" or args.get("split") != split
            or not seeds or any(type(s) is not int for s in seeds) or len(set(seeds)) != len(seeds)
            or summary.get("completed") is not True or len(episodes) != len(seeds)
            or [e.get("seed") for e in episodes] != seeds
            or any(e.get("status") != "completed" for e in episodes)):
        raise ValueError("Require complete real-model native runs with exact seed coverage")
    if split == "evaluation" and (args.get("reflection") is not False
                                  or summary.get("reflection_usage") is not None):
        raise ValueError("Held-out evaluation must not reflect or modify memory")
    memory_path = Path(args["memory_path"])
    memory = DiLuMemory.load(memory_path)
    memory.validate_embedding_identity()
    recipe = config.get("model_substitution", {})
    if (memory.artifact_sha256 != config.get("memory_sha256")
            or memory.artifact_sha256 != recipe.get("memory_sha256")
            or memory.embedding_spec != config.get("embedding_identity")
            or memory.embedding_spec != recipe.get("embedding")
            or config.get("chat_model") != recipe.get("driver_model")
            or recipe.get("recipe_sha256") != _sha(args["model_substitution"])
            or {k: v for k, v in recipe.items() if k != "recipe_sha256"} != _load(args["model_substitution"])):
        raise ValueError("Native memory, model or recipe identity changed")
    sources = {str(path / name): _sha(path / name) for name in ("config.json", "summary.json", "candidate_batch.json")}
    sources[str(memory_path)] = memory.artifact_sha256
    sources[args["model_substitution"]] = recipe["recipe_sha256"]
    batch = _load(path / "candidate_batch.json")
    if (batch.get("schema_version") != DILU_CANDIDATE_SCHEMA
            or batch.get("source_memory_sha256") != memory.artifact_sha256
            or batch.get("split") != split or batch.get("controller") != "llm"
            or batch.get("closed_loop") is not True or batch.get("upstream_commit") != UPSTREAM_COMMIT):
        raise ValueError("Candidate-batch schema or source memory differs from its run")
    if split == "evaluation" and batch.get("candidates") != []:
        raise ValueError("Evaluation unexpectedly produced training candidates")
    for episode in episodes:
        steps_path = path / f"seed_{episode['seed']}.steps.jsonl"
        steps = [json.loads(line) for line in steps_path.read_text().splitlines()]
        if not steps or steps != episode.get("steps") or len(steps) != episode.get("decision_count"):
            raise ValueError("Incomplete or changed decision trace")
        last = steps[-1]
        state = last["after"]
        outcome = episode.get("outcome")
        if not ((outcome == "collision" and state.get("crashed") is True)
                or (outcome == "success" and state.get("crashed") is False and state.get("on_road") is True
                    and last.get("truncated") is True and last.get("terminated") is False
                    and state["time"] >= official_environment_config()["duration"])):
            raise ValueError("Outcome is not supported by the final simulator state")
        sources[str(steps_path)] = _sha(steps_path)
    return config, summary, memory, batch, sources


def evaluate_native_pair(before_run, after_run, training_run, approval_json):
    before, after, training = [_run(path, split) for path, split in
                              ((before_run, "evaluation"), (after_run, "evaluation"), (training_run, "train"))]
    left, right, train_config = before[0], after[0], training[0]
    if train_config["arguments"].get("reflection") is not True:
        raise ValueError("The reviewed training batch must come from reflection-enabled training")
    controls = ("protocol", "upstream_commit", "source_blobs", "dependencies", "wrapper_sha256",
                "chat_model", "reflection_model", "original_chat_model", "retrieval_backend")
    if any(left.get(k) != right.get(k) for k in controls):
        raise ValueError("Paired evaluation changed native source, dependencies, model or retrieval controls")
    if any(left.get(k) != train_config.get(k) for k in controls if k != "reflection_model"):
        raise ValueError("Training source, dependencies or driver differ from held-out evaluation")
    changed_memory_fields = {"memory_path", "memory_sha256", "label", "recipe_sha256"}
    recipes = [{k: v for k, v in c["model_substitution"].items() if k not in changed_memory_fields}
               for c in (left, right, train_config)]
    if not recipes[0] == recipes[1] == recipes[2]:
        raise ValueError("Training or paired evaluation changed provider or model-substitution controls")
    ignored = {"memory_path", "model_substitution", "output_dir"}
    arguments = [{k: v for k, v in config["arguments"].items() if k not in ignored} for config in (left, right)]
    if arguments[0] != arguments[1] or before[2].embedding_spec != after[2].embedding_spec:
        raise ValueError("Paired evaluation changed seeds, budgets, cadence or embeddings")
    seeds = left["arguments"]["seeds"]
    if set(seeds) & set(train_config["arguments"]["seeds"]):
        raise ValueError("Held-out simulator seeds overlap training")
    for memory in (before[2], after[2]):
        memory.validate_evaluation_recordings([f"seed:{s}" for s in seeds], dataset="highway_env")
    approval = _load(approval_json)
    batch_sha = _sha(Path(training_run) / "candidate_batch.json")
    promotion = after[2].payload.get("promotion", {})
    selected = promotion.get("approved_candidate_ids", [])
    batch_ids = {c["candidate_id"] for c in training[3]["candidates"]}
    promoted = {e.get("candidate_id") for e in after[2].entries
                if e.get("approval", {}).get("batch_sha256") == batch_sha
                and e.get("approval", {}).get("reviewer") == approval.get("reviewer")}
    if (training[2].artifact_sha256 != before[2].artifact_sha256
            or promotion.get("parent_memory_sha256") != before[2].artifact_sha256
            or promotion.get("batch_sha256") != batch_sha
            or approval.get("batch_sha256") != batch_sha
            or not selected or not set(selected) <= batch_ids or not set(selected) <= promoted
            or selected != approval.get("approved_candidate_ids")
            or not promotion.get("reviewer") or promotion["reviewer"] != approval.get("reviewer")
            or promotion.get("within_run_promotion") is not False):
        raise ValueError("Post-training memory lacks the exact reviewed training-batch chain")
    pairs = [{"seed": l["seed"], "before_outcome": l["outcome"], "after_outcome": r["outcome"],
              "before_decisions": l["decision_count"], "after_decisions": r["decision_count"],
              "before_simulation_s": l["steps"][-1]["after"]["time"],
              "after_simulation_s": r["steps"][-1]["after"]["time"]}
             for l, r in zip(before[1]["episodes"], after[1]["episodes"])]
    rates = {name: mean(p[name + "_outcome"] == "collision" for p in pairs) for name in ("before", "after")}
    sources = {k: v for run in (before, after, training) for k, v in run[4].items()}
    sources[str(approval_json)] = _sha(approval_json)
    return {"schema_version": "dilu_native_paired_evaluation_v1", "validation_passed": True,
            "paired_seeds": seeds, "pairs": pairs, "collision_rate": rates,
            "after_minus_before_collision_rate": rates["after"] - rates["before"],
            "scope": "bounded_heldout_native_technical_comparison_not_formal_reflection_efficacy",
            "formal_reflection_benefit_established": False, "source_sha256": sources,
            "limitations": ["Small selected seed set; no population-level efficacy claim or significance test",
                            "Single stochastic rollout per memory and seed; simulator seeds do not seed the remote model",
                            "Original public-memory simulator seeds were not released; historical seed overlap is unknown",
                            "Model and embedding substitution is not original-model numerical reproduction",
                            "Legacy token reservations are not provider-reported billing"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before_run", "after_run", "training_run", "approval_json", "output_json"):
        parser.add_argument("--" + name, required=True)
    args = vars(parser.parse_args())
    output = args.pop("output_json")
    result = evaluate_native_pair(**args)
    write_artifact(output, result)
    print(json.dumps({k: result[k] for k in ("validation_passed", "paired_seeds", "collision_rate", "after_minus_before_collision_rate")}))


if __name__ == "__main__":
    main()
