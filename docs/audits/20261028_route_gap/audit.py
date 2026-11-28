"""Bounded read-only code/artifact audit; writes only this audit directory.

No inference, training, downloads, or historical artifact mutations.
NAS coverage is manifests/status/summary/profile hashes plus selected tables,
not an exhaustive semantic review of every raw frame or prompt.
"""
import ast
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import csv
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]
SOURCES = {}


def raw(path):
    path = Path(path)
    data = path.read_bytes()
    SOURCES[str(path)] = hashlib.sha256(data).hexdigest()
    return data


def read(path):
    return json.loads(raw(path))


def rows(path):
    return [json.loads(x) for x in raw(path).splitlines() if x.strip()]


def save(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def load_audit(name, relative):
    path = ROOT / relative
    raw(path)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.OUT = OUT
    return module


def no_network(*args, **kwargs):
    raise RuntimeError("Network/model requests disabled for 20261028 read-only audit")


def inventory():
    previous = read(ROOT / "docs/audits/20261024_experiment_pipeline/run_inventory.json")
    old_jobs = {(e["path"], j["job_id"]): j for e in previous for j in e["jobs"]}
    result, errors = [], []
    for directory in (ROOT / "runs/experiments", ROOT / "runs/nas/experiments"):
        print("inventory root", directory, flush=True)
        for entry in sorted(directory.iterdir()):
            manifest = entry / "job_manifest.jsonl"
            if not entry.is_dir() or not manifest.exists():
                continue
            jobs = rows(manifest)
            status = rows(entry / "job_status.jsonl")
            latest = {r["job_id"]: r for r in status}
            identity = read(entry / "experiment_identity.json")
            provenance_path = entry / "analysis_provenance.json"
            provenance = read(provenance_path) if provenance_path.exists() else {}
            expected_hashes = {r["job_id"]: r.get("summary_sha256") for r in provenance.get("inputs", [])}
            out_jobs = []
            for job in jobs:
                state = latest.get(job["job_id"], {})
                run_text = state.get("run_dir")
                run = None
                if run_text:
                    suffix = run_text.split("/job_runs/", 1)
                    run = entry / "job_runs" / suffix[1] if len(suffix) == 2 else Path(run_text)
                item = {k: job.get(k) for k in ("job_id", "dataset", "profile_name", "baseline_variant", "rag_variant", "planning_variant", "mode", "limit")}
                item.update(status=state.get("status", "not_started"), run_dir=str(run) if run else None)
                item["controls"] = {k: job.get("extra_args", {}).get(k) for k in
                    ("frame_selection", "planning_peek", "profile_protocol_enabled", "disable_planning_cache")}
                if run is not None:
                    summary_path = run / "summary.json"
                    if summary_path.exists():
                        try:
                            summary = read(summary_path)
                            item["summary_sha256"] = SOURCES[str(summary_path)]
                            item["archived_summary_hash_matches"] = (SOURCES[str(summary_path)] == expected_hashes[job["job_id"]]) if expected_hashes.get(job["job_id"]) else None
                            item["summary"] = {k: summary.get(k) for k in
                                ("method_version", "dry_run", "total_events", "total_frames", "f1", "llm_attempts", "llm_calls", "planning_calls", "planning_failures", "api_usage", "global_profile_adaptation", "profile_protocol", "input_policy")}
                            p = run / "driver_profile.json"
                            if p.exists():
                                profile = read(p)
                                item["final_global"] = profile.get("global")
                        except Exception as exc:
                            errors.append({"path": str(summary_path), "error": repr(exc)})
                    elif item["status"] == "completed":
                        errors.append({"path": str(summary_path), "error": "completed without readable summary"})
                old = old_jobs.get((str(entry), job["job_id"]))
                item["status_changed_since_20261025"] = old is not None and old.get("status") != item["status"]
                out_jobs.append(item)
            result.append({"path": str(entry), "identity": identity, "expected_jobs": len(jobs),
                           "latest_status_counts": dict(Counter(j["status"] for j in out_jobs)),
                           "hash_status_counts": dict(Counter(str(j.get("archived_summary_hash_matches")) for j in out_jobs)),
                           "jobs": out_jobs})
            print(entry.name, len(jobs), result[-1]["latest_status_counts"], result[-1]["hash_status_counts"], flush=True)
    save("run_inventory.json", result)
    summary = {"matrices": len(result), "nas_matrices": sum("/runs/nas/" in e["path"] for e in result),
               "job_slots": sum(e["expected_jobs"] for e in result),
               "status_counts": dict(Counter(j["status"] for e in result for j in e["jobs"])),
               "summary_hash_counts": dict(Counter(str(j.get("archived_summary_hash_matches")) for e in result for j in e["jobs"])),
               "status_changes": [{"experiment": e["path"], "job": j["job_id"]} for e in result for j in e["jobs"] if j["status_changed_since_20261025"]],
               "errors": errors}
    save("inventory_summary.json", summary)
    return summary


def code_and_tests():
    previous = read(ROOT / "docs/audits/20261024_code_architecture/module_inventory.json")
    modules, changed = {}, []
    old = {v["path"]: v for v in previous["modules"].values()}
    for p in sorted((ROOT / "src/responsivegpt").rglob("*.py")):
        text = raw(p).decode("utf-8")
        ast.parse(text)
        modules[str(p)] = {"sha256": SOURCES[str(p)], "lines": len(text.splitlines())}
        if str(p) not in old or old[str(p)]["sha256"] != SOURCES[str(p)]:
            changed.append(str(p))
    archived = load_audit("route_gap_architecture_probes", "docs/audits/20261024_code_architecture/audit_snapshot.py")
    stream = io.StringIO()
    with redirect_stdout(stream), redirect_stderr(stream):
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
        result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
        probe_results = archived.probes()
    (OUT / "offline_verification.log").write_text(stream.getvalue())
    save("source_snapshot.json", {"modules": modules, "changed_since_20261024": changed,
                                  "deleted_since_20261024": sorted(set(old) - set(modules))})
    save("mechanism_probes.json", probe_results)
    test_result = {"run": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
                   "skipped": len(result.skipped), "passed": result.wasSuccessful()}
    save("offline_tests.json", test_result)
    print("offline", test_result, "changed_sources", len(changed), flush=True)
    return test_result


def selected_artifacts():
    parent = ROOT / "runs/nas/experiments"
    paths = [parent / "paper_results_package/table_16_profile_learning_overall_effects.csv",
             parent / "paper_results_package/table_02_main_matrix_overall_by_rag.csv",
             parent / "paper_core_rag_budget_matched/budget_match_audit.csv",
             parent / "paper_core_planning_ablation_sampled_token_saver_v3/planning_weighted_effects.csv"]
    selected = {}
    for p in paths:
        selected[str(p)] = list(csv.DictReader(raw(p).decode("utf-8-sig").splitlines()))
    save("selected_nas_tables.json", selected)
    historical = load_audit("route_gap_historical_checks", "docs/audits/20261024_experiment_pipeline/recheck.py")
    historical.recheck_native()
    historical.recheck_actions()
    historical.readiness()
    SOURCES.update(historical.sources)
    # Re-analysis changes no generations; reports only the legacy warning proxy.
    historical.stats_recheck()
    SOURCES.update(historical.sources)


def main():
    if any((OUT / name).exists() for name in ("provenance.json", "inventory_summary.json", "offline_tests.json")):
        raise FileExistsError("Preserve this audit snapshot. Copy this script into a new sibling audit directory for a new audit.")
    started = datetime.now(timezone.utc).isoformat()
    with patch.object(socket.socket, "connect", no_network), patch.object(socket.socket, "connect_ex", no_network), patch.object(socket, "create_connection", no_network):
        print("Start network-blocked offline code checks", flush=True)
        tests = code_and_tests()
        counts = inventory()
        selected_artifacts()
    save("provenance.json", {"created_utc": datetime.now(timezone.utc).isoformat(), "started_utc": started,
         "model_requests": 0, "network_connections_blocked": True, "historical_outputs_modified": False,
         "business_code_modified": False, "tests": tests, "inventory": counts,
         "scope": "All discovered matrix manifests/status/summaries; current source hashes; offline probes and tests; selected legacy aggregates and native-chain rechecks",
         "not_performed": ["All NAS frame traces semantic review", "Trajectory regeneration", "Model inference", "All archived statistics", "Independent preference labels", "New full-system closed-loop experiment"],
         "source_sha256": SOURCES})
    print("AUDIT COMPLETE", json.dumps(counts, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
