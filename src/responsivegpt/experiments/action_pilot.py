"""Bounded, explicitly authorized native-action technical acceptance workflow."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from urllib.parse import urlsplit

from ..application.action_contract import canonical_hash, observation_snapshot
from ..application.online_inputs import RISK_INPUT_PROTOCOL, replay_input_policy
from ..application.baselines import artifact_sha256, recording_id_from_metadata
from ..application.dilu_memory import DiLuMemory
from ..infrastructure.account_config import load_private_env
from ..interface.adapters.adapter_factory import build_event_adapter, build_sequence_adapter
from ..interface.experiment_builder import select_model
from .config_loader import load_config
from .experiment_matrix import expand_jobs
from .experiment_fingerprint import METHOD_VERSION, build_job_fingerprint
from .import_dilu_seed import write_artifact
from .prepare_action_annotations import load_bundle
from .export_action_predictions import export_predictions
from .run_matrix import run_matrix
from .io_utils import read_jsonl


def _positive(value, name, maximum):
    if type(value) is not int or not 0 < value <= maximum:
        raise ValueError(f"{name} must be an integer in 1..{maximum}")
    return value


def preflight(config_path, bundle_paths, *, env=None):
    config = load_config(config_path)
    jobs = expand_jobs(config)
    defaults = config.get("defaults", {})
    if defaults.get("stop_on_failure") is not True or defaults.get("stop_on_quality_failure") is not True:
        raise ValueError("Technical acceptance must stop on execution and quality-gate failures")
    _positive(defaults.get("job_timeout_s"), "job_timeout_s", 1800)
    if len(jobs) != 6:
        raise ValueError("This bounded acceptance protocol requires exactly six jobs")
    env = load_private_env() if env is None else env
    expected = config.get("acceptance", {})
    if expected.get("method_version", METHOD_VERSION) != METHOD_VERSION:
        raise ValueError("Acceptance method version changed; freeze and review a new configuration")
    if expected.get("input_protocol", RISK_INPUT_PROTOCOL) != RISK_INPUT_PROTOCOL:
        raise ValueError("Acceptance input protocol changed")
    if not expected.get("chat_model") or not expected.get("api_host"):
        raise ValueError("Declare the approved chat model and API host")
    if expected.get("transport", "openai_chat") != env.get("LLM_TRANSPORT", "openai_chat"):
        raise ValueError("Configured transport differs from the declared acceptance protocol")
    host = urlsplit(env.get("JIEKOU_BASE_URL", "https://api.jiekou.ai/openai")).hostname
    if host != expected["api_host"]:
        raise ValueError("Configured API host differs from the declared acceptance provider")
    local = urlsplit(env.get("OLLAMA_BASE_URL", "http://localhost:11434")).hostname
    if local not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Acceptance authorization covers local embedding only")
    bundles = [load_bundle(path) for path in bundle_paths]
    by_dataset = {b["dataset"]: b for b in bundles}
    if len(by_dataset) != len(bundles) or set(by_dataset) != {"highd", "ind", "round"}:
        raise ValueError("Exactly one frozen pilot bundle per dataset required")
    seen, selected, reports, verified = set(), {}, [], {}
    for job in jobs:
        extra = job.extra_args
        key = (job.dataset, job.baseline_variant)
        if (key in seen or job.profile_name != "balanced" or job.mode != "episode"
                or job.baseline_variant not in {"responsivegpt_full", "dilu_style_memory"}):
            raise ValueError("Require one balanced full and DiLu arm for each dataset")
        seen.add(key)
        if extra.get("frame_selection") != "all" or any(int(extra.get(k, 0) or 0) for k in
                ("start_index", "num_shards", "episode_order_seed", "profile_protocol_enabled")):
            raise ValueError("Acceptance requires an unsharded, ordered, fixed-window prefix")
        if int(extra.get("end_index", -1)) != -1 or int(extra.get("shard_id", -1)) != -1:
            raise ValueError("Acceptance cannot change source episode selection")
        _positive(job.limit, "event limit", 2)
        attempts = _positive(extra.get("max_reactive_api_attempts"), "reactive attempts", 32)
        reactive_tokens = _positive(extra.get("max_reactive_tokens"), "reactive tokens", 120000)
        model, _ = select_model(env, job.model_role)
        if model != expected["chat_model"]:
            raise ValueError("Configured chat backbone differs from the declared acceptance model")
        if int(env.get("LLM_MAX_COMPLETION_TOKENS", "2048")) > 2048:
            raise ValueError("Acceptance output limit must not exceed 2048 tokens")
        full = job.baseline_variant == "responsivegpt_full"
        planning_attempts, planning_tokens = 0, 0
        if full:
            if (not job.use_planning_thread or not int(extra.get("planning_peek", 0))
                    or not job.use_retriever or not int(extra.get("action_output", 0))):
                raise ValueError("Full acceptance must retain coupled planning, RAG and native actions")
            planning_attempts = _positive(extra.get("max_planning_api_attempts"), "planning attempts", 8)
            planning_tokens = _positive(extra.get("max_planning_tokens"), "planning tokens", 40000)
            interval = int(extra.get("action_decision_interval_frames", 25))
        else:
            if job.use_planning_thread or job.use_retriever:
                raise ValueError("DiLu isolation protocol changed")
            interval = int(extra.get("dilu_decision_interval_frames", 25))
            memory = DiLuMemory.load(extra.get("dilu_memory_path", ""))
            memory.validate_embedding_identity()
            shots = int(extra.get("dilu_few_shot_num", 0))
            if (memory.embedding_spec["provider"] != "ollama" or not memory.embedding_spec.get("model_digest")
                    or not 0 < shots <= len(memory.entries)):
                raise ValueError("A query-compatible pinned local few-shot memory is required")
        bundle = by_dataset[job.dataset]
        if interval != bundle["interval_frames"] or "balanced" not in bundle["profiles"]:
            raise ValueError("Task cadence/profile differs from the execution protocol")
        if artifact_sha256(job.summary_csv) != bundle["summary_sha256"]:
            raise ValueError("Summary changed after the pilot tasks were frozen")
        selected_tasks = [t for t in bundle["tasks"] if t["profile"] == "balanced"]
        if {t["event_index"] for t in selected_tasks} != set(range(job.limit)):
            raise ValueError("Frozen bundle must cover exactly the selected episode prefix")
        signature = (job.dataset, job.summary_csv, job.sequence_root, interval, job.limit)
        if signature not in verified:
            tasks = {(t["event_index"], t["frame_index"]): t for t in selected_tasks}
            if len(tasks) != len(selected_tasks):
                raise ValueError("Duplicate source task")
            adapter = build_event_adapter(job.dataset, job.summary_csv)
            observed = set()
            recordings = []
            for index, row in enumerate(adapter.iter_rows()):
                if index >= job.limit:
                    break
                metadata = adapter.row_metadata(row)
                recording = recording_id_from_metadata(metadata)
                recordings.append(recording)
                sequence, path, _ = build_sequence_adapter(job.dataset, metadata, SimpleNamespace(sequence_root=job.sequence_root))
                if sequence is None:
                    raise FileNotFoundError(path)
                sequence.validate_schema()
                clip_sha = artifact_sha256(path)
                last, previous = None, None
                for scene in sequence.iter_scenes():
                    if previous is not None and scene.frame_index <= previous:
                        raise ValueError("Source frames must strictly increase")
                    previous = scene.frame_index
                    if last is not None and scene.frame_index - last < interval:
                        continue
                    last = scene.frame_index
                    task_key = (index, scene.frame_index)
                    task = tasks.get(task_key)
                    if (task is None or task["recording_id"] != recording or task["clip_sha256"] != clip_sha
                            or task["observation_sha256"] != canonical_hash(observation_snapshot(scene))):
                        raise ValueError(f"Frozen task/current adapter mismatch: {job.dataset} event={index} frame={scene.frame_index}")
                    observed.add(task_key)
            if observed != set(tasks):
                raise ValueError("Current adapter does not cover all frozen tasks")
            verified[signature] = recordings
            selection = deepcopy(bundle)
            selection.pop("bundle_sha256")
            selection.update(parent_bundle_sha256=bundle["bundle_sha256"], profiles=["balanced"], tasks=selected_tasks)
            selection["bundle_sha256"] = canonical_hash(selection)
            selected[job.dataset] = selection
        if not full:
            memory.validate_evaluation_recordings(verified[signature], dataset=job.dataset)
        if len(selected_tasks) > attempts:
            raise ValueError("Reactive attempt cap is below the minimum required native action ticks")
        reports.append({"job_id": job.job_id, "dataset": job.dataset, "method": job.baseline_variant,
                        "input_policy": replay_input_policy(SimpleNamespace(mode=job.mode, frame_selection=extra.get("frame_selection", "all"))),
                        "expected_action_ticks": len(selected_tasks), "chat_model": model, "api_host": host,
                        "reactive_attempt_cap": attempts, "planning_attempt_cap": planning_attempts,
                        "reactive_token_soft_cap": reactive_tokens, "planning_token_soft_cap": planning_tokens,
                        "fingerprint": build_job_fingerprint(job.to_dict())["fingerprint"]})
    if seen != {(d, m) for d in by_dataset for m in ("responsivegpt_full", "dilu_style_memory")}:
        raise ValueError("Incomplete dataset/method pairing")
    report = {"schema_version": "action_pilot_preflight_v1", "config_sha256": artifact_sha256(config_path),
              "method_version": METHOD_VERSION, "input_protocol": RISK_INPUT_PROTOCOL,
              "offline_ready": True, "credentials_configured": bool(env.get("JIEKOU_API_KEY")),
              "network_availability_verified": False, "paid_execution_authorized": False,
              "scope": "technical_acceptance_not_human_label_or_paper_validation", "jobs": reports,
              "maximum_chat_request_attempts": sum(r["reactive_attempt_cap"] + r["planning_attempt_cap"] for r in reports),
              "token_soft_caps_sum": sum(r["reactive_token_soft_cap"] + r["planning_token_soft_cap"] for r in reports),
              "token_budget_note": "Usage is reported after responses; final admitted requests can overshoot. Not a currency cap."}
    return report, selected


def validate_pilot_job(run_dir, job, bundle_path):
    root = Path(run_dir)
    summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    full = job["baseline_variant"] == "responsivegpt_full"
    failures = []
    if full and (not summary.get("planning_calls") or summary.get("planning_failures", 0)):
        failures.append("planning_did_not_complete_cleanly")
    if full and not (summary.get("global_rag") or {}).get("avg_evidence_per_frame", 0):
        failures.append("no_retrieval_evidence_observed")
    if not full and not (summary.get("dilu") or {}).get("retrieved_examples", 0):
        failures.append("no_dilu_memory_retrieved")
    for field, cap in (("llm_attempts", 32), ("planning_llm_attempts", 8 if full else 0)):
        count = summary.get(field)
        if type(count) is not int or not 0 <= count <= cap:
            failures.append(f"request_accounting_invalid: {field}")
    with tempfile.TemporaryDirectory(prefix="action-pilot-check-") as tmp:
        manifest = Path(tmp) / "runs.json"
        write_artifact(manifest, {"runs": [{"method": "full" if full else "dilu", "run_dir": str(root)}]})
        predictions = export_predictions([bundle_path], manifest, Path(tmp) / "predictions.json",
                                         single_run_check=True)
        if not predictions["full_coverage"]:
            failures.append("native_action_coverage_incomplete")
    return failures


def acceptance_results(experiment_dir, selected_paths, output_dir):
    rows = read_jsonl(Path(experiment_dir) / "job_status.jsonl")
    latest = {}
    for row in rows:
        latest[row["job_id"]] = row
    failures, selections, execution = [], [], []
    for job_id, row in latest.items():
        checkpoint_path = Path(row.get("run_dir", "")) / "episode_checkpoint.json"
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.is_file() else {}
        usage = (checkpoint.get("llm_usage_state") or {}).get("usage", {})
        execution.append({"job_id": job_id, "status": row.get("status"), "returncode": row.get("returncode"),
                          "run_dir": row.get("run_dir"), "failed_events": checkpoint.get("failed_events", {}),
                          "usage": {context: {k: values.get(k) for k in
                              ("attempts", "successes", "failures", "total_tokens")} for context, values in usage.items()}})
        if (row.get("status") != "completed" or not row.get("execution_valid")
                or row.get("quality_gate_pass") is not True):
            failures.append({"job_id": job_id, "reason": "execution_incomplete_or_invalid"})
            continue
        job = row["job"]
        root = Path(row["run_dir"])
        summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
        full = job["baseline_variant"] == "responsivegpt_full"
        if full and (not summary.get("planning_calls") or summary.get("planning_failures", 0)):
            failures.append({"job_id": job_id, "reason": "planning_did_not_complete_cleanly"})
        if full and not (summary.get("global_rag") or {}).get("avg_evidence_per_frame", 0):
            failures.append({"job_id": job_id, "reason": "no_retrieval_evidence_observed"})
        if not full and not (summary.get("dilu") or {}).get("retrieved_examples", 0):
            failures.append({"job_id": job_id, "reason": "no_dilu_memory_retrieved"})
        selections.append({"method": "full" if full else "dilu", "run_dir": str(root)})
    output = Path(output_dir)
    complete = len(selections) == 6 and not failures
    result = {"schema_version": "action_pilot_acceptance_v1", "technical_acceptance_pass": False,
              "human_label_evaluation_available": False, "failures": failures, "completed_jobs": len(selections),
              "job_execution": execution,
              "usage_note": "Failed episodes retain request accounting in checkpoints. Zero returned tokens is not confirmation of zero provider charges."}
    execution_path = Path(experiment_dir) / "matrix_execution.json"
    if execution_path.is_file():
        result["matrix_execution"] = json.loads(execution_path.read_text(encoding="utf-8"))
    if complete:
        manifest = output / "runs_manifest.json"
        write_artifact(manifest, {"runs": selections})
        try:
            predictions = export_predictions(selected_paths, manifest, output / "native_predictions.json")
            result["technical_acceptance_pass"] = predictions["full_coverage"]
            result["expected_tasks"] = predictions["expected_tasks"]
            result["native_prediction_coverage"] = {m: a["coverage"] for m, a in predictions["methods"].items()}
        except (ValueError, OSError, KeyError) as exc:
            failures.append({"reason": "prediction_export_failed", "detail": str(exc)})
    write_artifact(output / "acceptance.json", result)
    return result


def _run_acceptance(config_path, bundle_paths, output_dir, *, allow_model_requests=False,
                    backbone_profile=None, compatibility_report=None):
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(output)
    report, selected = preflight(config_path, bundle_paths)
    experiment_dir = Path("runs/experiments") / load_config(config_path)["name"]
    if allow_model_requests and experiment_dir.exists():
        raise FileExistsError(f"Acceptance cannot automatically resume or retry existing jobs: {experiment_dir}")
    write_artifact(output / "preflight.json", report)
    if backbone_profile:
        write_artifact(output / "backbone_profile.json", backbone_profile)
        write_artifact(output / "prepared_config.json", load_config(config_path))
    if compatibility_report:
        write_artifact(output / "compatibility.json", {
            "probe_result_path": str(compatibility_report),
            "probe_result_sha256": artifact_sha256(compatibility_report),
            "scope": "transport_compatibility_not_pilot_execution_authorization"})
    selected_paths = []
    for dataset, bundle in selected.items():
        path = output / "selected_tasks" / dataset / "tasks.json"
        write_artifact(path, bundle)
        selected_paths.append(path)
    if not allow_model_requests:
        return report
    if not report["credentials_configured"]:
        raise ValueError("No configured API credentials; no model requests were made")
    # The CLI flag is an explicit operator gate. Offline readiness never implies consent.
    write_artifact(output / "execution_authorization.json", {
        "allow_model_requests": True, "config_sha256": report["config_sha256"],
        "preflight_sha256": artifact_sha256(output / "preflight.json"),
        "maximum_chat_request_attempts": report["maximum_chat_request_attempts"],
    })
    def validate_job(run_dir, job):
        return validate_pilot_job(run_dir, job, output / "selected_tasks" / job["dataset"] / "tasks.json")

    experiment_dir = run_matrix(config_path, resume=False, job_validator=validate_job)
    return acceptance_results(experiment_dir, selected_paths, output)


def run_acceptance(config_path, bundle_paths, output_dir, *, allow_model_requests=False,
                   backbone_profile=None, compatibility_report=None):
    if not backbone_profile:
        if compatibility_report:
            raise ValueError("A compatibility report requires an explicit backbone profile")
        return _run_acceptance(config_path, bundle_paths, output_dir, allow_model_requests=allow_model_requests)
    from .backbone_profiles import load_backbone_profile, applied_profile, acceptance_config
    profile = load_backbone_profile(backbone_profile)
    if profile["family"] == "claude" and (allow_model_requests or compatibility_report):
        if not compatibility_report:
            raise ValueError("Paid Claude acceptance requires a successful bounded compatibility probe")
        from .probe_action_backbone import validate_probe
        validate_probe(compatibility_report, backbone_profile)
    with applied_profile(profile), tempfile.TemporaryDirectory(prefix="action-backbone-config-") as folder:
        path = Path(folder) / "config.json"
        write_artifact(path, acceptance_config(load_config(config_path), profile))
        return _run_acceptance(path, bundle_paths, output_dir, allow_model_requests=allow_model_requests,
                               backbone_profile=profile, compatibility_report=compatibility_report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--bundle_paths", nargs=3, required=True)
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--allow_model_requests", action="store_true")
    parser.add_argument("--backbone_profile")
    parser.add_argument("--compatibility_report", help="Successful bounded live Claude probe; not paid pilot consent")
    args = vars(parser.parse_args())
    result = run_acceptance(**{("config_path" if k == "config" else k): v for k, v in args.items()})
    print(json.dumps({k: v for k, v in result.items() if k != "jobs"}, indent=2))
    if result.get("technical_acceptance_pass") is False:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
