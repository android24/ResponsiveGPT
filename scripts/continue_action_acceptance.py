"""Explicitly continue only the four unstarted GPT-4.1-mini pilot jobs."""

import argparse
import json
from pathlib import Path
import shutil

from responsivegpt.application.baselines import artifact_sha256
from responsivegpt.experiments.action_pilot import preflight, validate_pilot_job
from responsivegpt.experiments.export_action_predictions import export_predictions
from responsivegpt.experiments.import_dilu_seed import write_artifact
from responsivegpt.experiments.io_utils import read_jsonl
from responsivegpt.experiments.run_matrix import _completed_job_ids, run_matrix
from responsivegpt.experiments.validate_runs import validate_run_dir


CONFIG = Path("src/responsivegpt/experiments/configs/pilots/action_native_acceptance_gpt41mini_v1.json")
EXPERIMENT = Path("runs/experiments/action_native_acceptance_gpt41mini_v1")
ORIGINAL = Path("runs/audits/action_acceptance_gpt41mini_live_20261019")
BUNDLES = [Path("runs/audits/action_tasks_v2_20261018") / d / "tasks.json"
           for d in ("highd", "ind", "round")]


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def latest_statuses():
    return {row["job_id"]: row for row in read_jsonl(EXPERIMENT / "job_status.jsonl")}


def prepare_continuation():
    current, selected = preflight(CONFIG, BUNDLES)
    previous = load(ORIGINAL / "preflight.json")
    if current["config_sha256"] != previous["config_sha256"]:
        raise ValueError("The authorized configuration changed")
    expected = {r["job_id"]: r["fingerprint"] for r in current["jobs"]}
    if expected != {r["job_id"]: r["fingerprint"] for r in previous["jobs"]}:
        raise ValueError("Generation fingerprints changed; do not regenerate highD")
    highd = {r["job_id"] for r in current["jobs"] if r["dataset"] == "highd"}
    pending = set(expected) - highd
    statuses = latest_statuses()
    if len(highd) != 2 or len(pending) != 4 or set(statuses) != highd:
        raise ValueError("Only two highD jobs may have been started; never retry an attempted remaining job")
    completed = _completed_job_ids(EXPERIMENT / "job_status.jsonl", expected)
    if completed != highd:
        raise ValueError("Both existing highD jobs must validate before continuation")
    old_execution = load(EXPERIMENT / "matrix_execution.json")
    if set(old_execution["unstarted_job_ids"]) != pending:
        raise ValueError("Original stop record does not match the four authorized unstarted jobs")
    source_hashes = {}
    for dataset, bundle in selected.items():
        saved = ORIGINAL / "selected_tasks" / dataset / "tasks.json"
        if load(saved) != bundle:
            raise ValueError("Frozen selected tasks changed")
        source_hashes[str(saved)] = artifact_sha256(saved)
    for row in statuses.values():
        job, root = row["job"], Path(row["run_dir"])
        validation = validate_run_dir(root, job)
        if not validation["quality_gate_pass"] or validate_pilot_job(
                root, job, ORIGINAL / "selected_tasks/highd/tasks.json"):
            raise ValueError("Existing highD failed strict technical revalidation")
        for name in ("config.json", "summary.json", "episode_checkpoint.json", "decisions.jsonl"):
            source_hashes[str(root / name)] = artifact_sha256(root / name)
    report = {"schema_version": "action_pilot_continuation_v1", "preflight": current,
              "reused_job_ids": sorted(highd), "authorized_unstarted_job_ids": sorted(pending),
              "remaining_request_attempt_cap": sum(r["reactive_attempt_cap"] + r["planning_attempt_cap"]
                  for r in current["jobs"] if r["job_id"] in pending),
              "preserved_artifact_sha256": source_hashes,
              "driver_sha256": artifact_sha256(__file__),
              "validator_sha256": artifact_sha256("src/responsivegpt/experiments/validate_runs.py")}
    if report["remaining_request_attempt_cap"] != 144:
        raise ValueError("The authorized remaining request budget changed")
    return report


def collect_results(output, preparation):
    statuses = latest_statuses()
    jobs = [load_row for load_row in read_jsonl(EXPERIMENT / "job_manifest.jsonl")]
    checks, selections = [], []
    expected = {r["job_id"]: r["fingerprint"] for r in preparation["preflight"]["jobs"]}
    for job in jobs:
        row = statuses.get(job["job_id"], {})
        root = Path(row["run_dir"]) if row.get("run_dir") else None
        check = {"job_id": job["job_id"], "dataset": job["dataset"], "method": job["baseline_variant"],
                 "status": row.get("status", "not_started"), "original_execution_valid": row.get("execution_valid"),
                 "reused": job["job_id"] in preparation["reused_job_ids"], "technical_pass": False}
        if root is not None:
            checkpoint = load(root / "episode_checkpoint.json") if (root / "episode_checkpoint.json").exists() else {}
            check["usage"] = {k: {field: v.get(field) for field in ("attempts", "successes", "failures", "total_tokens")}
                              for k, v in checkpoint.get("llm_usage_state", {}).get("usage", {}).items()}
            check["failed_events"] = checkpoint.get("failed_events", {})
            if row.get("status") == "completed" and row.get("returncode") == 0:
                validation = validate_run_dir(root, job)
                try:
                    failures = validate_pilot_job(root, job, ORIGINAL / "selected_tasks" / job["dataset"] / "tasks.json")
                except Exception as exc:
                    failures = [f"{type(exc).__name__}: {exc}"]
                check.update(validation=validation, technical_failures=failures)
                check["technical_pass"] = bool(validation["execution_valid"] and validation["quality_gate_pass"]
                    and not failures and row.get("experiment_fingerprint") == expected[job["job_id"]])
                if check["technical_pass"]:
                    selections.append({"method": "full" if job["baseline_variant"] == "responsivegpt_full" else "dilu",
                                       "run_dir": str(root)})
        checks.append(check)
    preserved = all(artifact_sha256(path) == digest for path, digest in preparation["preserved_artifact_sha256"].items())
    execution = load(EXPERIMENT / "matrix_execution.json")
    allowed = set(preparation["authorized_unstarted_job_ids"])
    attempted = execution["attempted_job_ids"]
    scope_valid = len(attempted) == len(set(attempted)) and set(attempted).issubset(allowed)
    report = {"schema_version": "action_pilot_continued_acceptance_v1", "technical_acceptance_pass": False,
              "human_label_evaluation_available": False, "checks": checks, "matrix_execution": execution,
              "preserved_artifacts_unchanged": preserved, "only_authorized_jobs_started": scope_valid,
              "job_status_sha256": artifact_sha256(EXPERIMENT / "job_status.jsonl"),
              "validator_sha256": preparation["validator_sha256"],
              "completed_jobs": len(selections), "new_model_requests_for_highd": 0 if preserved and scope_valid else None}
    if len(selections) == 6 and preserved and scope_valid and not execution["stop_reason"]:
        manifest = output / "runs_manifest.json"
        write_artifact(manifest, {"runs": selections})
        try:
            predictions = export_predictions([ORIGINAL / "selected_tasks" / d / "tasks.json"
                                              for d in ("highd", "ind", "round")], manifest, output / "native_predictions.json")
            report.update(technical_acceptance_pass=predictions["full_coverage"], expected_tasks=predictions["expected_tasks"],
                          native_prediction_coverage={k: v["coverage"] for k, v in predictions["methods"].items()})
        except (ValueError, OSError, KeyError) as exc:
            report["export_error"] = str(exc)
    write_artifact(output / "acceptance.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--allow_remaining_model_requests", action="store_true")
    args = parser.parse_args()
    output = Path(args.output_dir)
    if output.exists():
        raise FileExistsError(output)
    preparation = prepare_continuation()
    write_artifact(output / "preflight.json", preparation)
    if not args.allow_remaining_model_requests:
        print(json.dumps({"ready": True, "new_requests": 0, "remaining_jobs": 4,
                          "remaining_request_attempt_cap": preparation["remaining_request_attempt_cap"]}))
        return
    # Preserve original stop and analysis records before the matrix updates its latest reports.
    archive = output / "before_continuation"
    archive.mkdir()
    for path in EXPERIMENT.iterdir():
        if path.is_file():
            shutil.copy2(path, archive / path.name)
    write_artifact(output / "authorization.json", {"allow_remaining_model_requests": True,
        "authorized_unstarted_job_ids": preparation["authorized_unstarted_job_ids"],
        "maximum_new_chat_attempts": 144, "preflight_sha256": artifact_sha256(output / "preflight.json")})

    def validator(run_dir, job):
        return validate_pilot_job(run_dir, job, ORIGINAL / "selected_tasks" / job["dataset"] / "tasks.json")

    run_matrix(str(CONFIG), resume=True, job_validator=validator)
    result = collect_results(output, preparation)
    print(json.dumps({k: v for k, v in result.items() if k != "checks"}, indent=2))
    if not result["technical_acceptance_pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
