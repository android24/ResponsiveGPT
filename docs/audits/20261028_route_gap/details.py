"""Additional bounded artifact facts. No model calls or historical writes."""
from collections import Counter
from pathlib import Path
from unittest.mock import patch
import socket
import json
from audit import ROOT, OUT, raw, read, save, SOURCES, no_network


def main():
    if (OUT / "verified_details.json").exists():
        raise FileExistsError("Preserve the existing audit details; create a new audit snapshot instead.")
    inventory = read(OUT / "run_inventory.json")
    facts = {"annotation_slots": [], "gpt_usage": {}, "pilot_eligibility_flags": [], "profile_adaptation": {}}
    for dataset in ("highd", "ind", "round"):
        for slot in (1, 2):
            p = ROOT / "runs/audits/action_tasks_core_20261018" / dataset / f"reviewer_{slot}.json"
            review = read(p)
            tasks = review["tasks"]
            facts["annotation_slots"].append({"dataset": dataset, "slot": slot, "tasks": len(tasks),
                "identity_present": bool(review.get("annotator")),
                "action_labels": sum(t.get("acceptable_actions") is not None for t in tasks),
                "risk_labels": sum(t.get("risk_label") is not None for t in tasks)})
    for experiment in inventory:
        if experiment["path"].endswith("action_backbone_acceptance_gpt_responsivegpt_bsse_v30"):
            usage = Counter()
            for j in experiment["jobs"]:
                summary = j["summary"]
                for context, u in (summary.get("api_usage") or {}).items():
                    usage[j["baseline_variant"] + "/" + context + "/tokens"] += u.get("total_tokens", 0)
                    usage[j["baseline_variant"] + "/" + context + "/attempts"] += u.get("attempts", 0)
                protocol = summary.get("profile_protocol") or {}
                facts["pilot_eligibility_flags"].append({"job": j["job_id"], "limit": j["limit"],
                    **{k: protocol.get(k) for k in ("enabled", "profile_frozen_during_evaluation", "pilot_limited", "formal_inference_eligible", "execution_limit")}})
            facts["gpt_usage"] = dict(usage)
        if experiment["path"].endswith("paper_core_profile_learning_ablation"):
            adaptive = [j for j in experiment["jobs"] if "adaptive_profile" in j["job_id"]]
            facts["profile_adaptation"] = {"jobs": len(experiment["jobs"]), "adaptive_jobs": len(adaptive),
                "final_base_risk_values": sorted({j["summary"]["global_profile_adaptation"]["final_global"]["risk_sensitivity"] for j in adaptive})}
    stats = read(OUT / "planning_statistical_recheck.json")
    facts["planning_shared_cluster_reanalysis"] = [{"treatment": r["treatment"],
        **{k: r["current_reanalysis"].get(k) for k in ("num_pairs", "num_clusters", "baseline_mean", "treatment_mean", "mean_delta", "bootstrap_ci_low", "bootstrap_ci_high")}} for r in stats]
    tables = read(OUT / "selected_nas_tables.json")
    for path, table in tables.items():
        if path.endswith("table_16_profile_learning_overall_effects.csv"):
            facts["archived_profile_utility_not_reestimated"] = [r for r in table if "utility" in r["metric"]]
        if path.endswith("budget_match_audit.csv"):
            facts["actual_budget_match"] = {"cells": len(table),
                "cells_within_archived_5pct_rule": sum(r["actual_usage_matched_5pct"] == "True" for r in table)}
    save("verified_details.json", facts)
    save("details_provenance.json", {"source_sha256": SOURCES, "network_connections_blocked": True,
                                    "new_model_requests": 0, "historical_outputs_modified": False})
    print(json.dumps(facts, ensure_ascii=False))


if __name__ == "__main__":
    with patch.object(socket.socket, "connect", no_network), patch.object(socket, "create_connection", no_network):
        main()
