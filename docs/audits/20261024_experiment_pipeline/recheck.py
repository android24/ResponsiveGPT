"""Read-only artifact audit. No inference, training, or historical output writes."""

import csv
import hashlib
import json
import socket
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))


def no_network(*args, **kwargs):
    raise RuntimeError("Model/network access prohibited during artifact audit")


socket.socket.connect = no_network
socket.socket.connect_ex = no_network
socket.create_connection = no_network
sources = {}


def raw(path):
    path = Path(path)
    data = path.read_bytes()
    sources[str(path)] = hashlib.sha256(data).hexdigest()
    return data


def read(path):
    return json.loads(raw(path))


def lines(path):
    return [json.loads(line) for line in raw(path).splitlines() if line.strip()]


def table(path):
    return list(csv.DictReader(raw(path).decode("utf-8-sig").splitlines()))


def save(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def locate_run(experiment, path):
    # Archived manifests retain the original local path. Remap only within
    # their own experiment, never to a different run with a similar name.
    suffix = str(path).split("/job_runs/", 1)
    return experiment / "job_runs" / suffix[1] if len(suffix) == 2 else Path(path)


def inventory():
    experiments = []
    for root in (ROOT / "runs/experiments", ROOT / "runs/nas/experiments"):
        for path in sorted(root.iterdir()):
            if not (path / "job_manifest.jsonl").exists():
                continue
            manifest = lines(path / "job_manifest.jsonl")
            status = lines(path / "job_status.jsonl")
            latest = {r["job_id"]: r for r in status}
            identity = read(path / "experiment_identity.json")
            completion = read(path / "matrix_completion.json") if (path / "matrix_completion.json").exists() else None
            provenance = read(path / "analysis_provenance.json") if (path / "analysis_provenance.json").exists() else {}
            recorded = {r["job_id"]: r for r in provenance.get("inputs", [])}
            jobs = []
            for job in manifest:
                state = latest.get(job["job_id"], {})
                run = locate_run(path, state["run_dir"]) if state.get("run_dir") else None
                item = {k: job.get(k) for k in ("job_id", "dataset", "profile_name", "baseline_variant", "rag_variant", "planning_variant", "llm_policy_variant", "mode", "limit")}
                item.update(status=state.get("status", "not_started"), run_dir=str(run) if run else None)
                if run and (run / "summary.json").exists():
                    summary_path = run / "summary.json"
                    summary = read(summary_path)
                    item["summary"] = {k: summary.get(k) for k in ("method_version", "dry_run", "inspect_only", "total_events", "total_frames", "classification_skipped", "f1", "llm_calls", "llm_attempts", "planning_calls", "planning_failures", "api_usage", "input_policy", "profile_protocol")}
                    expected = recorded.get(job["job_id"], {}).get("summary_sha256")
                    item["archived_summary_hash_matches"] = sources[str(summary_path)] == expected if expected else None
                    profile = run / "driver_profile.json"
                    if profile.exists():
                        p = read(profile)
                        item["final_profile"] = {k: p.get(k) for k in ("risk_sensitivity", "safety_weight", "efficiency_weight", "global") if k in p}
                jobs.append(item)
            row = {"path": str(path), "identity": identity, "expected_jobs": len(manifest),
                   "latest_status_counts": dict(Counter(j["status"] for j in jobs)),
                   "archived_completion": completion, "analysis_version": provenance.get("analysis_version"),
                   "summary_hash_matches": dict(Counter(str(j.get("archived_summary_hash_matches")) for j in jobs)),
                   "jobs": jobs}
            experiments.append(row)
            print(path.name, len(manifest), row["latest_status_counts"], row["summary_hash_matches"], flush=True)
    save("run_inventory.json", experiments)
    return experiments


def recheck_native():
    from responsivegpt.evaluation.dilu_native_comparison import evaluate_native_pair
    base = "runs/audits/baseline_completion_v30_20261023"
    result = evaluate_native_pair("runs/dilu_adapted_v30_before_heldout_20261023", "runs/dilu_adapted_v30_after_heldout_20261023", "runs/dilu_adapted_v29_train_seed5838_20261023", base + "/memory_approval.json")
    previous = read(base + "/native_paired_evaluation.json")
    result["matches_archived_evaluation"] = result == previous
    sources.update(result["source_sha256"])
    save("native_pair_recheck.json", result)
    print("native_pair", result["validation_passed"], result["matches_archived_evaluation"])


def recheck_actions():
    from responsivegpt.experiments.export_action_predictions import export_predictions
    base = ROOT / "runs/audits/baseline_acceptance_v30_20261023/gpt_live"
    output = OUT / "gpt_native_predictions_recheck.json"
    if output.exists():
        raise FileExistsError("Audit output already exists; preserve prior recheck")
    export_predictions([str(base / "selected_tasks" / d / "tasks.json") for d in ("highd", "ind", "round")], str(base / "runs_manifest.json"), str(output))
    original, fresh = read(base / "native_predictions.json"), read(output)
    summary = {"exact_export_match": original == fresh, "expected_tasks": fresh["expected_tasks"], "methods": {}}
    for name, data in fresh["methods"].items():
        summary["methods"][name] = {"count": len(data["predictions"]), "action_histogram": dict(Counter(p["action_id"] for p in data["predictions"]))}
    maps = [{p["task_id"]: p["action_id"] for p in data["predictions"]} for data in fresh["methods"].values()]
    common = set(maps[0]) & set(maps[1])
    summary["same_action_tasks"] = sum(maps[0][k] == maps[1][k] for k in common)
    summary["paired_tasks"] = len(common)
    summary["quality_interpretation"] = "Agreement/disagreement is not correctness without an independent target"
    save("gpt_action_recheck.json", summary)
    print("gpt_actions", summary)


def readiness():
    from responsivegpt.experiments.experiment_content_audit import audit_config
    configs = ["paper_strong_baselines_v1", "paper_action_comparison_v1"]
    result = {n: audit_config(Path("src/responsivegpt/experiments/configs") / (n + ".json")) for n in configs}
    result["models"] = {d: (ROOT / "data/baselines" / (d + "_oof") / "model.json").exists() for d in ("highd", "ind", "round")}
    result["reviews"] = {}
    for d in ("highd", "ind", "round"):
        for n in (1, 2):
            p = ROOT / "runs/audits/action_tasks_core_20261018" / d / f"reviewer_{n}.json"
            review = read(p)
            result["reviews"][f"{d}/{n}"] = {"top_level_keys": list(review), "annotator": review.get("annotator"), "reviewer": review.get("reviewer"),
                "entry_container_sizes": {k: len(v) for k, v in review.items() if isinstance(v, (dict, list))}}
    save("readiness_recheck.json", result)
    print("readiness", {n: result[n].get("status") for n in configs}, result["models"])


def stats_recheck():
    from responsivegpt.experiments.statistical_tests import _paired_observation_rows
    root = ROOT / "runs/nas/experiments/paper_core_planning_ablation_sampled_token_saver_v3"
    observations = [r for r in table(root / "weighted_episode_observations.csv") if r["metric"] == "underreaction_rate"]
    archived = {r["treatment_variant"]: r for r in table(root / "planning_weighted_effects.csv") if r["metric"] == "underreaction_rate"}
    fields = ("dataset", "mode", "profile_name", "use_profile_learner", "rag_variant", "llm_policy_variant", "profile_adaptation_episodes", "profile_adaptation_pool_episodes")
    out = []
    for treatment in ("planning_interval_no_peek", "planning_interval_peek", "planning_adaptive_peek"):
        fresh = _paired_observation_rows(observations, variant_field="planning_variant", baseline_variant="planning_off", treatment_variant=treatment,
            metric="underreaction_rate", lower_is_better=True, cell_fields=fields, estimator="audit_only_current_shared_recording_cluster", rounds=2000)
        out.append({"treatment": treatment, "archived": archived[treatment], "current_reanalysis": fresh})
    save("planning_statistical_recheck.json", out)
    print("planning_stats", [(r["treatment"], r["current_reanalysis"]["num_clusters"], r["current_reanalysis"]["mean_delta"]) for r in out])


def main():
    inventory()
    recheck_native()
    recheck_actions()
    readiness()
    stats_recheck()
    for p in sorted((ROOT / "src/responsivegpt").rglob("*.py")):
        raw(p)
    save("analysis_provenance.json", {"created_utc": datetime.now(timezone.utc).isoformat(), "status": "ANALYZED",
        "scope": "Current workspace plus local/NAS experiment metadata; raw native traces and GPT pilot predictions revalidated",
        "network_blocked": True, "new_model_requests": 0, "historical_outputs_modified": False,
        "not_reperformed": ["Trajectory extraction", "LLM generation", "All-frame NAS replay", "All archived statistics", "Independent human labels"],
        "source_sha256": sources})


if __name__ == "__main__":
    main()
