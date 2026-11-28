"""Bounded real-clip input invariance audit, with no model or embedding calls."""

import argparse
from collections import Counter
from dataclasses import asdict, replace
import json
from pathlib import Path
from types import SimpleNamespace

from ..application.baselines import SimpleRiskModel, artifact_sha256
from ..application.online_inputs import RISK_INPUT_PROTOCOL, current_input_metadata, current_risk_scene
from ..evaluation.safety_metrics import compute_frame_safety_metrics, thresholds_for_dataset
from ..interface.adapters.adapter_factory import build_event_adapter, build_sequence_adapter
from ..rag.rag_query_builder import build_rag_query
from .config_loader import load_config
from .experiment_matrix import expand_jobs
from .experiment_fingerprint import METHOD_VERSION
from .import_dilu_seed import write_artifact


def audit(config_path, output_dir, *, max_events=2):
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(output)
    if not 1 <= max_events <= 2:
        raise ValueError("This audit is bounded to one or two events per dataset")
    jobs = expand_jobs(load_config(config_path))
    if not jobs:
        raise ValueError("No configured jobs to audit")
    selected = {}
    for job in jobs:
        if job.mode != "episode":
            raise ValueError("Clip audit requires episode configuration")
        signature = (job.summary_csv, job.sequence_root)
        if job.dataset in selected and signature != selected[job.dataset][0]:
            raise ValueError("Ambiguous sources for dataset")
        selected[job.dataset] = (signature, job)
    reports, sources = [], {str(config_path): artifact_sha256(config_path)}
    for dataset, (_, job) in selected.items():
        sources[job.summary_csv] = artifact_sha256(job.summary_csv)
        adapter = build_event_adapter(dataset, job.summary_csv)
        thresholds = thresholds_for_dataset(dataset)
        records, seen_annotations, frames = [], Counter(), 0
        checks = Counter()
        for index, row in enumerate(adapter.iter_rows()):
            if index >= min(max_events, job.limit or max_events):
                break
            metadata = adapter.row_metadata(row)
            sequence, path, _ = build_sequence_adapter(dataset, metadata, SimpleNamespace(sequence_root=job.sequence_root))
            if sequence is None:
                raise FileNotFoundError(path)
            sequence.validate_schema()
            sources[str(path)] = artifact_sha256(path)
            count = 0
            for scene in sequence.iter_scenes():
                for field in ("event_type", "duration_s", "min_ttc_raw", "min_thw_raw", "min_dhw_raw", "lane_change_direction"):
                    if getattr(scene, field) is not None:
                        seen_annotations[field] += 1
                count += 1
                clean = current_risk_scene(scene)
                poisoned = replace(scene, event_type="FUTURE_LABEL_SENTINEL", duration_s=9999.,
                                   min_ttc_raw=.00001, min_thw_raw=.00002, min_dhw_raw=.00003,
                                   lane_change=True, lane_change_direction="future_left", vrus_present=True)
                clean_poisoned = current_risk_scene(poisoned)
                checks["scene_annotation_invariance"] += int(asdict(clean) == asdict(clean_poisoned))
                safety = compute_frame_safety_metrics(clean, thresholds)
                checks["current_physics_unchanged"] += int(asdict(safety) == asdict(compute_frame_safety_metrics(scene, thresholds)))
                checks["baseline_feature_invariance"] += int(
                    SimpleRiskModel.extract_features(clean, safety) == SimpleRiskModel.extract_features(clean_poisoned, safety))
                query = build_rag_query(dataset=dataset, scene=clean, frame_safety=safety,
                                        metadata=current_input_metadata(metadata), rag_mode="full")
                changed = {**metadata, "eventType": "FUTURE_LABEL_SENTINEL", "pair_type": "vehicle_pedestrian",
                           "peak_frame": 9999999, "max_drac": 99999., "clip_file": "FUTURE_LABEL.csv"}
                other_query = build_rag_query(dataset=dataset, scene=clean_poisoned, frame_safety=safety,
                                              metadata=current_input_metadata(changed), rag_mode="full")
                checks["rag_query_annotation_invariance"] += int(query == other_query)
            if count == 0:
                raise ValueError(f"No usable frames: {path}")
            frames += count
            records.append({"event_index": index, "clip": str(path), "usable_frames": count})
        if not records:
            raise ValueError(f"No episodes: {dataset}")
        reports.append({"dataset": dataset, "episodes": records, "frames": frames,
                        "source_annotation_presence_counts": dict(seen_annotations),
                        "checks_passed_frames": dict(checks), "passed": all(v == frames for v in checks.values())})
    if any(artifact_sha256(path) != value for path, value in sources.items()):
        raise ValueError("Input files changed during audit")
    result = {"schema_version": "risk_input_invariance_audit_v1", "method_version": METHOD_VERSION,
              "input_protocol": RISK_INPUT_PROTOCOL, "source_sha256": sources,
              "reports": reports, "passed": all(r["passed"] for r in reports),
              "model_calls": 0, "embedding_calls": 0, "human_labels_created": 0,
              "limits": ["Only the selected prefix was checked, not full dataset coverage.",
                         "Conditioned on curated clips, ego and primary interaction targets.",
                         "Invariance is engineering evidence, not model quality or real-time performance.",
                         "No original source annotations or historical runs were overwritten."]}
    write_artifact(output / "audit.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--max_events", type=int, default=2)
    args = parser.parse_args()
    result = audit(args.config, args.output_dir, max_events=args.max_events)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
