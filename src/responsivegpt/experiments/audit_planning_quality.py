"""Offline forecast-window diagnostics; never regenerate or replace run results."""

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from types import SimpleNamespace

from ..application.baselines import artifact_sha256
from ..application.online_inputs import RISK_INPUT_PROTOCOL
from ..evaluation import planning_quality as legacy
from .import_dilu_seed import write_artifact


ANALYSIS_VERSION = "planning_forecast_audit_v1"
FLAGS = ("unsafe_ttc", "unsafe_drac", "unsafe_dcpa", "unsafe_future_distance")
ENDPOINTS = ("any_unsafe_or_high_index", "index_ge_0_65")


def _number(value):
    try:
        return (not isinstance(value, bool) and isinstance(value, (int, float))
                and math.isfinite(value))
    except OverflowError:
        return False


def _positive(value, name):
    if not _number(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")


def _any_known(values):
    if any(v is True for v in values):
        return True
    return False if values and all(v is False for v in values) else None


def proxy_labels(metrics):
    index = metrics.get("physical_risk_index")
    high = index >= .65 if _number(index) and 0 <= index <= 1 else None
    flags = [metrics.get(k) if type(metrics.get(k)) is bool else None for k in FLAGS]
    return {"any_unsafe_or_high_index": _any_known([*flags, high]), "index_ge_0_65": high}


def _frames(rows):
    ids = [r["scene"]["frame_index"] for r in rows]
    if not ids or any(type(f) is not int or f < 0 for f in ids):
        raise ValueError("Nonempty integer source frame IDs required")
    if any(a >= b for a, b in zip(ids, ids[1:])):
        raise ValueError("Source frame IDs must strictly increase; no duplicate frames")
    if any(r["frame_safety"].get("frame_index", f) != f for f, r in zip(ids, rows)):
        raise ValueError("Safety/scene source frame mismatch")
    return ids


def diagnose_forecast(record, rows, *, frame_rate_hz, legacy_horizon_frames):
    _positive(frame_rate_hz, "frame_rate_hz")
    if type(legacy_horizon_frames) is not int or legacy_horizon_frames <= 0:
        raise ValueError("legacy_horizon_frames must be a positive integer")
    ids = _frames(rows)
    frame = record.get("frame_index")
    if type(frame) is not int or frame not in ids:
        raise ValueError("Planning source frame is absent from observed frames")
    position = ids.index(frame)
    plan = record.get("planning") or {}
    forecast = plan.get("risk_forecast") or {}
    level = str(forecast.get("risk_level", "unknown")).lower()
    predicted = level == "high" if level in {"low", "medium", "high"} else None
    horizon = forecast.get("time_horizon_s")
    reasons = []
    if plan.get("diagnostics", {}).get("fallback") or record.get("planning_success") is False:
        reasons.append("planning_failed_or_fallback")
    if predicted is None:
        reasons.append("forecast_unknown_or_invalid")
    # Evaluate discrete source-frame times in (issue, issue + horizon], not row offsets.
    duration_frames = horizon * frame_rate_hz if _number(horizon) and horizon > 0 else None
    span = math.floor(duration_frames + 1e-9) if _number(duration_frames) else 0
    if span <= 0:
        reasons.append("invalid_or_subframe_horizon")
    end = frame + span
    future = [r for f, r in zip(ids, rows) if frame < f <= end] if span else []
    observed_end = min(end, ids[-1])
    missing_internal = max(0, observed_end - frame - len(future))
    truncated = max(0, end - ids[-1]) if span else 0
    if missing_internal:
        reasons.append("missing_source_frames")
    if truncated:
        reasons.append("right_censored_window")
    labels = {name: _any_known([proxy_labels(r["frame_safety"])[name] for r in future])
              for name in ENDPOINTS}
    old_pos = record.get("frame_pos")
    aligned = type(old_pos) is int and 0 <= old_pos < len(rows) and ids[old_pos] == frame
    old_window = rows[old_pos:old_pos + legacy_horizon_frames] if aligned else []
    return {
        "event_index": record["event_index"], "frame_index": frame,
        "forecast_level": level, "predicted_high": predicted,
        "forecast_horizon_s": horizon if _number(horizon) else None,
        "legacy_position_matches_source": aligned,
        "legacy_window": {"includes_current_frame": True, "observed_frames": len(old_window),
                          "last_frame_offset_s": ((old_window[-1]["scene"]["frame_index"] - frame)
                                                  / frame_rate_hz) if old_window else None},
        "aligned_window": {"start_exclusive": frame, "end_inclusive": end if span else None,
                           "expected_frames": span, "observed_frames": len(future),
                           "missing_internal_frames": missing_internal,
                           "right_censored_frames": truncated},
        "current_proxy_labels": proxy_labels(rows[position]["frame_safety"]),
        "observed_future_proxy_labels": labels,
        "eligible": not reasons,
        "exclusion_reasons": reasons,
        "scorable_endpoints": {name: not reasons and label is not None for name, label in labels.items()},
    }


def summarize(records):
    endpoints = {}
    for name in ENDPOINTS:
        counts = Counter({k: 0 for k in ("tp", "fp", "fn", "tn")})
        for row in records:
            if row["scorable_endpoints"][name]:
                pred, target = row["predicted_high"], row["observed_future_proxy_labels"][name]
                counts["tp" if pred and target else "fp" if pred else "fn" if target else "tn"] += 1
        tp, fp, fn, tn = (counts[k] for k in ("tp", "fp", "fn", "tn"))
        endpoints[name] = {"scored_forecasts": sum(counts.values()), "confusion": dict(counts),
                           "recall": tp / (tp + fn) if tp + fn else None,
                           "precision": tp / (tp + fp) if tp + fp else None,
                           "miss_rate": fn / (tp + fn) if tp + fn else None,
                           "false_alarm_rate": fp / (fp + tn) if fp + tn else None,
                           "unknown_target_windows": sum(r["eligible"] and not r["scorable_endpoints"][name]
                                                         for r in records)}
    return {"forecasts": len(records), "eligible_forecasts": sum(r["eligible"] for r in records),
            "exclusion_reason_counts": dict(Counter(x for r in records for x in r["exclusion_reasons"])),
            "forecast_level_counts": dict(Counter(r["forecast_level"] for r in records)),
            "endpoints": endpoints}


def hint_freshness(plans, rows):
    successful = [p for p in plans if p.get("planning_success") is not False
                  and not p["planning"].get("diagnostics", {}).get("fallback")]
    records = []
    for row in rows:
        if row.get("decision_source") not in {"llm", "llm_cache_hit"}:
            continue
        frame = row["scene"]["frame_index"]
        candidates = [p for p in successful if p["event_index"] == row["event_index"]
                      and p["frame_index"] <= frame]
        latest = max(candidates, key=lambda p: p["frame_index"]) if candidates else None
        used = bool(row["decision"].get("_planning_hint_used"))
        age = frame - latest["frame_index"] if latest else None
        validity = ((latest["planning"].get("staleness_control") or {}).get("valid_for_frames")
                    if latest else None)
        known = age is not None and type(validity) is int and validity >= 0
        records.append({"event_index": row["event_index"], "frame_index": frame,
                        "hint_used": used, "age_source_frames": age, "valid_for_frames": validity,
                        "stale": age > validity if known else None})
    return {"native_decisions": len(records), "hint_used_native_decisions": sum(r["hint_used"] for r in records),
            "stale_hint_used_native_decisions": sum(r["hint_used"] and r["stale"] is True for r in records),
            "unknown_freshness_used_native_decisions": sum(r["hint_used"] and r["stale"] is None for r in records),
            "basis": "latest_successful_plan_same_episode_source_frame_age_not_wall_clock",
            "records": records}


def _jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def audit(manifest_path, output_dir, *, frame_rate_hz, legacy_horizon_frames):
    _positive(frame_rate_hz, "frame_rate_hz")
    if type(legacy_horizon_frames) is not int or legacy_horizon_frames <= 0:
        raise ValueError("legacy_horizon_frames must be a positive integer")
    output, manifest_path = Path(output_dir), Path(manifest_path)
    if output.exists():
        raise FileExistsError("Use a fresh audit directory; never overwrite results or reviews")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sources = {str(manifest_path.resolve()): artifact_sha256(manifest_path)}
    reports, all_records, seen = [], [], set()
    for entry in manifest["runs"]:
        root = Path(entry["run_dir"]).resolve()
        if root in seen:
            raise ValueError("Duplicate run")
        seen.add(root)
        for name in ("config.json", "summary.json", "episode_checkpoint.json", "planning_trace.jsonl",
                     "decisions.jsonl", "episode_summary.jsonl"):
            path = root / name
            if path.exists():
                sources[str(path)] = artifact_sha256(path)
        config = json.loads((root / "config.json").read_text(encoding="utf-8"))
        if config.get("baseline_variant") != "responsivegpt_full":
            continue
        policy = config.get("input_policy") or {}
        if (policy.get("current_frame_input_eligible") is not True
                or policy.get("protocol") != RISK_INPUT_PROTOCOL
                or policy.get("mode") != "episode" or policy.get("frame_selection") != "all"):
            raise ValueError("Audit requires versioned episode/all current-frame inputs")
        rows = [r for r in _jsonl(root / "decisions.jsonl") if r.get("experiment_phase", "evaluation") == "evaluation"]
        plans = [r for r in _jsonl(root / "planning_trace.jsonl") if r.get("experiment_phase", "evaluation") == "evaluation"]
        episodes = [r for r in _jsonl(root / "episode_summary.jsonl") if r.get("experiment_phase", "evaluation") == "evaluation"]
        if not plans:
            raise ValueError("No evaluation planning records")
        if len({(r["event_index"], r["frame_index"]) for r in plans}) != len(plans):
            raise ValueError("Duplicate planning tick")
        by_event, plans_by_event = defaultdict(list), defaultdict(list)
        for row in rows:
            by_event[row["event_index"]].append(row)
            source_fps = (row.get("metadata") or {}).get("fps")
            if source_fps is not None and source_fps != frame_rate_hz:
                raise ValueError("Explicit FPS contradicts logged source metadata")
        for record in plans:
            plans_by_event[record["event_index"]].append(record)
        if len({e["event_index"] for e in episodes}) != len(episodes):
            raise ValueError("Duplicate episode summary")
        episode_map = {e["event_index"]: e for e in episodes}
        details, old_results = [], []
        for event_index, event_plans in plans_by_event.items():
            event_rows = by_event[event_index]
            for record in event_plans:
                detail = diagnose_forecast(record, event_rows, frame_rate_hz=frame_rate_hz,
                                           legacy_horizon_frames=legacy_horizon_frames)
                detail.update(dataset=config["dataset"], run_dir=str(root))
                if not detail["legacy_position_matches_source"]:
                    raise ValueError("Legacy row position mismatch; cannot reproduce old score")
                details.append(detail)
            prior = legacy.compute_planning_quality(event_plans,
                        [SimpleNamespace(**r["frame_safety"]) for r in event_rows],
                        [r["decision"] for r in event_rows], horizon=legacy_horizon_frames)
            logged = episode_map[event_index]["planning_quality"]
            if any(prior.get(k) != logged.get(k) for k in prior):
                raise ValueError("Legacy calculation does not reproduce the logged episode; check horizon/version")
            old_results.append({"event_index": event_index, "recomputed": prior, "matches_logged": True})
        reports.append({"dataset": config["dataset"], "run_dir": str(root), "legacy_episodes": old_results,
                        "aligned_diagnostics": summarize(details), "records": details,
                        "planning_hint_freshness": hint_freshness(plans, rows)})
        all_records.extend(details)
    if not reports:
        raise ValueError("No full-method planning runs")
    if any(artifact_sha256(p) != h for p, h in sources.items()):
        raise ValueError("Source changed during audit")
    result = {"analysis_version": ANALYSIS_VERSION, "analysis_code_sha256": artifact_sha256(__file__),
              "legacy_scorer_sha256": artifact_sha256(legacy.__file__), "source_sha256": sources,
              "frame_rate_hz": frame_rate_hz, "fps_provenance": "explicit_analyst_input_checked_against_available_logged_fps",
              "legacy_horizon_frames": legacy_horizon_frames, "reports": reports,
              "pooled_descriptive_diagnostics": summarize(all_records),
              "model_requests": 0, "human_labels_created": 0, "raw_results_modified": False,
              "limitations": ["Post-hoc diagnostic, not a preregistered main endpoint or causal planning ablation.",
                  "Both targets are physical proxies, not human labels, observed collisions or legal judgments.",
                  "Any-unsafe includes medium-threshold flags; index>=0.65 is a separate sensitivity endpoint, not a tuned replacement.",
                  "Logged safety flags can hide unavailable underlying measurements; complete frames do not guarantee complete sensing.",
                  "Incomplete windows are excluded regardless of observed positives; report coverage and selection bias.",
                  "Issue-time forecast alignment does not account for request latency or actual control outcomes.",
                  "Legacy reactive consistency uses risk/text heuristics and is not an action-correctness metric.",
                  "Legacy runner metrics remain unchanged; a prospective forecast target must be frozen before main-metric migration."]}
    write_artifact(output / "audit.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs_manifest", required=True)
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--frame_rate_hz", required=True, type=float)
    parser.add_argument("--legacy_horizon_frames", required=True, type=int)
    args = parser.parse_args()
    result = audit(args.runs_manifest, args.output_dir, frame_rate_hz=args.frame_rate_hz,
                   legacy_horizon_frames=args.legacy_horizon_frames)
    print(json.dumps({"output_dir": args.output_dir, "diagnostics": result["pooled_descriptive_diagnostics"]}, indent=2))


if __name__ == "__main__":
    main()
