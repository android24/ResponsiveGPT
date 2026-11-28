"""Read-only run audit; never call models, rewrite results, or fill human labels."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from ..application.action_contract import ACTION_INPUT_PROTOCOL, canonical_hash
from ..rag.rag_metrics import NATIVE_DECISION_SOURCES, compute_rag_metrics


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _evidence_snapshot(run_dir, record):
    reference = record.get("evidence_pack_ref")
    if reference:
        path = (run_dir / reference["path"]).resolve()
        if not path.is_relative_to(run_dir.resolve()):
            raise ValueError("Evidence snapshot must be within its source run")
        pack = _load(path)
        if (reference.get("hash_scope") != "canonical_json"
                or canonical_hash(pack) != reference.get("sha256")):
            raise ValueError(f"Evidence snapshot hash mismatch: {path}")
        return pack, "verified_native_snapshot"
    pack = record.get("evidence_pack") or {}
    if pack.get("num_evidence") and not pack.get("evidence_text"):
        return pack, "compact_trace_text_unavailable"
    return pack, "inline_trace_only"


def audit_runs(manifest_path, output_dir):
    manifest_path, output_dir = Path(manifest_path), Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Use a new audit directory; never overwrite review work")
    manifest = _load(manifest_path)
    reports, review_tasks, sources = [], [], []
    seen_runs = set()
    for entry in manifest["runs"]:
        run_dir = Path(entry["run_dir"]).resolve()
        if run_dir in seen_runs:
            raise ValueError(f"Duplicate run: {run_dir}")
        seen_runs.add(run_dir)
        decisions_path = run_dir / "decisions.jsonl"
        tracked = [run_dir / name for name in ("decisions.jsonl", "summary.json", "config.json", "episode_checkpoint.json")]
        before = {str(path): _file_hash(path) for path in tracked if path.exists()}
        config = _load(run_dir / "config.json")
        with decisions_path.open(encoding="utf-8") as stream:
            all_rows = [json.loads(line) for line in stream if line.strip()]
        # A publication metric must not silently include profile-adaptation frames.
        rows = [r for r in all_rows if r.get("experiment_phase", "evaluation") == "evaluation"]
        if not rows:
            raise ValueError(f"No evaluation frames: {run_dir}")
        native = [r for r in rows if r.get("decision_source") in NATIVE_DECISION_SOURCES]
        rag_applicable = any(r.get("rag_mode", "none") != "none" for r in rows)
        query_labels, scene_annotations = Counter(), Counter()
        for row in rows:
            metadata, query = row.get("metadata") or {}, row.get("rag_query") or {}
            for field in ("event_type", "pair_type"):
                value = query.get(field)
                if value and value in [metadata.get(k) for k in ("eventType", "event_type", "pair_type")]:
                    query_labels[field] += 1
            for key in ("event_type", "duration_s", "min_ttc_raw", "min_thw_raw", "min_dhw_raw", "lane_change_direction"):
                if (row.get("scene") or {}).get(key) is not None:
                    scene_annotations[key] += 1
        report = {
            "method": entry["method"], "dataset": config.get("dataset"), "run_dir": str(run_dir),
            "evaluation_frames": len(rows), "excluded_non_evaluation_frames": len(all_rows) - len(rows),
            "native_decisions": len(native), "rag_applicable": rag_applicable,
            "input_protocol_counts": dict(Counter(r.get("action_input_protocol") or "unversioned" for r in rows)),
            "all_frames_use_current_input_protocol": all(r.get("action_input_protocol") == ACTION_INPUT_PROTOCOL for r in rows),
            "query_matches_source_annotation_counts": dict(query_labels),
            "retrospective_scene_field_counts": dict(scene_annotations),
            "rag_metrics": compute_rag_metrics(rows) if rag_applicable else None,
            "native_uncited_ticks": [],
        }
        if rag_applicable:
            for row in native:
                decision = row.get("decision") or {}
                grounding = row.get("output_grounding", row.get("grounding")) or {}
                identity = {"event_index": row["event_index"], "frame_index": row["scene"]["frame_index"]}
                if not grounding.get("used_evidence_ids"):
                    report["native_uncited_ticks"].append(identity)
                pack, status = _evidence_snapshot(run_dir, row)
                reference = row.get("evidence_pack_ref")
                if reference:
                    snapshot_path = run_dir / reference["path"]
                    before[str(snapshot_path)] = _file_hash(snapshot_path)
                review_tasks.append({
                    "task_id": canonical_hash({"run_dir": str(run_dir), **identity}),
                    "method": entry["method"], "dataset": config.get("dataset"),
                    "run_dir": str(run_dir), **identity,
                    "scene": row["scene"], "decision": decision,
                    "evidence_pack": pack, "evidence_text_status": status,
                    "raw_grounding": row.get("grounding"), "output_grounding": grounding,
                    "review": {"reviewer": None, "evidence_relevance": None, "citation_entailment": None,
                               "legal_source_validity": None, "abstention_appropriate": None, "notes": None},
                })
        if before != {path: _file_hash(Path(path)) for path in before}:
            raise ValueError(f"Source files changed during audit: {run_dir}")
        sources.append({"run_dir": str(run_dir), "files_sha256": before})
        reports.append(report)
    result = {
        "schema_version": "action_input_rag_audit_v1", "manifest": str(manifest_path.resolve()),
        "manifest_sha256": _file_hash(manifest_path), "runs": reports, "sources": sources,
        "limitations": [
            "Input protocol is provenance, not proof that every possible information leak is absent.",
            "Query/source label matches are audit flags, not a causal performance estimate.",
            "Citation metrics check identifier membership, not relevance, entailment or statutory validity.",
            "Uncited ticks require relevance review; citations must not be forced to reach 100%.",
            "Historical compact evidence is not reconstructed from the current knowledge base.",
            "These are engineering pilot traces, not formal comparative performance evidence or proof of superiority.",
        ],
    }
    packet = {"schema_version": "rag_model_output_review_v1", "human_labels_completed": False,
              "purpose": "model_output_audit_not_blind_action_annotation",
              "warning": "Contains model predictions. Do not give this packet to blinded action-label reviewers.",
              "tasks": review_tasks}
    output_dir.mkdir(parents=True)
    for name, value in (("audit.json", result), ("rag_review_packet.json", packet)):
        (output_dir / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs_manifest", required=True)
    parser.add_argument("--output_dir", required=True)
    args = parser.parse_args()
    result = audit_runs(args.runs_manifest, args.output_dir)
    print(json.dumps({"audit_dir": args.output_dir, "runs": result["runs"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
