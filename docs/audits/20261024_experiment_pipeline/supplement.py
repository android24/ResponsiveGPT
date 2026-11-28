"""Supplement the matrix inventory with trace, label and regression checks."""

from contextlib import redirect_stderr, redirect_stdout
import io
import unittest

from recheck import ROOT, OUT, Counter, Path, read, raw, lines, table, save, sources, sys

sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
facts = {}
inventory = read(OUT / "run_inventory.json")
facts["manifest_controls"] = {}
for experiment in inventory:
    path = Path(experiment["path"])
    jobs = lines(path / "job_manifest.jsonl")
    facts["manifest_controls"][path.name] = {
        field: dict(Counter(str(j.get("extra_args", {}).get(field)) for j in jobs))
        for field in ("frame_selection", "planning_peek", "profile_protocol_enabled", "disable_planning_cache")
    }

facts["non_llm_smokes"] = []
for root in sorted((ROOT / "runs").iterdir()):
    if root.is_dir() and "smoke" in root.name and (root / "summary.json").exists():
        summary = read(root / "summary.json")
        facts["non_llm_smokes"].append({"path": str(root), **{k: summary.get(k) for k in
            ("baseline_variant", "dry_run", "total_events", "total_frames", "llm_attempts", "llm_calls", "f1")}})

facts["annotation_progress"] = []
for dataset in ("highd", "ind", "round"):
    for index in (1, 2):
        path = ROOT / "runs/audits/action_tasks_core_20261018" / dataset / f"reviewer_{index}.json"
        review = read(path)
        tasks = review["tasks"]
        facts["annotation_progress"].append({"dataset": dataset, "reviewer_slot": index,
            "identity_present": bool(review.get("annotator")), "tasks": len(tasks),
            "non_null_action_labels": sum(t.get("acceptable_actions") is not None for t in tasks),
            "non_null_risk_labels": sum(t.get("risk_label") is not None for t in tasks)})

facts["claude_checkpoint_trace"] = []
experiment = next(e for e in inventory if "action_backbone_acceptance_claude" in e["path"])
for job in experiment["jobs"]:
    if not job["run_dir"]:
        continue
    run = Path(job["run_dir"])
    checkpoint = read(run / "episode_checkpoint.json")
    rows = lines(run / "decisions.jsonl")
    native = [r for r in rows if r.get("decision_source") in ("llm", "llm_cache_hit")
              and (r.get("decision", {}).get("_action_contract") or {}).get("origin") == "native_model_action"]
    committed = set(checkpoint["completed_event_indices"])
    usage = checkpoint["llm_usage_state"]["usage"]
    facts["claude_checkpoint_trace"].append({"method": job["baseline_variant"], "status": job["status"],
        "committed_events": sorted(committed), "native_actions_by_event": dict(Counter(r["event_index"] for r in native)),
        "uncommitted_returned_actions": sum(r["event_index"] not in committed for r in native),
        "checkpoint_requests": sum(v.get("attempts", 0) for v in usage.values()),
        "checkpoint_reported_tokens": sum(v.get("total_tokens", 0) for v in usage.values())})

facts["gpt_risk_action_semantics"] = []
experiment = next(e for e in inventory if "action_backbone_acceptance_gpt_" in e["path"])
for job in experiment["jobs"]:
    if job["baseline_variant"] != "responsivegpt_full":
        continue
    root = Path(job["run_dir"])
    summary = read(root / "summary.json")
    rows = lines(root / "decisions.jsonl")
    native = [r["decision"] for r in rows if r.get("decision_source") == "llm"]
    combinations = Counter((r.get("action_id"), r.get("risk_level"), r.get("is_potential_violation")) for r in native)
    facts["gpt_risk_action_semantics"].append({"dataset": job["dataset"],
        "native_count": len(native), "slowdown_count": sum(r.get("action_id") == 4 for r in native),
        "slowdown_without_violation": sum(r.get("action_id") == 4 and r.get("is_potential_violation") is False for r in native),
        "high_risk_without_violation": sum(r.get("risk_level") == "high" and r.get("is_potential_violation") is False for r in native),
        "action_risk_violation_counts": [{"action_id": k[0], "risk_level": k[1], "is_potential_violation": k[2], "count": v} for k, v in combinations.items()],
        "confusion_matrix": summary["confusion_matrix"], "f1": summary["f1"], "global_alignment": summary["global_alignment"]})

facts["native_runs"] = []
for name in ("dilu_adapted_v29_train_seed5838_20261023", "dilu_adapted_v30_before_heldout_20261023", "dilu_adapted_v30_after_heldout_20261023"):
    root = ROOT / "runs" / name
    summary, config = read(root / "summary.json"), read(root / "config.json")
    episodes = []
    for episode in summary["episodes"]:
        steps = lines(root / f"seed_{episode['seed']}.steps.jsonl")
        episodes.append({"seed": episode["seed"], "outcome": episode["outcome"], "decisions": episode["decision_count"],
            "new_memory_retrieved_at": [s["decision_index"] for s in steps if any(str(i).startswith("approved:") for i in s.get("trace", {}).get("retrieved_memory_ids", []))]})
    facts["native_runs"].append({"run": name, "protocol": config["protocol"], "model": config["chat_model"],
        "original_model": config["original_chat_model"], "memory_sha256": config["memory_sha256"],
        "episodes": episodes, "driver_usage": summary["driver_usage"], "reflection_usage": summary["reflection_usage"]})

facts["adaptive_profile_final_globals"] = []
experiment = next(e for e in inventory if e["path"].endswith("paper_core_profile_learning_ablation"))
for job in experiment["jobs"]:
    if "adaptive_profile" not in job["job_id"]:
        continue
    summary = read(Path(job["run_dir"]) / "summary.json")
    adaptation = summary["global_profile_adaptation"]
    adapted_profile = read(Path(job["run_dir"]) / "adapted_profile.json")
    assert adapted_profile["global"] == adaptation["final_global"]
    facts["adaptive_profile_final_globals"].append({"dataset": job["dataset"], "profile": job["profile_name"],
        "job_id": job["job_id"], "adaptation": adaptation, "adapted_profile_matches_summary": True})

package = ROOT / "runs/nas/experiments/paper_results_package"
facts["archived_profile_effects_not_reestimated"] = table(package / "table_16_profile_learning_overall_effects.csv")
facts["archived_main_rag_descriptive_not_reestimated"] = table(package / "table_02_main_matrix_overall_by_rag.csv")
facts["rag_budget_cap_audit"] = table(ROOT / "runs/nas/experiments/paper_core_rag_budget_matched/budget_match_audit.csv")
facts["v25_planning_historical_diagnostics"] = read(ROOT / "runs/audits/planning_quality_v25_review_20261021/audit.json")["pooled_descriptive_diagnostics"]
for name in ("dilu_reference_recheck.json", "dilu_legacy_recheck.json"):
    r = read(OUT / name)
    facts[name] = {k: r.get(k) for k in ("passed", "check_count", "model_requests", "upstream_commit", "exact_l2_all_probes_match", "exact_l2_diagnostics") if k in r}
previous = read(ROOT / "docs/audits/20261024_code_architecture/module_inventory.json")
facts["source_hash_check"] = {"files": len(previous["modules"]), "changed_since_architecture_audit": []}
for module, item in previous["modules"].items():
    raw(item["path"])
    if sources[item["path"]] != item["sha256"]:
        facts["source_hash_check"]["changed_since_architecture_audit"].append(module)

log = io.StringIO()
with redirect_stdout(log), redirect_stderr(log):
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(stream=log, verbosity=1).run(suite)
(OUT / "unit_tests.log").write_text(log.getvalue())
facts["unit_tests"] = {"run": result.testsRun, "failures": len(result.failures), "errors": len(result.errors), "skipped": len(result.skipped), "passed": result.wasSuccessful()}
save("supplemental_verification.json", facts)
save("supplemental_provenance.json", {"source_sha256": sources, "network_connections_blocked": True, "new_model_requests": 0,
    "legacy_initial_attempt": "Tokenizer cache variable omitted; tokenizer download failed before inference. Retried using existing local tokenizer_cache, no download or model calls.",
    "status": "ANALYZED; individual offline rechecks VERIFIED only within their scopes"})
print(facts["unit_tests"], facts["source_hash_check"])
print("claude", facts["claude_checkpoint_trace"])
