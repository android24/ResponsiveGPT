import os
import json
import csv
import hashlib
import random
import time
from collections import Counter
from copy import deepcopy
from pathlib import Path
from ..experiments.selection_manifest import (SelectionConfig, selection_config, build_selection_manifest,
    validate_selection_manifest, manifest_hash, SELECTION_VERSION, census_candidates)

from ..evaluation.frame_record_schema import FRAME_SCHEMA_VERSION, FrameRecord, ensure_frame_file, write_frame_record, metric_frame_values
from ..evaluation.metric_observation import METRIC_VERSION,finite,pool_observations,metric_from_record
from ..application.call_identity import semantic_hash
from ..application.cache_scope import private_cache_scope
from ..application.runtime_resources import append_history,HISTORY_FRAMES,MAX_RUN_FRAMES,RAG_TOP_K
from ..application.temporal_inputs import TaskClock,TemporalInputGate,load_feedback_schedule
from ..infrastructure.atomic_io import atomic_json,atomic_bytes,append_json_record
from ..application.run_recovery import checkpoint_commit,preserve_recovery_inputs,valid_jsonl_prefix,iter_valid_jsonl_bytes
from dataclasses import asdict, replace

from ..evaluation.metrics import compute_step_metrics
from ..evaluation.classification import compute_confusion_and_scores
from ..evaluation.trigger_plotter import TriggerPlotter
from .llm_call_policy import (
    llm_call_reasons,
    risk_phase_from_safety,
    fallback_decision_from_physics,
)

from ..evaluation.safety_metrics import (
    thresholds_for_dataset,
    compute_frame_safety_metrics,
    aggregate_episode_safety_metrics,
    compute_llm_physics_alignment,
    compute_behavior_safety_metrics,
)

from .adapters.adapter_factory import build_event_adapter, build_sequence_adapter
from ..evaluation.round_labels import derive_round_risk_label_from_summary_row
from ..evaluation.ind_labels import derive_ind_risk_label

from ..application.planning_memory import PlanningMemory
from ..application.planning_policy import planning_policy, planning_refresh_decision
from ..application.planning_service import PlanningService
from ..application.budget_governor import BudgetGovernor
from ..application.case_memory import (
    CausalCaseMemory,
    build_case_memory_query,
    case_memory_hint_text,
)
from ..application.baselines import BASELINE_PROTOCOL_VERSION, normalize_baseline_variant, recording_id_from_metadata, is_dilu_method
from ..infrastructure.llm_jiekou import LLMBudgetExceeded, is_fatal_api_error
from ..experiments.stratified_sampler import _allocate_quotas
from ..application.planning_formatter import (
    summarize_scene,
    summarize_safety,
    summarize_decision,
    compact_json,
)
from ..evaluation.planning_quality import compute_planning_quality
from ..evaluation.planning_freshness import compute_planning_freshness_metrics

from ..rag import (
    RAGOrchestrator,
    validate_grounding,
    repair_decision_evidence_fields,
    compute_rag_metrics,
)


def append_jsonl(path: str, obj: dict):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    append_json_record(path,obj)


def _read_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, "r", encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _increment_distribution(summary: dict, field: str, key: str, count: int = 1) -> None:
    bucket = summary.setdefault(field, {})
    bucket[str(key or "unknown")] = int(bucket.get(str(key or "unknown"), 0) or 0) + int(count)


def _atomic_write_json(path: str, obj: dict) -> None:
    atomic_json(path,obj)


def _file_sha256(path: str) -> str:
    file_path = Path(path)
    if not path or not file_path.is_file():
        return ""
    digest = hashlib.sha256()
    with file_path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _profile_stratum_key(row: dict) -> tuple[str, str, str, str]:
    return (
        str(row.get("risk_stratum", "unknown")),
        str(row.get("event_type", row.get("eventType", "unknown"))),
        str(row.get("dataset_risk_label", row.get("risk_label", ""))),
        str(row.get("vru_present", row.get("vrus_present", ""))),
    )


def _serialized_stratum_counts(
    event_indices: list[int] | set[int],
    strata_rows: list[dict] | None,
) -> list[dict]:
    if not strata_rows:
        return []
    counts = Counter(
        _profile_stratum_key(strata_rows[event_index])
        for event_index in event_indices
    )
    return [
        {
            "risk_stratum": key[0],
            "event_type": key[1],
            "dataset_risk_label": key[2],
            "vru_present": key[3],
            "count": count,
        }
        for key, count in sorted(counts.items())
    ]


def _capture_episode_state(
    summary: dict,
    service,
    rag_phase_stats: dict,
    *,
    processed_events: int,
    adapted_profile_saved: bool,
) -> dict:
    return {
        "summary": deepcopy(summary),
        "profile": deepcopy(service.repo.load()),
        "llm_usage_state": deepcopy(
            service.llm.export_usage_state()
        ),
        "rag_phase_stats": deepcopy(rag_phase_stats),
        "processed_events": processed_events,
        "adapted_profile_saved": adapted_profile_saved,
    }


def _restore_episode_state(
    snapshot: dict,
    summary: dict,
    service,
    rag_phase_stats: dict,
) -> tuple[int, bool]:
    summary.clear()
    summary.update(deepcopy(snapshot["summary"]))
    if service.repo.load() != snapshot["profile"]:
        service.repo.save(deepcopy(snapshot["profile"]))
    service.llm.import_usage_state(
        deepcopy(snapshot["llm_usage_state"])
    )
    rag_phase_stats.clear()
    rag_phase_stats.update(
        deepcopy(snapshot["rag_phase_stats"])
    )
    return (
        int(snapshot["processed_events"]),
        bool(snapshot["adapted_profile_saved"]),
    )


def _prune_jsonl_to_events(path: str, completed: set[int]) -> None:
    if not os.path.exists(path):
        return
    covered=0;changed=False
    for line,row in iter_valid_jsonl_bytes(path):
        covered+=len(line)
        if int(row.get('event_index',-1)) not in completed:changed=True
    if not changed and covered==os.path.getsize(path):return
    preserve_recovery_inputs(Path(path).parent,[Path(path).name])
    data=bytearray()
    for line,row in iter_valid_jsonl_bytes(path):
        if int(row.get('event_index',-1)) in completed:data.extend(line)
    atomic_bytes(path,bytes(data))


def _prune_frame_csv_to_events(path: str, completed: set[int]) -> None:
    if not os.path.exists(path):
        return
    changed=False
    with open(path,'r',encoding='utf-8',newline='') as stream:
        reader=csv.reader(stream);next(reader,None)
        for row in reader:
            try:keep=int(row[0]) in completed
            except (ValueError,IndexError):keep=False
            if not keep:changed=True;break
    if not changed:return
    preserve_recovery_inputs(Path(path).parent,[Path(path).name])
    with open(path, "r", encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    if not rows:
        return
    kept = [rows[0]]
    for row in rows[1:]:
        try:
            event_index = int(row[0])
        except Exception:
            continue
        if event_index in completed:
            kept.append(row)
    import io
    stream=io.StringIO(newline='');csv.writer(stream).writerows(kept)
    atomic_bytes(path,stream.getvalue().encode())


def safe_len(x) -> int:
    if x is None:
        return 0
    try:
        return len(x)
    except Exception:
        return 0


def safe_trigger_type(trigger_item) -> str:
    if isinstance(trigger_item, dict):
        return str(trigger_item.get("trigger_type", "unknown"))
    if hasattr(trigger_item, "trigger_type"):
        return str(trigger_item.trigger_type)
    return "unknown"


def safe_dict(obj):
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "__dict__"):
        return dict(obj.__dict__)
    return {"value": str(obj)}


def safe_list_dict(items):
    return [safe_dict(x) for x in items] if items else []


def planning_reactive_conflict(planning_memory: PlanningMemory, recent_decisions: list[dict]) -> tuple[bool, dict]:
    if not recent_decisions:
        return False, {}
    planning = planning_memory.get() if planning_memory is not None else {}
    if not isinstance(planning, dict):
        return False, {}
    forecast = planning.get("risk_forecast", {}) or {}
    strategy = planning.get("recommended_strategy", {}) or {}
    guidance = planning.get("reactive_guidance", {}) or {}
    plan_text = " ".join([
        str(forecast.get("risk_level", "")),
        str(strategy.get("strategy", "")),
        " ".join(str(x) for x in guidance.get("avoid_actions", []) or []),
        " ".join(str(x) for x in guidance.get("preferred_actions", []) or []),
        str(guidance.get("fast_rule_hint", "")),
    ]).lower()
    decision = recent_decisions[-1] or {}
    decision_text = " ".join([
        str(decision.get("risk_level", "")),
        str(decision.get("recommended_action", "")),
        str(decision.get("warning", "")),
        str(decision.get("reason", "")),
    ]).lower()
    planning_safety = any(
        token in plan_text
        for token in (
            "high", "critical", "decelerate", "brake", "yield",
            "increase", "headway", "caution", "stop", "slow",
            "avoid", "危险", "减速", "制动", "让行", "安全距离",
        )
    )
    reactive_relaxed = any(
        token in decision_text
        for token in (
            "low", "maintain", "accelerate", "keep", "proceed",
            "保持当前", "加速", "低",
        )
    )
    reactive_flags_violation = bool(decision.get("is_potential_violation"))
    conflict = bool(planning_safety and reactive_relaxed and not reactive_flags_violation)
    return conflict, {
        "planning_safety_oriented": planning_safety,
        "reactive_relaxed": reactive_relaxed,
        "reactive_flags_violation": reactive_flags_violation,
        "planning_strategy": strategy.get("strategy"),
        "planning_risk_level": forecast.get("risk_level"),
        "reactive_risk_level": decision.get("risk_level"),
    }


def derive_dataset_risk_label(dataset: str, row: dict, args) -> bool:
    dataset = dataset.lower()

    if dataset == "highd":
        try:
            min_ttc = float(row["minTTC"]) if row.get("minTTC") else None
        except Exception:
            min_ttc = None

        try:
            min_thw = float(row["minTHW"]) if row.get("minTHW") else None
        except Exception:
            min_thw = None

        if min_ttc is not None and min_ttc < 3.0:
            return True
        if min_thw is not None and min_thw < 0.5:
            return True
        return False

    if dataset == "round":
        return derive_round_risk_label_from_summary_row(
            row,
            ttc_threshold=args.ttc_threshold,
            distance_threshold=args.distance_threshold,
        )

    if dataset == "ind":
        return derive_ind_risk_label(
            row,
            ttc_threshold=args.ttc_threshold,
            distance_threshold=args.distance_threshold,
            drac_threshold=args.drac_threshold,
        )

    raise ValueError("dataset must be one of: highd / round / ind")


def init_summary(args, template_profile_path: str):
    return {
        "dataset": args.dataset,
        "mode": args.mode,
        "baseline_variant": normalize_baseline_variant(
            getattr(args, "baseline_variant", "responsivegpt_full")
        ),
        "dry_run": bool(getattr(args, "dry_run", False)),
        "inspect_only": bool(getattr(args, "inspect_only", False)),
        "total_events": 0,
        "total_frames": 0,
        "dataset_risk_true": 0,
        "episode_llm_violation_true": 0,
        "episode_agreement": 0,
        "missing_files": 0,
        "missing_clips": 0,
        "missing_scenes": 0,
        "empty_sequences": 0,
        "rows_seen": 0,
        "row_start_index": int(getattr(args, "start_index", 0) or 0),
        "row_end_index": selection_config(args).end_index,
        "shard_id": selection_config(args).shard_id,
        "num_shards": int(getattr(args, "num_shards", 0) or 0),
        "rows_skipped_by_range": 0,
        "rows_skipped_by_shard": 0,
        "frame_selection": str(getattr(args, "frame_selection", "all") or "all"),
        "critical_top_k": int(getattr(args, "critical_top_k", 5) or 5),
        "candidate_frames": 0,
        "selected_frames": 0,
        "max_llm_calls": int(getattr(args, "max_llm_calls", 0) or 0),
        "max_planning_calls": int(getattr(args, "max_planning_calls", 0) or 0),
        "max_reactive_api_attempts": int(
            getattr(args, "max_reactive_api_attempts", 0) or 0
        ),
        "max_reactive_tokens": int(
            getattr(args, "max_reactive_tokens", 0) or 0
        ),
        "max_planning_api_attempts": int(
            getattr(args, "max_planning_api_attempts", 0) or 0
        ),
        "max_planning_tokens": int(
            getattr(args, "max_planning_tokens", 0) or 0
        ),
        "llm_budget_exhausted_frames": 0,
        "planning_budget_exhausted_frames": 0,
        "llm_budget_exhausted": False,
        "planning_budget_exhausted": False,
        
        # LLM 调用统计
        "llm_calls": 0,
        "llm_cache_hits": 0,
        "llm_cache_misses": 0,
        "llm_attempts": 0,
        "llm_error_count": 0,
        "timeout_count": 0,
        "connection_error_count": 0,
        "rate_limit_count": 0,
        "other_llm_error_count": 0,
        "non_llm_frames": 0,
        "llm_call_rate": 0.0,
        "fallback_frame_count": 0,
        "fallback_frame_rate": 0.0,
        "llm_error_cooldown_frames": int(
            getattr(args, "llm_error_cooldown_frames", 0) or 0
        ),
        "llm_error_cooldown_activations": 0,
        "llm_error_cooldown_skipped_frames": 0,
        "rag_evidence_debounce_frames": int(
            getattr(args, "rag_evidence_debounce_frames", 0) or 0
        ),
        "rag_evidence_change_raw_count": 0,
        "rag_evidence_change_confirmed_count": 0,
        "rag_evidence_change_debounced_frames": 0,
        "grounding_refresh_debounce_frames": int(
            getattr(args, "grounding_refresh_debounce_frames", 0) or 0
        ),
        "grounding_refresh_raw_count": 0,
        "grounding_refresh_confirmed_count": 0,
        "grounding_refresh_debounced_frames": 0,
        "reactive_frames": 0,
        "dry_run_frames": 0,
        "inspect_frames": 0,

        "planning_calls": 0,
        "planning_cache_hits": 0,
        "planning_cache_misses": 0,
        "planning_failures": 0,
        "planning_llm_attempts": 0,
        "planning_reuse_frames": 0,
        "planning_reactive_conflict_frames": 0,
        "phase_transition_count": 0,
        "risk_phase_distribution": {},
        "planning_refresh_reason_distribution": {},
        "planning_reuse_reason_distribution": {},
        "llm_call_reason_distribution": {},
        "llm_skip_reason_distribution": {},
        "rag_cache_hits": 0,
        "rag_cache_misses": 0,
        "case_memory": {},
        "budget_governor": {},

        "profile_name": args.profile_name,
        "template_profile_path": template_profile_path,
        "experiment_fingerprint": str(
            getattr(args, "experiment_fingerprint", "") or ""
        ),
        "method_version": str(getattr(args, "method_version", "") or ""),
        "repeat_seed": int(getattr(args, "repeat_seed", 0) or 0),
        "episode_order_seed": int(
            getattr(args, "episode_order_seed", 0) or 0
        ),
        "ablation": {
            "use_trigger": bool(args.use_trigger),
            "use_profile_learner": bool(args.use_profile_learner),
            "use_retriever": bool(args.use_retriever),
            "history_window": args.history_window,
        },
    }


def make_empty_rag_result(dataset, scene, metadata=None, budget="reactive"):
    return {
        "rag_mode": "none",
        "rag_query": {
            "query_text": "",
            "dataset": dataset,
            "event_type": getattr(scene, "event_type", None),
            "metadata": metadata or {},
        },
        "retrieved": [],
        "reranked": [],
        "evidence_pack": {
            "budget": budget,
            "num_evidence": 0,
            "items": [],
            "evidence_text": "No RAG evidence available.",
        },
    }


def make_empty_grounding():
    return {
        "available_evidence_ids": [],
        "used_evidence_ids": [],
        "valid_used_evidence_ids": [],
        "hallucinated_evidence_ids": [],
        "evidence_support_level": "none",
        "is_grounded": False,
    }


def select_critical_frame_positions(scenes, frame_safety_metrics, top_k: int = 5) -> list[int]:
    if not scenes:
        return []

    top_k = max(1, int(top_k or 1))
    selected = {0, len(scenes) - 1}

    scored = []
    for pos, safety in enumerate(frame_safety_metrics):
        risk = getattr(safety, "physical_risk_index", None)
        if isinstance(risk, (int, float)):
            scored.append((float(risk), pos))

    scored.sort(key=lambda item: (-item[0], item[1]))
    for _, pos in scored[:top_k]:
        selected.add(pos)

    # Keep local context around the most critical frames so sparse runs still
    # preserve short-term interaction dynamics instead of isolated snapshots.
    for _, pos in scored[: min(top_k, 3)]:
        if pos > 0:
            selected.add(pos - 1)
        if pos + 1 < len(scenes):
            selected.add(pos + 1)

    return sorted(selected)


def compact_evidence_pack_for_trace(evidence_pack: dict) -> dict:
    evidence_pack = evidence_pack or {}
    compact_items = []
    for item in evidence_pack.get("items", []) or []:
        if not isinstance(item, dict):
            continue
        compact_items.append({
            "evidence_id": item.get("evidence_id"),
            "doc_type": item.get("doc_type"),
            "title": item.get("title"),
            "source": item.get("source"),
            "severity": item.get("severity"),
            "score": item.get("score"),
            "rerank_score": item.get("rerank_score"),
        })
    return {
        "budget": evidence_pack.get("budget"),
        "num_evidence": evidence_pack.get("num_evidence", len(compact_items)),
        "items": compact_items,
        "evidence_text": "",
    }


def semantic_evidence_signature(evidence_pack: dict, *, top_k: int = 3) -> tuple:
    """
    Build a coarse RAG signature for refresh gating.

    Exact evidence_id changes are too sensitive for adjacent traffic frames:
    a small top-k reorder can otherwise force a reactive LLM call on every
    risky frame. Grounding validation still uses exact evidence ids; this
    signature is only for deciding whether the evidence context changed enough
    to refresh the fast decision.
    """
    evidence_pack = evidence_pack or {}
    top_k = max(1, int(top_k or 1))
    items = evidence_pack.get("items", []) or []
    signature_items = []
    for item in items[:top_k]:
        if not isinstance(item, dict):
            continue
        signature_items.append((
            str(item.get("doc_type") or ""),
            str(item.get("source") or ""),
            str(item.get("severity") or ""),
            tuple(sorted(str(x) for x in item.get("dataset_tags", []) or [])),
            tuple(sorted(str(x) for x in item.get("scenario_tags", []) or [])),
            tuple(sorted(str(x) for x in item.get("metric_tags", []) or [])),
            tuple(sorted(str(x) for x in item.get("risk_tags", []) or [])),
        ))
    return tuple(signature_items)


def error_kind(exc: Exception) -> str:
    if is_fatal_api_error(exc):
        return "fatal_api"
    text = str(exc).lower()
    name = exc.__class__.__name__.lower()
    if "timeout" in text or "timed out" in text or "timeout" in name:
        return "timeout"
    if "connection" in text or "connection" in name:
        return "connection"
    if "rate" in text and "limit" in text:
        return "rate_limit"
    return "other"


def select_experiment_rows(
    rows,
    *,
    start_index: int = 0,
    end_index: int = -1,
    shard_id: int = -1,
    num_shards: int = 0,
    episode_order_seed: int = 0,
) -> tuple[list[tuple[int, object]], dict[str, int]]:
    rows = list(rows)
    cfg = SelectionConfig.from_mapping(dict(start_index=start_index,end_index=end_index,shard_id=shard_id,
                                            num_shards=num_shards,episode_order_seed=episode_order_seed))
    selected = [(i,rows[i]) for i in cfg.indices(len(rows))]
    skipped_by_range = 0
    skipped_by_shard = 0
    shard_enabled = cfg.shard_id is not None
    for idx, row in enumerate(rows):
        if idx < cfg.start_index or (cfg.end_index is not None and idx >= cfg.end_index):
            skipped_by_range += 1
            continue
        if shard_enabled and (idx % cfg.num_shards) != cfg.shard_id:
            skipped_by_shard += 1
            continue
    return selected, {
        "rows_skipped_by_range": skipped_by_range,
        "rows_skipped_by_shard": skipped_by_shard,
    }


def select_profile_adaptation_indices(
    indexed_rows: list[tuple[int, object]],
    requested: int,
    *,
    strata_rows: list[dict] | None = None,
) -> set[int]:
    requested = max(0, int(requested or 0))
    if requested == 0:
        return set()

    def stratum_key(row):
        getter = row.get if hasattr(row, "get") else lambda _key, default=None: default
        return (
            str(getter("risk_stratum", "unknown")),
            str(getter("event_type", getter("eventType", "unknown"))),
            str(getter("dataset_risk_label", getter("risk_label", ""))),
            str(getter("vru_present", getter("vrus_present", ""))),
        )

    def row_for_stratum(event_index, row):
        if (
            strata_rows is not None
            and 0 <= event_index < len(strata_rows)
        ):
            return strata_rows[event_index]
        return row

    remaining = Counter(
        stratum_key(row_for_stratum(event_index, row))
        for event_index, row in indexed_rows
    )
    selected = set()
    for event_index, row in indexed_rows:
        if len(selected) >= requested:
            break
        key = stratum_key(row_for_stratum(event_index, row))
        if remaining[key] <= 1:
            continue
        selected.add(event_index)
        remaining[key] -= 1
    return selected


def select_profile_adaptation_pool(
    indexed_rows: list[tuple[int, object]],
    requested: int,
    *,
    strata_rows: list[dict],
    allocation: str = "neyman",
) -> list[int]:
    requested = max(0, int(requested or 0))
    if requested == 0:
        return []

    def stratum_key(row):
        return (
            str(row.get("risk_stratum", "unknown")),
            str(row.get("event_type", "unknown")),
            str(row.get("dataset_risk_label", "")),
            str(row.get("vru_present", "")),
        )

    groups = {}
    event_rows = {}
    for event_index, _ in indexed_rows:
        row = strata_rows[event_index]
        key = stratum_key(row)
        groups.setdefault(key, []).append(row)
        event_rows.setdefault(key, []).append(event_index)

    # Reserve one episode from every observed stratum for evaluation.
    quota_groups = {
        key: rows[:-1]
        for key, rows in groups.items()
        if len(rows) > 1
    }
    capacity = sum(len(rows) for rows in quota_groups.values())
    target = min(requested, capacity)
    quotas = _allocate_quotas(
        quota_groups, target, method=allocation
    )
    chosen = set()
    for key, quota in quotas.items():
        chosen.update(event_rows[key][:int(quota or 0)])
    return [
        event_index
        for event_index, _ in indexed_rows
        if event_index in chosen
    ]


def _canonical_identity(row: dict) -> tuple[str, str, str, str]:
    def first(*keys):
        for key in keys:
            value = row.get(key)
            if value not in (None, ""):
                text = str(value)
                if text.lstrip("-").isdigit():
                    return str(int(text))
                return text
        return ""

    return (
        first("recording_id", "recordingId", "recording_prefix", "prefix"),
        first("event_type", "eventType", "pair_type"),
        first("start_frame", "startFrame"),
        first("end_frame", "endFrame"),
    )


def load_profile_adaptation_strata(
    summary_csv: str,
    dataset: str,
) -> tuple[list[dict] | None, str]:
    summary_path = Path(summary_csv)
    with summary_path.open(
        "r", encoding="utf-8-sig", newline=""
    ) as stream:
        summary_rows = [dict(row) for row in csv.DictReader(stream)]
    expected_rows = len(summary_rows)
    candidates = census_candidates(summary_csv,dataset)
    for path in candidates:
        if not path.exists():
            continue
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            rows = [dict(row) for row in csv.DictReader(stream)]
        if len(rows) != expected_rows:
            continue
        row_indexes = [
            int(row.get("row_index", -1)) for row in rows
        ]
        if (
            any(index < 0 for index in row_indexes)
            or len(set(row_indexes)) != expected_rows
        ):
            raise ValueError(
                f"Adaptation census row_index is missing or duplicated: {path}"
            )
        for index, (summary_row, census_row) in enumerate(
            zip(summary_rows, rows)
        ):
            summary_identity = _canonical_identity(summary_row)
            census_identity = _canonical_identity(census_row)
            comparable = [
                (left, right)
                for left, right in zip(summary_identity, census_identity)
                if left and right
            ]
            if comparable and any(
                left != right for left, right in comparable
            ):
                raise ValueError(
                    "Adaptation census identity mismatch at row "
                    f"{index}: {path}"
                )
        return rows, str(path)
    return None, ""


def run_interaction_experiment(args, ctx):
    from ..application.online_inputs import current_risk_scene, current_input_metadata, replay_input_policy

    input_policy = replay_input_policy(args)
    logger = ctx["logger"]
    cache_budget=ctx.get("cache_budget")
    feedback_schedule=load_feedback_schedule(getattr(args,"feedback_events_jsonl",""))
    namespace=getattr(ctx["service"],"cache_namespace",{})
    temporal_trace_path=os.path.join(logger.run_dir,"temporal_trace.jsonl")
    service = ctx["service"]
    if hasattr(service.llm,'bind_ledger'):service.llm.bind_ledger(logger.ledger)
    service.allow_retrospective_inputs = args.mode == "batch"
    effective_driver_type = ctx["effective_driver_type"]
    baseline_controller = ctx.get("baseline_controller")
    baseline_variant = normalize_baseline_variant(
        ctx.get(
            "baseline_variant",
            getattr(args, "baseline_variant", "responsivegpt_full"),
        )
    )
    dilu_method = is_dilu_method(baseline_variant)
    action_output = bool(getattr(args, "action_output", 0))
    from ..application.action_contract import ACTION_INPUT_PROTOCOL
    action_input_protocol = ACTION_INPUT_PROTOCOL if dilu_method or action_output else None
    action_summary_sha256 = _file_sha256(args.summary_csv) if dilu_method or action_output else None
    action_generation = None
    if dilu_method or action_output:
        from ..application.action_contract import action_generation_settings
        action_generation = action_generation_settings(service.llm, dilu=dilu_method)
        if action_generation["fallback_model"]:
            raise ValueError("Action comparison requires a fixed chat backbone without model fallback")
    action_protocol = {"enabled": action_output,
                       "interval_frames": int(getattr(args, "action_decision_interval_frames", 25))} if action_output else None
    if action_output and (baseline_variant != "responsivegpt_full" or args.mode != "episode"
                          or getattr(args, "frame_selection", "all") != "all"
                          or action_protocol["interval_frames"] <= 0):
        raise ValueError("Invalid controlled full-method action configuration")
    if action_output:
        service.action_output = True
    dilu_protocol = service.protocol_metadata() if dilu_method else None
    if dilu_method and (args.mode != "episode" or getattr(args, "frame_selection", "all") != "all"):
        raise ValueError("DiLu action replay requires episode mode and frame_selection=all")

    planning_interval = getattr(args, "planning_interval", 20)
    planning_risk_threshold = getattr(args, "planning_risk_threshold", 0.45)
    planning_time_horizon_s = getattr(args, "planning_time_horizon_s", 3.0)
    use_planning_thread = bool(getattr(args, "use_planning_thread", 1))

    inspect_only = bool(getattr(args, "inspect_only", False))
    dry_run = bool(getattr(args, "dry_run", False))
    event_adapter = build_event_adapter(args.dataset, args.summary_csv)
    source_rows = list(event_adapter.iter_rows())
    selection_cfg = selection_config(args)
    selection_path = os.path.join(logger.run_dir,"selection_manifest.json")
    selection = build_selection_manifest(len(source_rows),selection_cfg,source_sha256=_file_sha256(args.summary_csv))
    selection["adaptation_context"] = {"enabled":bool(getattr(args,"profile_protocol_enabled",0)),
        "episodes":getattr(args,"profile_adaptation_episodes",0),"pool":getattr(args,"profile_adaptation_pool_episodes",0),
        "allocation":getattr(args,"profile_adaptation_allocation","neyman"),
        "census_hashes":{str(p):_file_sha256(p) for p in census_candidates(args.summary_csv,args.dataset) if p.is_file()}
            if getattr(args,"profile_protocol_enabled",0) else {}}
    selection["sha256"]=manifest_hash(selection)
    if os.path.exists(selection_path):
        with open(selection_path,encoding="utf-8") as stream:
            previous_selection=json.load(stream)
        validate_selection_manifest(previous_selection,source_sha256=selection["source_sha256"])
        if any(previous_selection.get(k)!=selection[k] for k in ("config","source_count","selected_ids","adaptation_context")):
            raise ValueError("Selection changed since checkpoint; original evidence preserved")
    thresholds = thresholds_for_dataset(args.dataset)
    planning_service = PlanningService(
        service.llm,
        cache_dir=str(cache_budget.root/"planning") if cache_budget else str(getattr(args, "planning_cache_dir", "") or ""),
        cache_enabled=not bool(getattr(args, "disable_planning_cache", False)),
    )

    planning_service.cache.budget=cache_budget
    frame_metrics_path = os.path.join(logger.run_dir, "frame_metrics.csv")
    episode_summary_path = os.path.join(logger.run_dir, "episode_summary.jsonl")
    if not os.path.exists(episode_summary_path):
        with open(episode_summary_path,'x',encoding='utf-8') as stream:
            stream.flush();os.fsync(stream.fileno())
    profile_trace_path = os.path.join(logger.run_dir, "profile_trace.jsonl")
    trigger_trace_path = os.path.join(logger.run_dir, "trigger_trace.jsonl")
    profile_delta_path = os.path.join(logger.run_dir, "profile_delta.jsonl")
    guardrail_trace_path = os.path.join(logger.run_dir, "guardrail_trace.jsonl")
    planning_trace_path = os.path.join(logger.run_dir, "planning_trace.jsonl")
    rag_trace_path = os.path.join(logger.run_dir, "rag_trace.jsonl")
    checkpoint_path = os.path.join(
        logger.run_dir, "episode_checkpoint.json"
    )
    checkpoint = {}
    baseline_model_hash = getattr(getattr(baseline_controller, "model", None), "artifact_sha256", "")
    completed_event_indices = set()
    if os.path.exists(checkpoint_path):
        with open(checkpoint_path, "r", encoding="utf-8") as stream:
            checkpoint = json.load(stream)
        if checkpoint.get("baseline_protocol_version") != BASELINE_PROTOCOL_VERSION:
            raise ValueError("Checkpoint uses an older baseline protocol; start a new run")
        if dilu_method and checkpoint.get("dilu_protocol") != dilu_protocol:
            raise ValueError("DiLu memory/cadence/protocol changed since checkpoint; start a new run")
        if checkpoint.get("action_protocol") != action_protocol:
            raise ValueError("Action output/cadence changed since checkpoint; start a new run")
        if checkpoint.get("action_input_protocol") != action_input_protocol:
            raise ValueError("Action input protocol changed since checkpoint; start a new run")
        if checkpoint.get("input_policy") != input_policy:
            raise ValueError("Replay input policy changed since checkpoint; start a new run")
        if checkpoint.get("planning_policy") != planning_policy(args):
            raise ValueError("Planning freshness policy changed since checkpoint; start a new run")
        if checkpoint.get("action_summary_sha256") != action_summary_sha256:
            raise ValueError("Action summary identity changed since checkpoint; start a new run")
        if checkpoint.get("action_generation") != action_generation:
            raise ValueError("Action generation settings changed since checkpoint; start a new run")
        if dilu_method:
            service.restore_embedding_usage(checkpoint.get("dilu_embedding_usage", {}))
        if baseline_model_hash and checkpoint.get("baseline_model_sha256") != baseline_model_hash:
            raise ValueError("Baseline model artifact changed since checkpoint; start a new run")
        expected_fingerprint = str(
            getattr(args, "experiment_fingerprint", "") or ""
        )
        if (
            expected_fingerprint
            and checkpoint.get("experiment_fingerprint")
            != expected_fingerprint
        ):
            raise ValueError(
                "Episode checkpoint fingerprint does not match this job"
            )
        completed_event_indices = {
            int(value)
            for value in checkpoint.get(
                "completed_event_indices", []
            )
        }
        for path in (
            logger.decisions_path,
            episode_summary_path,
            profile_trace_path,
            trigger_trace_path,
            profile_delta_path,
            guardrail_trace_path,
            planning_trace_path,
            rag_trace_path,
            temporal_trace_path,
        ):
            _prune_jsonl_to_events(path, completed_event_indices)
        _prune_frame_csv_to_events(
            frame_metrics_path, completed_event_indices
        )
        if isinstance(checkpoint.get("profile"), dict):
            service.repo.save(checkpoint["profile"])
        service.llm.import_usage_state(
            checkpoint.get("llm_usage_state", {})
        )

    rag = RAGOrchestrator(
        retriever=getattr(service, "retriever", None),
        rag_mode=getattr(args, "rag_mode", "full"),
        budget=getattr(args, "rag_budget", "reactive"),
        top_k=getattr(args, "rag_top_k", 12),
        cache_dir=str(cache_budget.root/"rag") if cache_budget else str(getattr(args, "rag_cache_dir", "") or ""),
        cache_enabled=not bool(getattr(args, "disable_rag_cache", False)),
    )

    rag.cache.budget=cache_budget
    global_frame_records_for_rag = []

    ensure_frame_file(frame_metrics_path)

    summary = checkpoint.get("summary") or init_summary(
        args, template_profile_path=ctx.get("template_profile_path", "")
    )
    summary["input_policy"] = input_policy
    summary["planning_policy"] = planning_policy(args)
    if not input_policy["current_frame_input_eligible"]:
        print("[WARN] Retrospective diagnostic mode; not eligible for current-frame online input claims")
    summary.setdefault("planning_calls", 0)
    summary.setdefault("planning_enabled", bool(getattr(args, "use_planning_thread", 0)))
    for field in (
        "llm_cache_hits",
        "llm_cache_misses",
        "planning_cache_hits",
        "planning_cache_misses",
        "rag_cache_hits",
        "rag_cache_misses",
    ):
        summary.setdefault(field, 0)
    for field in (
        "risk_phase_distribution",
        "planning_refresh_reason_distribution",
        "planning_reuse_reason_distribution",
        "llm_call_reason_distribution",
        "llm_skip_reason_distribution",
        "budget_governor_mode_distribution",
    ):
        summary.setdefault(field, {})
    summary.setdefault("planning_reuse_frames", 0)
    summary.setdefault("planning_reactive_conflict_frames", 0)
    summary.setdefault("phase_transition_count", 0)
    summary.setdefault("case_memory", {})
    summary.setdefault("budget_governor", {})
    for field in (
        "llm_error_cooldown_frames",
        "llm_error_cooldown_activations",
        "llm_error_cooldown_skipped_frames",
        "rag_evidence_debounce_frames",
        "rag_evidence_change_raw_count",
        "rag_evidence_change_confirmed_count",
        "rag_evidence_change_debounced_frames",
        "grounding_refresh_debounce_frames",
        "grounding_refresh_raw_count",
        "grounding_refresh_confirmed_count",
        "grounding_refresh_debounced_frames",
    ):
        summary.setdefault(field, 0)

    case_memory = CausalCaseMemory(
        enabled=bool(getattr(args, "use_case_memory", 0)) and not dilu_method,
        exclude_same_recording=True,
        top_k=int(getattr(args, "case_memory_top_k", 3) or 3),
        min_similarity=float(
            getattr(args, "case_memory_min_similarity", 0.72) or 0.72
        ),
        novelty_threshold=float(
            getattr(args, "case_memory_novelty_threshold", 0.45) or 0.45
        ),
    )
    case_memory.import_counters(checkpoint.get("case_memory_counters", {}))
    for episode in _read_jsonl(episode_summary_path):
        record = episode.get("case_memory_record")
        if isinstance(record, dict):
            case_memory.records.append(record)
    budget_governor = BudgetGovernor(
        enabled=bool(getattr(args, "use_budget_governor", 0)),
        warn_ratio=float(
            getattr(args, "budget_governor_warn_ratio", 0.80) or 0.80
        ),
        critical_ratio=float(
            getattr(args, "budget_governor_critical_ratio", 0.95) or 0.95
        ),
        max_wall_time_s=float(getattr(args, "max_wall_time_s", 0.0) or 0.0),
    )
    run_started_at = time.perf_counter()

    all_y_true = []
    all_y_pred = []
    global_trigger_stats = Counter()
    global_episode_safety_records = []
    global_alignment_records = []
    global_behavior_records = []
    global_planning_records = []
    global_planning_quality_records = []
    active_profile_snapshot = safe_dict(service.repo.load())

    processed_events = len(completed_event_indices)
    start_index = int(getattr(args, "start_index", 0) or 0)
    end_index = selection_cfg.end_index
    shard_id = selection_cfg.shard_id
    num_shards = selection_cfg.num_shards

    episode_order_seed = int(getattr(args, "episode_order_seed", 0) or 0)
    indexed_rows, selection_stats = select_experiment_rows(
        source_rows,
        start_index=start_index,
        end_index=end_index,
        shard_id=shard_id,
        num_shards=num_shards,
        episode_order_seed=episode_order_seed,
    )
    summary.update(selection_stats)
    summary["metric_version"]=METRIC_VERSION
    summary["aggregation_identity"]=ctx.get("aggregation_identity")
    summary["empty_selection"]=not bool(selection_cfg.indices(len(source_rows),apply_limit=False))
    if dilu_method and service.memory is not None:
        service.memory.validate_evaluation_recordings(
            [recording_id_from_metadata(event_adapter.row_metadata(row)) for _, row in indexed_rows],
            dataset=args.dataset,
        )
    profile_adaptation_episodes = max(
        0, int(getattr(args, "profile_adaptation_episodes", 0) or 0)
    )
    profile_adaptation_pool_episodes = max(
        profile_adaptation_episodes,
        int(
            getattr(args, "profile_adaptation_pool_episodes", 0)
            or profile_adaptation_episodes
        ),
    )
    profile_protocol_enabled = bool(
        getattr(args, "profile_protocol_enabled", 0)
    )
    previous_protocol = summary.get("profile_protocol") or {}
    summary["profile_protocol"] = {
        "adaptation_episodes_requested": profile_adaptation_episodes,
        "adaptation_pool_episodes_requested": (
            profile_adaptation_pool_episodes
        ),
        "adaptation_events": int(
            previous_protocol.get("adaptation_events", 0) or 0
        ),
        "evaluation_events": int(
            previous_protocol.get("evaluation_events", 0) or 0
        ),
        "adaptation_frames": int(
            previous_protocol.get("adaptation_frames", 0) or 0
        ),
        "evaluation_frames": int(
            previous_protocol.get("evaluation_frames", 0) or 0
        ),
        "profile_frozen_during_evaluation": bool(
            profile_protocol_enabled
        ),
        "enabled": profile_protocol_enabled,
    }
    adaptation_strata_rows, adaptation_census_path = (None, "")
    if profile_protocol_enabled:
        adaptation_strata_rows, adaptation_census_path = (
            load_profile_adaptation_strata(
                args.summary_csv,
                args.dataset,
            )
        )
        if adaptation_strata_rows is None:
            raise FileNotFoundError(
                "Profile protocol requires an identity-aligned sample census "
                f"for {args.summary_csv}"
            )
    summary["profile_protocol"]["adaptation_census_path"] = (
        adaptation_census_path
    )
    summary["profile_protocol"]["adaptation_strata_available"] = bool(
        adaptation_strata_rows
    )
    adaptation_pool_order = (
        select_profile_adaptation_pool(
            indexed_rows,
            profile_adaptation_pool_episodes,
            strata_rows=adaptation_strata_rows,
            allocation=str(
                getattr(args, "profile_adaptation_allocation", "neyman")
            ),
        )
        if profile_protocol_enabled
        else []
    )
    adaptation_pool_indices = set(adaptation_pool_order)
    adaptation_indices = set(
        adaptation_pool_order[:profile_adaptation_episodes]
    )
    summary["profile_protocol"]["adaptation_allocation"] = str(
        getattr(args, "profile_adaptation_allocation", "neyman")
    )
    summary["profile_protocol"]["adaptation_pool_episodes_actual"] = len(
        adaptation_pool_indices
    )
    summary["profile_protocol"]["adaptation_episodes_actual"] = len(
        adaptation_indices
    )
    evaluation_indices = [
        event_index
        for event_index, _ in indexed_rows
        if event_index not in adaptation_pool_indices
    ]
    eligible_indices = sorted(
        set(adaptation_indices) | set(evaluation_indices)
    )
    split_manifest = {
        "dataset": args.dataset,
        "episode_order_seed": episode_order_seed,
        "experiment_fingerprint": str(
            getattr(args, "experiment_fingerprint", "") or ""
        ),
        "method_version": str(
            getattr(args, "method_version", "") or ""
        ),
        "summary_csv": str(args.summary_csv),
        "summary_csv_sha256": _file_sha256(args.summary_csv),
        "adaptation_census_path": adaptation_census_path,
        "adaptation_census_sha256": _file_sha256(
            adaptation_census_path
        ),
        "allocation": summary["profile_protocol"][
            "adaptation_allocation"
        ],
        "adaptation_pool_episodes_requested": (
            profile_adaptation_pool_episodes
        ),
        "adaptation_pool_episodes_actual": len(
            adaptation_pool_indices
        ),
        "adaptation_episodes_requested": (
            profile_adaptation_episodes
        ),
        "adaptation_episodes_actual": len(adaptation_indices),
        "evaluation_episodes_selected": len(evaluation_indices),
        "adaptation_pool_indices": adaptation_pool_order,
        "adaptation_indices": sorted(adaptation_indices),
        "evaluation_indices": evaluation_indices,
        "eligible_indices": eligible_indices,
        "adaptation_pool_stratum_counts": (
            _serialized_stratum_counts(
                adaptation_pool_indices, adaptation_strata_rows
            )
        ),
        "adaptation_stratum_counts": _serialized_stratum_counts(
            adaptation_indices, adaptation_strata_rows
        ),
        "evaluation_stratum_counts": _serialized_stratum_counts(
            evaluation_indices, adaptation_strata_rows
        ),
    }
    split_payload = json.dumps(
        split_manifest,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    split_manifest["sha256"] = hashlib.sha256(
        split_payload.encode("utf-8")
    ).hexdigest()
    split_manifest_path = os.path.join(
        logger.run_dir, "profile_split_manifest.json"
    )
    with open(split_manifest_path, "w", encoding="utf-8") as stream:
        json.dump(split_manifest, stream, ensure_ascii=False, indent=2)
    summary["profile_protocol"]["split_manifest_path"] = (
        split_manifest_path
    )
    summary["profile_protocol"]["split_manifest_sha256"] = (
        split_manifest["sha256"]
    )
    indexed_rows = [
        item for item in indexed_rows if item[0] in adaptation_indices
    ] + [
        item
        for item in indexed_rows
        if item[0] not in adaptation_pool_indices
    ]
    selection["adaptation_pool_ids"] = adaptation_pool_order
    selection["adaptation_ids"] = adaptation_pool_order[:profile_adaptation_episodes]
    selection["planned_execution_ids"] = [i for i,_ in (indexed_rows[:selection_cfg.limit] if selection_cfg.limit else indexed_rows)]
    selection["executed_ids"] = sorted(completed_event_indices)
    selection["sha256"] = manifest_hash(selection)
    validate_selection_manifest(selection,source_sha256=_file_sha256(args.summary_csv))
    _atomic_write_json(selection_path,selection)
    summary["selection_version"] = SELECTION_VERSION
    if baseline_variant == "simple_risk_model" and baseline_controller is not None:
        evaluated_rows = indexed_rows[:args.limit] if args.limit > 0 else indexed_rows
        summary["baseline_model_validation"] = baseline_controller.validate_evaluation_recordings(
            [recording_id_from_metadata(event_adapter.row_metadata(row)) for _, row in evaluated_rows],
            dataset=args.dataset,
        )
    profile_pilot_limited = bool(
        profile_protocol_enabled
        and int(getattr(args, "limit", 0) or 0) > 0
        and int(getattr(args, "limit", 0) or 0) < len(indexed_rows)
    )
    summary["profile_protocol"]["pilot_limited"] = (
        profile_pilot_limited
    )
    summary["profile_protocol"]["formal_inference_eligible"] = not (
        profile_pilot_limited
    )
    summary["profile_protocol"]["execution_limit"] = int(
        getattr(args, "limit", 0) or 0
    )
    adapted_profile_saved = False
    rag_phase_stats = {
        "adaptation": {"calls": 0, "latencies_ms": []},
        "evaluation": {"calls": 0, "latencies_ms": []},
    }
    if checkpoint.get("rag_phase_stats"):
        rag_phase_stats = checkpoint["rag_phase_stats"]
    failed_events = dict(checkpoint.get("failed_events") or {})

    def commit_episode_checkpoint(
        event_index: int | None = None,
        *,
        completed: bool = False,
    ) -> None:
        if event_index is not None:
            completed_event_indices.add(event_index)
        selection["executed_ids"]=sorted(completed_event_indices)
        selection["sha256"]=manifest_hash(selection)
        _atomic_write_json(selection_path,selection)
        checkpoint_commit(checkpoint_path, {
            "experiment_fingerprint": str(
                getattr(args, "experiment_fingerprint", "") or ""
            ),
            "method_version": str(
                getattr(args, "method_version", "") or ""
            ),
            "completed_event_indices": sorted(
                completed_event_indices
            ),
            "summary": summary,
            "baseline_model_sha256": baseline_model_hash,
            "baseline_protocol_version": BASELINE_PROTOCOL_VERSION,
            "dilu_protocol": dilu_protocol,
            "action_protocol": action_protocol,
            "action_input_protocol": action_input_protocol,
            "input_policy": input_policy,
            "planning_policy": planning_policy(args),
            "action_summary_sha256": action_summary_sha256,
            "action_generation": action_generation,
            "dilu_embedding_usage": service.embedding_usage() if dilu_method else None,
            "case_memory_counters": case_memory.export_counters(),
            "profile": service.repo.load(),
            "llm_usage_state": service.llm.export_usage_state(),
            "rag_phase_stats": rag_phase_stats,
            "failed_events": failed_events,
            "split_manifest_sha256": split_manifest["sha256"],
            "completed": completed,
        })

    def fail_episode(event_index: int, reason: str) -> None:
        nonlocal processed_events, adapted_profile_saved
        spent_usage = service.llm.export_usage_state() if dilu_method or action_output else None
        processed_events, adapted_profile_saved = (
            _restore_episode_state(
                episode_snapshot,
                summary,
                service,
                rag_phase_stats,
            )
        )
        if spent_usage is not None:
            # Roll back incomplete predictions, never refund already spent API budget.
            service.llm.import_usage_state(spent_usage)
            counter = "dilu_aborted_episode_count" if dilu_method else "action_aborted_episode_count"
            summary[counter] = summary.get(counter, 0) + 1
        failed_events[str(event_index)] = reason
        commit_episode_checkpoint()
        raise RuntimeError(
            f"Episode {event_index} cannot be evaluated: {reason}"
        )

    # Baseline commit precedes every possible network request, including the
    # first episode. It makes pre-episode rollback reconstructable.
    if not os.path.exists(checkpoint_path):commit_episode_checkpoint()
    evaluation_index_set = set(evaluation_indices)
    for episode in _read_jsonl(episode_summary_path):
        if int(episode.get("event_index", -1)) not in evaluation_index_set:
            continue
        global_episode_safety_records.append(
            episode.get("episode_safety") or {}
        )
        global_alignment_records.append(
            episode.get("llm_physics_alignment") or {}
        )
        global_behavior_records.append(
            episode.get("behavior_safety") or {}
        )
        planning_quality = episode.get("planning_quality") or {}
        if planning_quality.get("planning_enabled"):
            global_planning_quality_records.append(planning_quality)
        dataset_risk = bool(episode.get("dataset_risk_label"))
        prediction = bool(episode.get("episode_llm_violation"))
        all_y_true.append(dataset_risk)
        all_y_pred.append(prediction)
        global_trigger_stats.update(
            episode.get("trigger_distribution") or {}
        )
    global_frame_records_for_rag.extend([
        row
        for row in _read_jsonl(logger.decisions_path)
        if int(row.get("event_index", -1)) in evaluation_index_set
    ])

    for idx, row in indexed_rows:
        if idx in completed_event_indices:
            continue
        if args.limit > 0 and processed_events >= args.limit:
            break
        failed_events.pop(str(idx), None)
        episode_snapshot = _capture_episode_state(
            summary,
            service,
            rag_phase_stats,
            processed_events=processed_events,
            adapted_profile_saved=adapted_profile_saved,
        )

        experiment_phase = (
            "adaptation"
            if idx in adaptation_indices
            else "evaluation"
        )
        is_evaluation_phase = experiment_phase == "evaluation"
        frozen_profile_phase = profile_protocol_enabled and is_evaluation_phase
        if hasattr(service.repo, 'read_only'):
            service.repo.read_only = frozen_profile_phase
        case_memory.read_only = frozen_profile_phase
        episode_feedback = (
            args.feedback
            if not profile_protocol_enabled
            or experiment_phase == "adaptation"
            else ""
        )
        if (
            profile_protocol_enabled
            and is_evaluation_phase
            and not adapted_profile_saved
        ):
            adapted_profile_path = os.path.join(
                logger.run_dir, "adapted_profile.json"
            )
            with open(adapted_profile_path, "w", encoding="utf-8") as stream:
                json.dump(
                    service.repo.load(),
                    stream,
                    ensure_ascii=False,
                    indent=2,
                )
            summary["profile_protocol"][
                "adapted_profile_path"
            ] = adapted_profile_path
            adapted_profile_saved = True
        summary["rows_seen"] += 1
        processed_events += 1
        episode_sequence_order = processed_events
        metadata = event_adapter.row_metadata(row)
        if baseline_controller is not None:
            baseline_controller.select_recording(recording_id_from_metadata(metadata))

        if args.mode == "batch":
            scenes = [event_adapter.row_to_scene(row)]
            sequence_path = None
        else:
            seq_adapter, sequence_path, missing_key = build_sequence_adapter(
                dataset=args.dataset,
                metadata=metadata,
                args=args,
            )

            if hasattr(seq_adapter, "validate_schema"):
                try:
                    seq_adapter.validate_schema()
                except Exception as e:
                    summary["missing_files"] += 1
                    print("[SCHEMA ERROR]", e)
                    fail_episode(idx, f"sequence schema error: {e}")

            if seq_adapter is None:
                summary["missing_files"] += 1
                if missing_key:
                    summary[missing_key] += 1
                if summary["missing_files"] <= 5:
                    print(f"[WARN] sequence file missing: {sequence_path}")
                fail_episode(
                    idx,
                    f"sequence file missing: {sequence_path}",
                )

            scenes = list(seq_adapter.iter_scenes())

        summary['runtime_source_frames']=summary.get('runtime_source_frames',0)+len(scenes)
        if summary['runtime_source_frames']>MAX_RUN_FRAMES:fail_episode(idx,'Frozen maximum run source frames exceeded')
        sequence_sha256 = None
        explicit_fps=getattr(args,'source_frame_rate_hz',None)
        if explicit_fps is not None:scenes=[replace(scene,frame_rate_hz=explicit_fps) for scene in scenes]
        inference_metadata = current_input_metadata(metadata) if args.mode == "episode" else metadata
        if dilu_method or action_output:
            from ..application.action_contract import current_action_scene
            sequence_sha256 = _file_sha256(sequence_path)
            scenes = [current_action_scene(scene) for scene in scenes]
        elif args.mode == "episode":
            scenes = [current_risk_scene(scene) for scene in scenes]

        if not scenes:
            summary["empty_sequences"] += 1
            if summary["empty_sequences"] <= 5:
                print("[WARN] empty sequence:", {
                    "event_index": idx,
                    "dataset": args.dataset,
                    "metadata": metadata,
                    "sequence_path": sequence_path,
                })
            fail_episode(
                idx,
                f"empty sequence: {sequence_path}",
            )
        summary["profile_protocol"][
            f"{experiment_phase}_events"
        ] += 1

        dataset_risk = derive_dataset_risk_label(args.dataset, row, args)

        ttc_values = []
        violation_flags = []
        recent_decisions = []
        task_clock=TaskClock()
        temporal_gate=TemporalInputGate(feedback_schedule.get(idx,[]),user_id=namespace.get("user_id",logger.run_id),run_id=logger.run_id)
        untimed_episode_feedback=episode_feedback
        feedback_consumed = False

        episode_trigger_stats = Counter()
        episode_trigger_count = 0

        frame_safety_metrics_list = []
        decision_list = []
        trigger_list_by_frame = {}
        
        planning_memory = PlanningMemory()
        planning_records = []
        episode_risk_phase_counts = Counter()

        scene_history_for_planning = []
        safety_history_for_planning = []

        last_planning_attempt_frame = None
        last_llm_frame_pos = None
        last_llm_risk_level = None
        last_llm_risk_index = None
        last_llm_evidence_ids = ()
        last_llm_evidence_signature = ()
        last_llm_planning_update_frame = None
        pending_evidence_signature = None
        pending_evidence_change_start_frame_pos = None
        pending_grounding_missing_ids = None
        pending_grounding_missing_start_frame_pos = None
        llm_cooldown_until_frame_pos = -1
        previous_risk_phase = None
        episode_phase_transition_count = 0

        # ============================================================
        # inspect_only:
        # 只检查 summary → sequence path → scenes 是否能打通
        # 不计算完整 safety metrics
        # 不调用 LLM
        # ============================================================
        if inspect_only:
            for frame_pos,scene in enumerate(scenes):
                write_frame_record(frame_metrics_path,FrameRecord.from_values(event_index=idx,
                    frame_index=scene.frame_index,recordingId=metadata.get('recordingId'),
                    vrus_present=scene.vrus_present,decision_source='inspect_only',execution_mode='inspect_only',
                    **metric_frame_values(scene,decision_step=frame_pos)))
            append_jsonl(episode_summary_path, {
                "metric_version":METRIC_VERSION,
                "event_index": idx,
                "experiment_phase": experiment_phase,
                "dataset": args.dataset,
                "mode": args.mode,
                "metadata": metadata,
                "sequence_path": sequence_path,
                "dataset_risk_label": dataset_risk,
                "episode_num_frames": len(scenes),
                "inspect_only": True,
                "dry_run": False,
            })

            summary["total_events"] += 1
            summary["total_frames"] += len(scenes)
            summary["candidate_frames"] += len(scenes)
            summary["selected_frames"] += len(scenes)
            summary["inspect_frames"] += len(scenes)
            summary["profile_protocol"][
                f"{experiment_phase}_frames"
            ] += len(scenes)
            if is_evaluation_phase:
                summary["dataset_risk_true"] += int(dataset_risk)
            summary["precision"] = None
            summary["recall"] = None
            summary["f1"] = None
            summary["accuracy"] = None

            print(
                f"[INSPECT] event={idx} "
                f"dataset={args.dataset} "
                f"mode={args.mode} "
                f"frames={len(scenes)} "
                f"risk={dataset_risk} "
                f"sequence_path={sequence_path}"
            )

            commit_episode_checkpoint(idx)
            continue


        # ============================================================
        # dry_run:
        # 计算完整 safety metrics
        # 不调用 LLM
        # ============================================================
        if dry_run:
            frame_safety_metrics_list = []

            for frame_pos,scene in enumerate(scenes):
                frame_safety = compute_frame_safety_metrics(scene, thresholds)
                frame_safety_metrics_list.append(frame_safety)

                write_frame_record(frame_metrics_path, FrameRecord.from_values(
                    event_index=idx,
                    recordingId=metadata.get('recordingId'),
                    event_id=metadata.get('event_id'),
                    eventType=metadata.get('eventType'),
                    pair_type=metadata.get('pair_type'),
                    location_id=metadata.get('location_id'),
                    ego_id=metadata.get('egoId') or metadata.get('egoTrackId') or metadata.get('ego_track_id'),
                    other_id=metadata.get('otherId') or metadata.get('otherTrackId') or metadata.get('trackId_2'),
                    frame_index=scene.frame_index,
                    ttc_s='' if frame_safety.ttc_s is None else round(frame_safety.ttc_s, 4),
                    thw_s='' if frame_safety.thw_s is None else round(frame_safety.thw_s, 4),
                    drac_mps2='' if frame_safety.drac_mps2 is None else round(frame_safety.drac_mps2, 4),
                    dcpa_m='' if frame_safety.dcpa_m is None else round(frame_safety.dcpa_m, 4),
                    ttca_s='' if frame_safety.ttca_s is None else round(frame_safety.ttca_s, 4),
                    predicted_ttc_s='' if frame_safety.predicted_ttc_s is None else round(frame_safety.predicted_ttc_s, 4),
                    min_future_distance_m='' if frame_safety.min_future_distance_m is None else round(frame_safety.min_future_distance_m, 4),
                    physical_risk_index='' if frame_safety.physical_risk_index is None else round(frame_safety.physical_risk_index, 4),
                    physical_risk_level=frame_safety.physical_risk_level,
                    is_violation='',
                    ego_speed_mps=scene.ego_speed_mps,
                    rel_speed_mps=scene.rel_speed_mps,
                    headway_m=scene.headway_m,
                    vrus_present=scene.vrus_present,
                    num_triggers=0,
                    num_rules=0,
                    num_law_evidence=0,
                    num_case_evidence=0,
                    num_scenario_evidence=0,
                    llm_called=0,
                    decision_source='dry_run',
                    planning_active=0,
                    planning_age_frames='',
                    planning_risk_level='',
                    planning_strategy='',
                    rag_mode='none',
                    num_rag_evidence=0,
                    used_evidence_count=0,
                    is_grounded=0,
                    evidence_support_level='none',
                    hallucinated_evidence_count=0,
                    execution_mode='dry_run',
                **metric_frame_values(scene,frame_safety,decision_step=frame_pos),
                ))

            episode_safety = aggregate_episode_safety_metrics(frame_safety_metrics_list)

            # dry-run 下也进入 global safety 汇总
            if is_evaluation_phase:
                global_episode_safety_records.append(asdict(episode_safety))

            append_jsonl(episode_summary_path, {
                "metric_version":METRIC_VERSION,
                "event_index": idx,
                "experiment_phase": experiment_phase,
                "dataset": args.dataset,
                "mode": args.mode,
                "metadata": metadata,
                "sequence_path": sequence_path,
                "dataset_risk_label": dataset_risk,
                "episode_num_frames": len(scenes),
                "inspect_only": False,
                "dry_run": True,
                "episode_safety": asdict(episode_safety),
            })

            summary["total_events"] += 1
            summary["total_frames"] += len(scenes)
            summary["candidate_frames"] += len(scenes)
            summary["selected_frames"] += len(scenes)
            summary["dry_run_frames"] += len(scenes)
            summary["profile_protocol"][
                f"{experiment_phase}_frames"
            ] += len(scenes)
            if is_evaluation_phase:
                summary["dataset_risk_true"] += int(dataset_risk)

            print(
                f"[DRY-RUN] event={idx} "
                f"dataset={args.dataset} "
                f"frames={len(scenes)} "
                f"risk={dataset_risk} "
                f"min_ttc={episode_safety.min_ttc_s} "
                f"max_drac={episode_safety.max_drac_mps2} "
                f"min_dcpa={episode_safety.min_dcpa_m} "
                f"risk_exposure={episode_safety.physical_risk_exposure}"
            )

            commit_episode_checkpoint(idx)
            continue

        frame_selection = str(getattr(args, "frame_selection", "all") or "all")
        if frame_selection == "critical":
            all_frame_safety = [compute_frame_safety_metrics(scene, thresholds) for scene in scenes]
            selected_positions = select_critical_frame_positions(
                scenes,
                all_frame_safety,
                top_k=int(getattr(args, "critical_top_k", 5) or 5),
            )
            frame_iter = [
                (frame_pos, scenes[frame_pos], all_frame_safety[frame_pos])
                for frame_pos in selected_positions
            ]
        else:
            frame_iter = [(frame_pos, scene, None) for frame_pos, scene in enumerate(scenes)]

        evaluated_frame_count = len(frame_iter)
        summary["candidate_frames"] += len(scenes)
        summary["selected_frames"] += evaluated_frame_count

        last_dilu_frame = None
        for frame_pos, scene, precomputed_frame_safety in frame_iter:
            scope={'event_index':idx,'frame_index':scene.frame_index,'experiment_phase':experiment_phase}
            if hasattr(service.llm,'set_request_scope'):service.llm.set_request_scope(**scope)
            embedder=getattr(getattr(service,'retriever',None),'embedder',None)
            if hasattr(embedder,'set_request_scope'):embedder.set_request_scope(**scope)
            summary["reactive_frames"] += 1

            # ==================================================
            # 0. 每帧默认值，保证后面任何地方都能安全访问
            # ==================================================
            rag_result = make_empty_rag_result(
                dataset=args.dataset,
                scene=scene,
                metadata=inference_metadata,
                budget=getattr(args, "rag_budget", "reactive"),
            )

            evidence_pack = rag_result["evidence_pack"]
            grounding = make_empty_grounding()
            output_grounding = make_empty_grounding()

            result = None
            decision = None
            llm_called = False
            # ============================================================
            # 1. 先计算当前帧物理安全指标
            # ============================================================
            frame_safety = (
                precomputed_frame_safety
                if precomputed_frame_safety is not None
                else compute_frame_safety_metrics(scene, thresholds)
            )
            frame_safety_metrics_list.append(frame_safety)
            risk_phase = risk_phase_from_safety(
                frame_safety,
                previous_phase=previous_risk_phase,
            )
            risk_phase_changed = (
                previous_risk_phase is not None
                and risk_phase != previous_risk_phase
            )
            if risk_phase_changed:
                episode_phase_transition_count += 1
                summary["phase_transition_count"] = (
                    summary.get("phase_transition_count", 0) + 1
                )
            previous_risk_phase = risk_phase
            _increment_distribution(
                summary,
                "risk_phase_distribution",
                risk_phase,
            )
            episode_risk_phase_counts[risk_phase] += 1

            append_history(scene_history_for_planning,summarize_scene(scene))
            append_history(safety_history_for_planning,summarize_safety(frame_safety))
            summary['runtime_history_peak']=max(summary.get('runtime_history_peak',0),len(scene_history_for_planning),len(safety_history_for_planning),len(recent_decisions))
            if type(scene.frame_index) is int:
                clock=task_clock.observe(scene)
            else:
                clock={'source_frame':None,'source_time_s':None,'frame_rate_hz':None,'status':'unknown'}
            temporal=temporal_gate.advance(clock)
            if feedback_schedule:episode_feedback=temporal['feedback_text']
            else:episode_feedback=untimed_episode_feedback
            current_scope=private_cache_scope(user_id=namespace.get('user_id',logger.run_id),protocol=namespace.get('protocol',input_policy),
                profile=safe_dict(service.repo.load()),knowledge_hash=getattr(getattr(service,'retriever',None),'retrieval_fingerprint',''),
                temporal={'arrived_feedback':temporal['arrived_feedback'],'active_intents':temporal['active_intents']})
            planning_identity_changed=planning_memory.bind_identity(current_scope)
            if planning_identity_changed:summary['planning_context_invalidations']=summary.get('planning_context_invalidations',0)+1

            base_planning_interval = int(getattr(args, "planning_interval", 20))
            base_planning_min_gap = int(getattr(args, "planning_min_gap", 10))
            base_llm_max_stale_frames = int(
                getattr(args, "llm_max_stale_frames", 30)
            )
            base_llm_risk_threshold = float(
                getattr(args, "llm_risk_threshold", 0.35)
            )
            base_llm_risk_delta_threshold = float(
                getattr(args, "llm_risk_delta_threshold", 0.15)
            )
            budget_decision = budget_governor.govern(
                frame_pos=frame_pos,
                elapsed_s=time.perf_counter() - run_started_at,
                reactive_budget=service.llm.budget_status("reactive"),
                planning_budget=service.llm.budget_status("planning"),
                rag_top_k=int(getattr(args, "rag_top_k", 12) or 12),
                llm_max_stale_frames=base_llm_max_stale_frames,
                llm_risk_threshold=base_llm_risk_threshold,
                llm_risk_delta_threshold=base_llm_risk_delta_threshold,
                planning_interval=base_planning_interval,
                planning_min_gap=base_planning_min_gap,
            )
            if budget_decision.get("enabled"):
                _increment_distribution(
                    summary,
                    "budget_governor_mode_distribution",
                    budget_decision.get("mode", "unknown"),
                )
            effective_planning_interval = int(
                budget_decision.get("planning_interval", base_planning_interval)
            )
            effective_planning_min_gap = int(
                budget_decision.get("planning_min_gap", base_planning_min_gap)
            )
            effective_llm_max_stale_frames = int(
                budget_decision.get(
                    "llm_max_stale_frames", base_llm_max_stale_frames
                )
            )
            effective_llm_risk_threshold = float(
                budget_decision.get(
                    "llm_risk_threshold", base_llm_risk_threshold
                )
            )
            effective_llm_risk_delta_threshold = float(
                budget_decision.get(
                    "llm_risk_delta_threshold",
                    base_llm_risk_delta_threshold,
                )
            )
            rag.top_k = min(RAG_TOP_K,int(budget_decision.get("rag_top_k", rag.top_k)))

            # ============================================================
            # 3. Planning Thread 调度
            # ============================================================
            planning_enabled = bool(getattr(args, "use_planning_thread", 0))
            planning_mode = str(getattr(args, "planning_mode", "interval_risk") or "interval_risk")
            planning_interval = effective_planning_interval
            planning_min_gap = effective_planning_min_gap
            planning_risk_threshold = float(getattr(args, "planning_risk_threshold", 0.45))
            planning_time_horizon_s = float(getattr(args, "planning_time_horizon_s", 3.0))
            planning_max_history = int(getattr(args, "planning_max_history", 12))

            current_frame_id = scene.frame_index
            max_planning_calls = int(getattr(args, "max_planning_calls", 0) or 0)
            planning_refresh = planning_refresh_decision(
                enabled=planning_enabled, runnable=not dry_run and not inspect_only,
                mode=planning_mode, current_frame=current_frame_id,
                last_attempt_frame=last_planning_attempt_frame,
                interval=planning_interval, min_gap=planning_min_gap,
                risk_due=(frame_safety.physical_risk_index is not None
                          and frame_safety.physical_risk_index >= planning_risk_threshold),
                stale_due=planning_memory.is_stale(current_frame_id),
                phase_changed=risk_phase_changed, risk_phase=risk_phase,
                call_budget_exhausted=(max_planning_calls > 0
                                      and summary.get("planning_calls", 0) >= max_planning_calls),
                api_budget_exhausted=service.llm.budget_exhausted("planning"),
            )
            planning_refresh_reasons = planning_refresh["refresh_reasons"]
            planning_reuse_reason = planning_refresh["blocked_reason"]
            if planning_reuse_reason in {"planning_call_budget_exhausted", "planning_api_budget_exhausted"}:
                summary["planning_budget_exhausted"] = True
                summary["planning_budget_exhausted_frames"] += 1
            planning_updated = False
            if planning_refresh["allowed"]:
                event_type = inference_metadata.get("eventType") or inference_metadata.get("pair_type") or ""
                pair_type = inference_metadata.get("pair_type") or ""
                vrus_present = bool(scene.vrus_present)
                try:
                    with (
                        service.llm.usage_context("planning"),
                        service.llm.phase_usage_context(
                            f"{experiment_phase}_planning"
                        ),
                    ):
                        planning_output = planning_service.plan(
                            dataset=args.dataset,
                            driver_type=effective_driver_type,
                            feedback=episode_feedback,
                            planning_interval=planning_interval,
                            current_frame=current_frame_id,
                            time_horizon_s=args.planning_time_horizon_s,
                            recent_scene_summaries=compact_json(scene_history_for_planning, max_items=args.planning_max_history),
                            recent_safety_summaries=compact_json(safety_history_for_planning, max_items=args.planning_max_history),
                            recent_decision_summaries=compact_json(
                                [summarize_decision(d) for d in decision_list],
                                max_items=args.planning_max_history,
                            ),
                            current_safety_snapshot=json.dumps(
                                summarize_safety(frame_safety),
                                ensure_ascii=False,
                            ),
                            event_type=event_type,
                            pair_type=pair_type,
                            vrus_present=vrus_present,
                            cache_context=current_scope,
                        )
                except Exception as exc:
                    if dilu_method or action_output:
                        fail_episode(idx, f"Action planning error: {exc}")
                    raise

                planning_fallback = bool(
                    planning_output.get("diagnostics", {}).get("fallback")
                )
                planning_cache_hit = bool(
                    planning_output.get("diagnostics", {}).get(
                        "planning_cache_hit", False
                    )
                )
                if planning_cache_hit:
                    summary["planning_cache_hits"] = (
                        summary.get("planning_cache_hits", 0) + 1
                    )
                else:
                    summary["planning_cache_misses"] = (
                        summary.get("planning_cache_misses", 0) + 1
                    )
                if not planning_fallback:
                    planning_updated = planning_memory.update(
                        planning_output, current_frame_id
                    )
                last_planning_attempt_frame = current_frame_id

                if planning_fallback:
                    summary["planning_failures"] = summary.get("planning_failures", 0) + 1

                planning_record = {
                    "event_index": idx,
                    "experiment_phase": experiment_phase,
                    "frame_pos": frame_pos,
                    "frame_index": scene.frame_index,
                    "planning": planning_output,
                    "planning_success": not planning_fallback,
                    "planning_cache_hit": planning_cache_hit,
                    "planning_source": (
                        "planning_cache_hit"
                        if planning_cache_hit
                        else "planning_llm"
                    ),
                    "risk_phase": risk_phase,
                    "risk_phase_changed": risk_phase_changed,
                    "planning_refresh_reasons": planning_refresh_reasons,
                    "planning_policy": planning_policy(args),
                    "planning_refresh": planning_refresh,
                }

                planning_records.append(planning_record)
                if is_evaluation_phase:
                    global_planning_records.append(planning_record)

                summary["planning_calls"] = summary.get("planning_calls", 0) + 1
                for reason in planning_refresh_reasons or ["unspecified"]:
                    _increment_distribution(
                        summary,
                        "planning_refresh_reason_distribution",
                        reason,
                    )
                append_jsonl(planning_trace_path, planning_record)
                if service.llm.budget_exhausted("planning"):
                    summary["planning_budget_exhausted"] = True

            # ============================================================
            # 2.1 Planning Hint 给 Reactive Thread
            # ============================================================
            planning_hint = ""
            planning_peek = bool(getattr(args, "planning_peek", 1))
            planning_admission = planning_memory.admission(
                current_frame_id, enabled=planning_enabled, peek=planning_peek
            )
            if planning_admission["hint_admitted"]:
                planning_hint = planning_memory.to_reactive_hint(
                    current_frame=current_frame_id
                )
                if not planning_hint:
                    planning_admission.update(hint_admitted=False, suppression_reason="hint_size_limit")
                elif not planning_updated:
                    if not planning_reuse_reason:
                        planning_reuse_reason = (
                            "refresh_failed"
                            if planning_refresh["allowed"]
                            else "phase_stable"
                            if not risk_phase_changed
                            else f"phase_changed_reused:{risk_phase}"
                        )
                    summary["planning_reuse_frames"] = (
                        summary.get("planning_reuse_frames", 0) + 1
                    )
                    _increment_distribution(
                        summary,
                        "planning_reuse_reason_distribution",
                        planning_reuse_reason,
                    )
            planning_metadata = {
                **planning_admission, "risk_phase": risk_phase,
                "risk_phase_changed": risk_phase_changed,
                "planning_reuse_reason": planning_reuse_reason,
            }

            case_memory_query = build_case_memory_query(
                event_index=idx,
                memory_order=episode_sequence_order,
                dataset=args.dataset,
                metadata=inference_metadata,
                scene=scene,
                frame_safety=frame_safety,
                risk_phase=risk_phase,
                profile_name=args.profile_name,
            )
            case_memory_result = case_memory.retrieve(
                case_memory_query,
                current_event_index=episode_sequence_order,
            )
            case_hint = case_memory_hint_text(case_memory_result)
            if (
                case_hint
                and bool(getattr(args, "case_memory_include_in_prompt", 1))
            ):
                planning_metadata["case_memory_hint"] = case_hint
                planning_metadata["case_memory"] = case_memory_result
            elif case_memory_result.get("enabled"):
                planning_metadata["case_memory"] = case_memory_result

            planning_conflict, planning_conflict_detail = False, {}
            if planning_hint:
                planning_conflict, planning_conflict_detail = (
                    planning_reactive_conflict(planning_memory, recent_decisions)
                )
            if planning_conflict:
                summary["planning_reactive_conflict_frames"] = (
                    summary.get("planning_reactive_conflict_frames", 0) + 1
                )

            # ==================================================
            # 3. RAG v1：当前帧只执行一次，并使用当前帧安全指标
            # ==================================================
            rag_started = time.perf_counter()
            try:
                profile_for_rag = None

                try:
                    profile_for_rag = service.repo.load()
                except Exception:
                    profile_for_rag = None

                rag_result = rag.run(
                    dataset=args.dataset,
                    scene=scene,
                    frame_safety=frame_safety,
                    metadata=inference_metadata,
                    driver_type=effective_driver_type,
                    feedback=episode_feedback,
                    planning_hint=planning_hint,
                    profile=profile_for_rag,
                    cache_context=current_scope,
                )

                if not isinstance(rag_result, dict):
                    rag_result = make_empty_rag_result(
                        dataset=args.dataset,
                        scene=scene,
                        metadata=inference_metadata,
                        budget=getattr(args, "rag_budget", "reactive"),
                    )

                evidence_pack = rag_result.get("evidence_pack") or evidence_pack
                rag_cache_info = rag_result.get("cache") or {}
                if rag_cache_info.get("type") == "rag_evidence":
                    rag_cache_hit = bool(rag_cache_info.get("hit", False))
                    if rag_cache_hit:
                        summary["rag_cache_hits"] = (
                            summary.get("rag_cache_hits", 0) + 1
                        )
                    else:
                        summary["rag_cache_misses"] = (
                            summary.get("rag_cache_misses", 0) + 1
                        )

            except Exception as e:
                print(f"[WARN] RAG failed: event={idx}, frame={scene.frame_index}, error={e}")
            finally:
                # Deterministic comparators have RAG forcibly disabled. The
                # no-op orchestration path remains for schema consistency, but
                # must not be reported as a retrieval call or RAG latency.
                if baseline_variant == "responsivegpt_full":
                    rag_phase_stats[experiment_phase]["calls"] += 1
                    rag_phase_stats[experiment_phase]["latencies_ms"].append(
                        (time.perf_counter() - rag_started) * 1000.0
                    )

            # ============================================================
            # 3. Reactive Thread / LLM 调用策略
            # ============================================================
            current_evidence_ids = tuple(
                item.get("evidence_id")
                for item in evidence_pack.get("items", [])
                if isinstance(item, dict)
            )
            current_evidence_signature = semantic_evidence_signature(
                evidence_pack,
                top_k=int(getattr(args, "rag_evidence_signature_top_k", 3) or 3),
            )
            raw_evidence_changed = (
                current_evidence_signature != last_llm_evidence_signature
            )
            evidence_changed = False
            evidence_debounce_frames = max(
                0,
                int(getattr(args, "rag_evidence_debounce_frames", 0) or 0),
            )
            if raw_evidence_changed:
                summary["rag_evidence_change_raw_count"] = (
                    summary.get("rag_evidence_change_raw_count", 0) + 1
                )
                if current_evidence_signature != pending_evidence_signature:
                    pending_evidence_signature = current_evidence_signature
                    pending_evidence_change_start_frame_pos = frame_pos
                persisted_frames = (
                    frame_pos - pending_evidence_change_start_frame_pos
                    if pending_evidence_change_start_frame_pos is not None
                    else 0
                )
                if persisted_frames >= evidence_debounce_frames:
                    evidence_changed = True
                    summary["rag_evidence_change_confirmed_count"] = (
                        summary.get("rag_evidence_change_confirmed_count", 0) + 1
                    )
                else:
                    summary["rag_evidence_change_debounced_frames"] = (
                        summary.get("rag_evidence_change_debounced_frames", 0) + 1
                    )
            else:
                pending_evidence_signature = None
                pending_evidence_change_start_frame_pos = None

            grounding_missing_ids = tuple(sorted(
                set(
                    str(x)
                    for x in recent_decisions[-1].get(
                        "used_evidence_ids", []
                    )
                )
                - {
                    str(item.get("evidence_id"))
                    for item in evidence_pack.get("items", [])
                    if isinstance(item, dict)
                    and item.get("evidence_id") is not None
                }
            )) if (
                getattr(args, "require_grounded_decision", 0)
                and recent_decisions
            ) else ()
            grounding_refresh_required = False
            grounding_debounce_frames = max(
                0,
                int(getattr(args, "grounding_refresh_debounce_frames", 0) or 0),
            )
            if grounding_missing_ids:
                summary["grounding_refresh_raw_count"] = (
                    summary.get("grounding_refresh_raw_count", 0) + 1
                )
                if grounding_missing_ids != pending_grounding_missing_ids:
                    pending_grounding_missing_ids = grounding_missing_ids
                    pending_grounding_missing_start_frame_pos = frame_pos
                persisted_frames = (
                    frame_pos - pending_grounding_missing_start_frame_pos
                    if pending_grounding_missing_start_frame_pos is not None
                    else 0
                )
                if persisted_frames >= grounding_debounce_frames:
                    grounding_refresh_required = True
                    summary["grounding_refresh_confirmed_count"] = (
                        summary.get("grounding_refresh_confirmed_count", 0) + 1
                    )
                else:
                    summary["grounding_refresh_debounced_frames"] = (
                        summary.get("grounding_refresh_debounced_frames", 0) + 1
                    )
            else:
                pending_grounding_missing_ids = None
                pending_grounding_missing_start_frame_pos = None
            planning_hint_updated = (
                bool(planning_hint)
                and planning_metadata.get("last_update_frame") is not None
                and planning_metadata.get("last_update_frame") != last_llm_planning_update_frame
            )
            gate_reasons = llm_call_reasons(
                policy=getattr(args, "llm_policy", "hybrid"),
                frame_pos=frame_pos,
                frame_safety=frame_safety,
                stride=int(getattr(args, "llm_stride", 5)),
                risk_threshold=effective_llm_risk_threshold,
                max_stale_frames=effective_llm_max_stale_frames,
                risk_delta_threshold=effective_llm_risk_delta_threshold,
                last_llm_frame_pos=last_llm_frame_pos,
                last_llm_risk_level=last_llm_risk_level,
                last_llm_risk_index=last_llm_risk_index,
                evidence_changed=evidence_changed,
                grounding_refresh_required=grounding_refresh_required,
                planning_hint_updated=planning_hint_updated,
                risk_phase_changed=risk_phase_changed,
                novelty_detected=bool(
                    case_memory_result.get("novelty_detected", False)
                ),
                planning_reactive_conflict=planning_conflict,
            )
            call_llm = bool(gate_reasons)
            if dilu_method or action_output:
                if scene.frame_index is None:
                    fail_episode(idx, "Action benchmark requires source frame indices")
                interval = service.decision_interval_frames if dilu_method else action_protocol["interval_frames"]
                call_llm = (last_dilu_frame is None or
                            scene.frame_index - last_dilu_frame >= interval)
                gate_reasons = ["dilu_decision_tick" if dilu_method else "controlled_action_tick"] if call_llm else []
                if call_llm:
                    last_dilu_frame = scene.frame_index

            # dry_run / inspect_only 理论上前面已经 continue，这里再防御一次
            if dry_run or inspect_only:
                call_llm = False
                gate_reasons = []

            max_llm_calls = int(getattr(args, "max_llm_calls", 0) or 0)
            if call_llm and frame_pos < llm_cooldown_until_frame_pos:
                call_llm = False
                gate_reasons = []
                llm_skip_reason = "llm_error_cooldown"
                summary["llm_error_cooldown_skipped_frames"] = (
                    summary.get("llm_error_cooldown_skipped_frames", 0) + 1
                )
            elif call_llm and max_llm_calls > 0 and summary.get("llm_calls", 0) >= max_llm_calls:
                call_llm = False
                gate_reasons = []
                llm_skip_reason = "llm_call_budget_exhausted"
                summary["llm_budget_exhausted"] = True
                summary["llm_budget_exhausted_frames"] += 1
            elif call_llm and service.llm.budget_exhausted("reactive"):
                call_llm = False
                gate_reasons = []
                llm_skip_reason = "llm_api_budget_exhausted"
                summary["llm_budget_exhausted"] = True
                summary["llm_budget_exhausted_frames"] += 1
            else:
                llm_skip_reason = ""
            if (dilu_method or action_output) and llm_skip_reason:
                fail_episode(idx, f"Action decision tick skipped: {llm_skip_reason}")
            if call_llm:
                for reason in gate_reasons or ["unspecified"]:
                    _increment_distribution(
                        summary,
                        "llm_call_reason_distribution",
                        reason,
                    )
            else:
                if not llm_skip_reason:
                    if baseline_controller is not None:
                        llm_skip_reason = f"baseline:{baseline_variant}"
                    elif recent_decisions and bool(getattr(args, "reuse_last_decision", 1)):
                        llm_skip_reason = "reuse_last_decision"
                    elif str(getattr(args, "llm_policy", "hybrid")).lower() == "none":
                        llm_skip_reason = "policy_none"
                    else:
                        llm_skip_reason = "physics_fallback_no_gate_reason"
                _increment_distribution(
                    summary,
                    "llm_skip_reason_distribution",
                    llm_skip_reason,
                )

            llm_succeeded = False
            baseline_outcome = None
            if call_llm:
                step_feedback = episode_feedback
                if (
                    bool(getattr(args, "feedback_once_per_episode", 0))
                    and feedback_consumed
                ):
                    step_feedback = ""
                try:
                    with (
                        service.llm.usage_context("reactive"),
                        service.llm.phase_usage_context(
                            f"{experiment_phase}_reactive"
                        ),
                    ):
                        result = service.step(
                            scene=scene,
                            driver_type=effective_driver_type,
                            feedback=step_feedback,
                            recent_decisions=recent_decisions,
                            planning_hint=planning_hint,
                            planning_metadata=planning_metadata,
                            evidence_pack=evidence_pack,
                            frame_safety=frame_safety,
                            require_grounded_decision=bool(getattr(args, "require_grounded_decision", 0)),
                            cache_context=current_scope,
                            allow_profile_update=(
                                not profile_protocol_enabled
                                or experiment_phase == "adaptation"
                            ),
                        )

                    raw_decision = dict(result.decision) if isinstance(result.decision, dict) else safe_dict(result.decision)
                    grounding = validate_grounding(raw_decision, evidence_pack)
                    decision = repair_decision_evidence_fields(raw_decision, evidence_pack)
                    output_grounding = validate_grounding(decision, evidence_pack)
                    llm_cache_hit = bool(
                        getattr(service.llm, "last_cache_hit", False)
                    )
                    if llm_cache_hit:
                        summary["llm_cache_hits"] = (
                            summary.get("llm_cache_hits", 0) + 1
                        )
                        decision_source = "llm_cache_hit"
                    else:
                        summary["llm_cache_misses"] = (
                            summary.get("llm_cache_misses", 0) + 1
                        )
                        decision_source = "llm"
                    summary["llm_calls"] += 1
                    llm_succeeded = True
                    if step_feedback:
                        feedback_consumed = True
                    if service.llm.budget_exhausted("reactive"):
                        summary["llm_budget_exhausted"] = True

                except LLMBudgetExceeded as e:
                    if dilu_method or action_output:
                        fail_episode(idx, f"Action budget exhausted; no physics substitution: {e}")
                    summary["llm_budget_exhausted"] = True
                    summary["llm_budget_exhausted_frames"] += 1
                    result = None
                    decision = fallback_decision_from_physics(frame_safety)
                    decision_source = "physics_fallback_after_llm_budget"
                    summary["non_llm_frames"] += 1
                    print(
                        f"[WARN] reactive LLM budget exhausted: "
                        f"event={idx}, frame={scene.frame_index}, error={e}"
                    )
                except Exception as e:
                    from ..infrastructure.request_ledger import raw_json,RequestUnresolved
                    from ..domain.decision_result import InvalidResponse
                    append_jsonl(os.path.join(logger.run_dir,'invalid_responses.jsonl'),{
                        'event_index':idx,'frame_index':scene.frame_index,'error_class':type(e).__name__,
                        'raw_response_text':raw_json(getattr(e,'raw',None)),
                        'raw_sha256':getattr(e,'raw_sha256',None),'attempt_id':getattr(service.llm,'last_attempt_id',None)})
                    if isinstance(e,RequestUnresolved):raise
                    kind = error_kind(e)
                    if dilu_method or action_output:
                        fail_episode(idx, f"Action decision error; no physics substitution: {e}")
                    if kind == "fatal_api":
                        summary["fatal_api_error_count"] = (
                            summary.get("fatal_api_error_count", 0) + 1
                        )
                        print(
                            f"[ERROR] fatal reactive LLM API error: "
                            f"event={idx}, frame={scene.frame_index}, error={e}"
                        )
                        raise
                    summary["llm_error_count"] = summary.get("llm_error_count", 0) + 1
                    summary["fallback_frame_count"] = summary.get("fallback_frame_count", 0) + 1
                    cooldown_frames = max(
                        0,
                        int(getattr(args, "llm_error_cooldown_frames", 0) or 0),
                    )
                    if kind in {"timeout", "connection", "rate_limit"} and cooldown_frames > 0:
                        llm_cooldown_until_frame_pos = max(
                            llm_cooldown_until_frame_pos,
                            frame_pos + cooldown_frames,
                        )
                        summary["llm_error_cooldown_activations"] = (
                            summary.get("llm_error_cooldown_activations", 0) + 1
                        )
                    if kind == "timeout":
                        summary["timeout_count"] = summary.get("timeout_count", 0) + 1
                    elif kind == "connection":
                        summary["connection_error_count"] = summary.get("connection_error_count", 0) + 1
                    elif kind == "rate_limit":
                        summary["rate_limit_count"] = summary.get("rate_limit_count", 0) + 1
                    else:
                        summary["other_llm_error_count"] = summary.get("other_llm_error_count", 0) + 1
                    print(
                        f"[WARN] service.step failed: "
                        f"event={idx}, frame={scene.frame_index}, error={e}"
                    )
                    result = None
                    decision = fallback_decision_from_physics(frame_safety)
                    decision['response_status']='invalid_response' if isinstance(e,ValueError) else 'request_failed'
                    decision['native_success']=False
                    decision_source = "physics_fallback_after_llm_error"
                    summary["non_llm_frames"] += 1

            else:
                result = None

                if baseline_controller is not None:
                    baseline_outcome = baseline_controller.decide(
                        scene=scene,
                        frame_safety=frame_safety,
                        profile=service.repo.load(),
                        recent_decisions=recent_decisions,
                        case_memory_result=case_memory_result,
                    )
                    decision = dict(baseline_outcome.decision)
                    decision_source = baseline_outcome.source
                elif bool(getattr(args, "reuse_last_decision", 1)) and recent_decisions:
                    decision = dict(recent_decisions[-1])
                    decision["source"] = "reused_last_decision"
                else:
                    decision = fallback_decision_from_physics(frame_safety)

                decision_source = decision.get("source", "physics_fallback")
                summary["non_llm_frames"] += 1

            if (dilu_method or action_output) and "action_id" not in decision:
                fail_episode(idx, "Missing native action; physics fallback is not an action baseline")

            # 给 decision 统一补充来源字段，后续 planning quality / CSV 会用到
            if decision_source not in {'llm','llm_cache_hit'}:
                decision.setdefault('response_status','fallback' if 'fallback' in decision_source else 'not_applicable')
                decision['native_success']=False
            elif dilu_method and 'action_id' in decision:
                decision['response_status']='valid_action'
                decision['native_success']=True
            decision["_source"] = decision_source
            decision["_planning_hint_used"] = bool(planning_hint) and llm_succeeded
            decision["_case_memory_prompt_used"] = bool(planning_metadata.get("case_memory_hint")) and llm_succeeded
            case_memory.record_usage(
                prompt_injected=decision["_case_memory_prompt_used"],
                accepted=(
                    bool(decision.get("_used_memory_ids")) and llm_succeeded
                    or bool(baseline_outcome and baseline_outcome.metadata.get("case_memory_accepted"))
                ),
                rule_changed=bool(baseline_outcome and baseline_outcome.metadata.get("case_memory_decision_changed")),
            )
            decision["_planning_age_frames"] = planning_metadata.get("planning_age_frames")
            decision["_ego_speed_mps"] = scene.ego_speed_mps
            decision["_headway_m"] = scene.headway_m

            if llm_succeeded:
                last_llm_frame_pos = frame_pos
                last_llm_risk_level = getattr(frame_safety, "physical_risk_level", None)
                last_llm_risk_index = getattr(frame_safety, "physical_risk_index", None)
                last_llm_evidence_ids = current_evidence_ids
                last_llm_evidence_signature = current_evidence_signature
                pending_evidence_signature = None
                pending_evidence_change_start_frame_pos = None
                pending_grounding_missing_ids = None
                pending_grounding_missing_start_frame_pos = None
                last_llm_planning_update_frame = planning_metadata.get("last_update_frame")

            decision_list.append(decision)

            # ==================================================
            # 3. grounding validation
            # ==================================================
            if decision_source != "llm":
                try:
                    grounding = validate_grounding(
                        decision=decision,
                        evidence_pack=evidence_pack,
                    )
                    if bool(getattr(args, "require_grounded_decision", 0)):
                        decision = repair_decision_evidence_fields(decision, evidence_pack)
                    output_grounding = validate_grounding(
                        decision=decision,
                        evidence_pack=evidence_pack,
                    )
                except Exception as e:
                    print(f"[WARN] grounding validation failed: event={idx}, frame={scene.frame_index}, error={e}")
                    grounding = make_empty_grounding()
                    output_grounding = make_empty_grounding()

            # ============================================================
            # 4. 基于 decision + scene 计算 step metrics
            # ============================================================
            m = compute_step_metrics(scene, decision, thresholds=thresholds)

            if result is not None:
                trigger_dicts = safe_list_dict(getattr(result, "triggers", []))
                guardrail_dict = safe_dict(getattr(result, "guardrails", {}))
                profile_dict = safe_dict(result.profile)
                active_profile_snapshot = profile_dict
                evidence_dict = getattr(result, "evidence", {}) or {}
                rules_list = safe_list_dict(getattr(result, "rules", []))
                profile_update = getattr(result, "profile_update", {})
            elif baseline_outcome is not None:
                trigger_dicts = safe_list_dict(baseline_outcome.triggers)
                guardrail_dict = safe_dict(baseline_outcome.guardrails)
                profile_dict = active_profile_snapshot
                evidence_dict = {}
                rules_list = []
                profile_update = {}
            else:
                trigger_dicts = []
                guardrail_dict = {}
                profile_dict = active_profile_snapshot
                evidence_dict = {}
                rules_list = []
                profile_update = {}

            if trigger_dicts:
                trigger_list_by_frame[frame_pos] = trigger_dicts

            if m.ttc_s is not None:
                ttc_values.append(m.ttc_s)
            if m.is_violation is not None:
                violation_flags.append(bool(m.is_violation))

            temporal_gate.record_decision(f'event:{idx}:frame:{scene.frame_index}',clock['source_time_s'])
            if llm_called or planning_updated:
                temporal_gate.mark_delivered([event['feedback_id'] for event in temporal['arrived_feedback']])
            append_jsonl(temporal_trace_path,{'event_index':idx,'decision_id':f'event:{idx}:frame:{scene.frame_index}',
                'user_id':current_scope['user_id'],'clock':clock,'temporal':temporal,'cache_scope':current_scope,
                'planning_context_invalidated':planning_identity_changed,
                'profile_hash_after':semantic_hash(safe_dict(service.repo.load())),
                'runtime_history_lengths':{'scene':len(scene_history_for_planning),'safety':len(safety_history_for_planning),'decisions':len(recent_decisions)},
                'cache_budget':cache_budget.stats() if cache_budget else None})
            recent_decisions.append(decision)
            if args.mode == "episode" and args.history_window > 0:
                recent_decisions = recent_decisions[-args.history_window:]
            elif args.mode == "batch":
                recent_decisions = []

            for trig in trigger_dicts:
                t_type = safe_trigger_type(trig)
                episode_trigger_stats[t_type] += 1
                if is_evaluation_phase:
                    global_trigger_stats[t_type] += 1
                episode_trigger_count += 1

            trace_evidence_pack = (
                evidence_pack
                if bool(getattr(args, "trace_detail", True))
                else compact_evidence_pack_for_trace(evidence_pack)
            )

            frame_record = {
                "event_index": idx,
                "experiment_phase": experiment_phase,
                "metadata": metadata,
                "input_policy": input_policy,
                "inference_metadata": inference_metadata,
                "sequence_path": sequence_path,
                "sequence_sha256": sequence_sha256,
                "scene": scene.__dict__,
                "profile": profile_dict,
                "decision": decision,
                "decision_source": decision_source,
                "baseline_variant": baseline_variant,
                "baseline_metadata": (
                    dict(baseline_outcome.metadata)
                    if baseline_outcome is not None else {}
                ),
                "risk_phase": risk_phase,
                "risk_phase_changed": risk_phase_changed,
                "llm_call_reasons": gate_reasons,
                "llm_skip_reason": "" if call_llm else llm_skip_reason,
                "planning_hint": planning_hint,
                "planning_admission": planning_admission,
                "planning_refresh": planning_refresh,
                "planning_reuse_reason": planning_reuse_reason,
                "planning_refresh_reasons": planning_refresh_reasons,
                "planning_reactive_conflict": planning_conflict,
                "planning_reactive_conflict_detail": planning_conflict_detail,
                "case_memory": case_memory_result,
                "budget_governor": budget_decision,
                "planning_memory": planning_memory.get() if bool(getattr(args, "use_planning_thread", 0)) else None,
                "triggers": trigger_dicts,
                "trigger_count": len(trigger_dicts),
                "guardrails": guardrail_dict,
                "profile_update": profile_update,
                "evidence": evidence_dict,
                "rules": rules_list,
                # ===== RAG v1 =====
                "rag_mode": getattr(args, "rag_mode", "none"),
                "rag_query": (rag_result or {}).get("rag_query", {}),
                "rag_cache": (rag_result or {}).get("cache", {}),
                "llm_cache_hit": bool(
                    decision_source == "llm_cache_hit"
                ),
                "evidence_pack": trace_evidence_pack,
                "grounding": grounding,
                "output_grounding": output_grounding,
                "step_metrics": {
                    "ttc_s": m.ttc_s,
                    "thw_s": m.thw_s,
                    "drac_mps2": m.drac_mps2,
                    "dcpa_m": m.dcpa_m,
                    "ttca_s": m.ttca_s,
                    "predicted_ttc_s": m.predicted_ttc_s,
                    "min_future_distance_m": m.min_future_distance_m,
                    "physical_risk_index": m.physical_risk_index,
                    "physical_risk_level": m.physical_risk_level,
                    "is_violation": m.is_violation,
                },
                "frame_safety": asdict(frame_safety),
                "metric_version":METRIC_VERSION,
                "source_time_s":scene.source_time_s,
                "decision_step":frame_pos,
                "dataset_risk_label": dataset_risk,
            }
            if action_input_protocol:
                frame_record["action_input_protocol"] = action_input_protocol
                frame_record["inference_metadata"] = inference_metadata
                if decision_source in {"llm", "llm_cache_hit"} and evidence_pack.get("num_evidence"):
                    frame_record["evidence_pack_ref"] = logger.write_evidence_snapshot(evidence_pack)
            if is_evaluation_phase:
                global_frame_records_for_rag.append(frame_record)
            logger.append_decision(frame_record)

            append_jsonl(profile_trace_path, {
                "event_index": idx,
                "frame_index": scene.frame_index,
                "profile": profile_dict,
            })

            append_jsonl(profile_delta_path, {
                "event_index": idx,
                "frame_index": scene.frame_index,
                "profile_update": profile_update,
            })

            append_jsonl(guardrail_trace_path, {
                "event_index": idx,
                "frame_index": scene.frame_index,
                "guardrails": guardrail_dict,
            })

            append_jsonl(rag_trace_path, {
                "event_index": idx,
                "frame_index": scene.frame_index,
                "dataset": args.dataset,
                "metadata": metadata,
                "rag_mode": getattr(args, "rag_mode", "full"),
                "rag_query": (rag_result or {}).get("rag_query", {}),
                "cache": (rag_result or {}).get("cache", {}),
                "retrieved": rag_result.get("retrieved"),
                "reranked": rag_result.get("reranked"),
                "evidence_pack": trace_evidence_pack,
                "decision_used_evidence_ids": decision.get("used_evidence_ids", []),
                "grounding": grounding,
                "output_grounding": output_grounding,
            })

            for trig in trigger_dicts:
                append_jsonl(trigger_trace_path, {
                    "event_index": idx,
                    "frame_index": scene.frame_index,
                    "trigger": trig,
                })

            used_evidence_ids = output_grounding.get("used_evidence_ids", [])
            hallucinated_ids = output_grounding.get("hallucinated_evidence_ids", [])

            write_frame_record(frame_metrics_path, FrameRecord.from_values(
                event_index=idx,
                recordingId=metadata.get('recordingId'),
                event_id=metadata.get('event_id'),
                eventType=metadata.get('eventType'),
                pair_type=metadata.get('pair_type'),
                location_id=metadata.get('location_id'),
                ego_id=metadata.get('egoId') or metadata.get('egoTrackId') or metadata.get('ego_track_id'),
                other_id=metadata.get('otherId') or metadata.get('otherTrackId') or metadata.get('trackId_2'),
                frame_index=scene.frame_index,
                ttc_s='' if m.ttc_s is None else round(m.ttc_s, 4),
                thw_s='' if m.thw_s is None else round(m.thw_s, 4),
                drac_mps2='' if m.drac_mps2 is None else round(m.drac_mps2, 4),
                dcpa_m='' if m.dcpa_m is None else round(m.dcpa_m, 4),
                ttca_s='' if m.ttca_s is None else round(m.ttca_s, 4),
                predicted_ttc_s='' if m.predicted_ttc_s is None else round(m.predicted_ttc_s, 4),
                min_future_distance_m='' if m.min_future_distance_m is None else round(m.min_future_distance_m, 4),
                physical_risk_index='' if m.physical_risk_index is None else round(m.physical_risk_index, 4),
                physical_risk_level=m.physical_risk_level,
                is_violation='' if m.is_violation is None else int(m.is_violation),
                ego_speed_mps=scene.ego_speed_mps,
                rel_speed_mps=scene.rel_speed_mps,
                headway_m=scene.headway_m,
                vrus_present=scene.vrus_present,
                num_triggers=safe_len(trigger_dicts),
                num_rules=safe_len(rules_list),
                num_law_evidence=safe_len(evidence_dict.get('laws', [])),
                num_case_evidence=safe_len(evidence_dict.get('cases', [])),
                num_scenario_evidence=safe_len(evidence_dict.get('scenarios', [])),
                llm_called=int(call_llm),
                decision_source=decision_source,
                planning_active=int(planning_memory.last_update_frame is not None),
                planning_age_frames=planning_admission['planning_age_frames'],
                planning_risk_level=planning_memory.get().get('risk_forecast', {}).get('risk_level'),
                planning_strategy=planning_memory.get().get('recommended_strategy', {}).get('strategy'),
                planning_hint_admitted=int(planning_admission['hint_admitted']),
                planning_freshness_state=planning_admission['state'],
                planning_refresh_blocked_reason=planning_refresh['blocked_reason'],
                rag_mode=getattr(args, 'rag_mode', 'none'),
                num_rag_evidence=evidence_pack.get('num_evidence', 0),
                used_evidence_count=safe_len(used_evidence_ids),
                is_grounded=int(bool(output_grounding.get('is_grounded'))),
                evidence_support_level=output_grounding.get('evidence_support_level', 'none'),
                hallucinated_evidence_count=safe_len(hallucinated_ids),
                execution_mode='normal',
                **metric_frame_values(scene,frame_safety,decision_step=frame_pos),
                response_status=decision.get('response_status', 'not_applicable'),
                native_success=decision_source in {'llm','llm_cache_hit'} and bool(decision.get('native_success',False)),
            ))

        episode_llm_violation = (sum(violation_flags) > 0) if violation_flags else False
        if dilu_method:
            episode_llm_violation = None
        episode_safety = aggregate_episode_safety_metrics(frame_safety_metrics_list)
        alignment = compute_llm_physics_alignment(
            frame_safety_metrics_list,
            decision_list,
        )
        behavior = compute_behavior_safety_metrics(
            frame_safety_metrics_list,
            decision_list,
            trigger_list_by_frame=trigger_list_by_frame,
        )
        alignment_record = asdict(alignment) if not dilu_method else {}
        behavior_record = asdict(behavior) if not dilu_method else {}
        episode_planning_enabled = bool(getattr(args, "use_planning_thread", 0))
        if episode_planning_enabled:
            planning_quality = compute_planning_quality(
                planning_records,
                frame_safety_metrics_list,
                decision_list,
                horizon=int(getattr(args, "planning_quality_horizon", 10)),
            )
            if is_evaluation_phase:
                global_planning_quality_records.append(planning_quality)
        else:
            planning_quality = {
                "planning_enabled": False,
                "planning_skip_reason": "planning thread disabled",
            }
        min_ttc_est = min(ttc_values) if ttc_values else None
        avg_ttc_est = (sum(ttc_values) / len(ttc_values)) if ttc_values else None
        violation_rate = (
            sum(1 for x in violation_flags if x) / len(violation_flags)
            if violation_flags else None
        )

        if is_evaluation_phase:
            global_episode_safety_records.append(asdict(episode_safety))
            global_alignment_records.append(alignment_record)
            global_behavior_records.append(behavior_record)
        case_memory_record = None if frozen_profile_phase else case_memory.add_episode(
            event_index=idx,
            memory_order=episode_sequence_order,
            dataset=args.dataset,
            metadata=inference_metadata,
            profile_name=args.profile_name,
            frame_safety_metrics=frame_safety_metrics_list,
            decisions=decision_list,
            planning_records=planning_records,
            risk_phase_counts=dict(episode_risk_phase_counts),
        )
        episode_summary = {
            "metric_version":METRIC_VERSION,
            "event_index": idx,
            "experiment_phase": experiment_phase,
            "dataset": args.dataset,
            "mode": args.mode,
            "metadata": metadata,
            "sequence_path": sequence_path,
            "dataset_risk_label": dataset_risk,
            "episode_num_frames": len(scenes),
            "episode_evaluated_num_frames": evaluated_frame_count,
            "frame_selection": frame_selection,
            "episode_llm_violation": episode_llm_violation,
            "episode_violation_rate": violation_rate,
            "episode_min_ttc_estimated": min_ttc_est,
            "episode_avg_ttc_estimated": avg_ttc_est,

            "episode_safety": asdict(episode_safety),
            "llm_physics_alignment": alignment_record,
            "behavior_safety": behavior_record,
            "risk_classification_available": not dilu_method,
            "dilu_reflection_status": dilu_protocol["reflection_status"] if dilu_method else None,

            "planning_quality": planning_quality,
            "planning_call_count": len(planning_records),
            "risk_phase_transition_count": episode_phase_transition_count,
            "case_memory_record": case_memory_record,

            "trigger_count": episode_trigger_count,
            "trigger_distribution": dict(episode_trigger_stats)
        }
        append_jsonl(episode_summary_path, episode_summary)

        summary["total_events"] += 1
        summary["total_frames"] += evaluated_frame_count
        summary["profile_protocol"][
            f"{experiment_phase}_frames"
        ] += evaluated_frame_count
        if is_evaluation_phase:
            summary["dataset_risk_true"] += int(dataset_risk)
        if is_evaluation_phase and not dilu_method:
            summary["episode_llm_violation_true"] += int(
                episode_llm_violation
            )
            summary["episode_agreement"] += int(
                episode_llm_violation == dataset_risk
            )
            all_y_true.append(bool(dataset_risk))
            all_y_pred.append(bool(episode_llm_violation))

        print(
            f"[{idx}] profile={args.profile_name} "
            f"{args.dataset}/{args.mode} "
            f"frames={evaluated_frame_count}/{len(scenes)} "
            f"dataset_risk={dataset_risk} "
            f"episode_llm_violation={episode_llm_violation} "
            f"triggers={episode_trigger_count}"
        )
        commit_episode_checkpoint(idx)

    no_evaluation_episodes = (
        bool(summary["profile_protocol"].get("enabled"))
        and int(
            summary["profile_protocol"].get("evaluation_events", 0)
            or 0
        ) == 0
    )
    if dry_run or inspect_only or no_evaluation_episodes or dilu_method:
        summary["classification_skipped"] = True
        if dilu_method:
            summary["classification_skip_reason"] = "DiLu outputs actions, not risk or legal-compliance labels"
        elif no_evaluation_episodes and not (dry_run or inspect_only):
            summary["classification_skip_reason"] = (
                "No evaluation episodes were executed; adaptation-only "
                "pilot runs do not produce formal classification metrics."
            )
        else:
            summary["classification_skip_reason"] = (
                "dry_run/inspect_only does not call LLM, so no valid "
                "model predictions exist."
            )

        summary["episode_llm_violation_true"] = None
        summary["episode_agreement"] = None
        summary["episode_agreement_rate"] = None

        summary["confusion_matrix"] = None
        summary["precision"] = None
        summary["recall"] = None
        summary["f1"] = None
        summary["accuracy"] = None
        summary["total"] = 0

    else:
        summary["classification_skipped"] = False

        summary["episode_agreement_rate"] = (
            summary["episode_agreement"]
            / summary["profile_protocol"]["evaluation_events"]
            if summary["profile_protocol"]["evaluation_events"] else 0.0
        )

        cls = compute_confusion_and_scores(all_y_true, all_y_pred)
        summary.update(cls)

    summary["trigger_distribution"] = dict(global_trigger_stats)
    summary["total_triggers"] = sum(global_trigger_stats.values())
    summary["avg_triggers_per_event"] = (
        summary["total_triggers"]
        / summary["profile_protocol"]["evaluation_events"]
        if summary["profile_protocol"]["evaluation_events"] else 0.0
    )
    summary["avg_triggers_per_frame"] = (
        summary["total_triggers"]
        / summary["profile_protocol"]["evaluation_frames"]
        if summary["profile_protocol"]["evaluation_frames"] else 0.0
    )

    summary["llm_call_rate"] = (
        summary["llm_calls"] / summary["total_frames"]
        if summary["total_frames"] else 0.0
    )
    summary["overall_llm_call_rate"] = summary["llm_call_rate"]
    summary["llm_call_rate_scope"] = "overall_executed_phases"
    evaluation_frames = int(
        summary["profile_protocol"].get("evaluation_frames", 0) or 0
    )
    summary["fallback_frame_rate"] = (
        summary.get("fallback_frame_count", 0) / summary["reactive_frames"]
        if summary.get("reactive_frames", 0) else 0.0
    )

    def _avg(records, key):
        vals = [r.get(key) for r in records if finite(r.get(key))]
        return sum(vals) / len(vals) if vals else None

    summary["global_safety"] = {
        "avg_min_ttc_s": _avg(global_episode_safety_records, "min_ttc_s"),
        "avg_avg_ttc_s": _avg(global_episode_safety_records, "avg_ttc_s"),
        "avg_max_drac_mps2": _avg(global_episode_safety_records, "max_drac_mps2"),
        "avg_min_dcpa_m": _avg(global_episode_safety_records, "min_dcpa_m"),
        "avg_min_future_distance_m": _avg(global_episode_safety_records, "min_future_distance_m"),
        "avg_unsafe_ttc_ratio": _avg(global_episode_safety_records, "unsafe_ttc_ratio"),
        "avg_unsafe_thw_ratio": _avg(global_episode_safety_records, "unsafe_thw_ratio"),
        "avg_unsafe_drac_ratio": _avg(global_episode_safety_records, "unsafe_drac_ratio"),
        "avg_unsafe_dcpa_ratio": _avg(global_episode_safety_records, "unsafe_dcpa_ratio"),
        "avg_unsafe_future_distance_ratio": _avg(global_episode_safety_records, "unsafe_future_distance_ratio"),
        "avg_physical_risk_exposure": _avg(global_episode_safety_records, "physical_risk_exposure"),
        "avg_max_physical_risk_index": _avg(global_episode_safety_records, "max_physical_risk_index"),
    }

    summary["global_alignment"] = {
        "avg_alignment_accuracy": _avg(global_alignment_records, "alignment_accuracy"),
        "avg_overreaction_rate": _avg(global_alignment_records, "overreaction_rate"),
        "avg_underreaction_rate": _avg(global_alignment_records, "underreaction_rate"),
        "avg_mean_risk_level_error": _avg(global_alignment_records, "mean_risk_level_error"),
        "avg_llm_violation_rate": _avg(global_alignment_records, "llm_violation_rate"),
    }

    summary["global_behavior"] = {
        "avg_reaction_delay_frames": _avg(global_behavior_records, "reaction_delay_frames"),
        "avg_reaction_success_rate": _avg(
            global_behavior_records, "reaction_success_rate"
        ),
        "reaction_censored_episodes": sum(
            int(bool(record.get("reaction_censored")))
            for record in global_behavior_records
        ),
        "avg_trigger_delay_frames": _avg(global_behavior_records, "trigger_delay_frames"),
        "avg_decision_flip_rate": _avg(global_behavior_records, "decision_flip_rate"),
        "avg_risk_level_variance": _avg(global_behavior_records, "risk_level_variance"),
    }
    for section,records in [('global_safety',global_episode_safety_records),('global_alignment',global_alignment_records),('global_behavior',global_behavior_records)]:
        observations={}
        for field in list(summary[section]):
            if not field.startswith('avg_'):continue
            key=field[4:]
            if any(key in (r.get('metric_observations') or {}) for r in records):
                observations[field]=pool_observations([metric_from_record(r,key) for r in records])
                summary[section][field]=observations[field]['value']
        summary[section]['metric_observations']=observations
        summary[section]['metric_version']=METRIC_VERSION
    for key in ('reaction_delay_steps','reaction_delay_s'):
        observation=pool_observations([metric_from_record(r,key) for r in global_behavior_records])
        summary['global_behavior']['avg_'+key]=observation['value']
        summary['global_behavior']['metric_observations']['avg_'+key]=observation
    summary['global_behavior']['avg_reaction_delay_source_frames']=summary['global_behavior']['avg_reaction_delay_frames']
    if 'avg_reaction_delay_frames' in summary['global_behavior']['metric_observations']:
        summary['global_behavior']['metric_observations']['avg_reaction_delay_source_frames']=summary['global_behavior']['metric_observations']['avg_reaction_delay_frames']
    try:
        initial_profile = service.repo.get_template()
        final_profile = service.repo.load()
        profile_paths = [
            ("global", "risk_sensitivity"),
            ("global", "safety_weight"),
            ("global", "efficiency_weight"),
            ("longitudinal", "preferred_time_headway"),
            ("longitudinal", "min_time_headway"),
            ("lateral", "lane_change_aggressiveness"),
            ("lateral", "min_gap_acceptance"),
            ("interaction", "vehicle_vehicle_assertiveness"),
            ("interaction", "vehicle_cyclist_yield_bias"),
            ("interaction", "vehicle_pedestrian_yield_bias"),
        ]
        parameter_deltas = {}
        for section, key in profile_paths:
            before = (
                initial_profile.get(section, {}).get(key)
                if isinstance(initial_profile, dict)
                else None
            )
            after = (
                final_profile.get(section, {}).get(key)
                if isinstance(final_profile, dict)
                else None
            )
            if isinstance(before, (int, float)) and isinstance(
                after, (int, float)
            ):
                parameter_deltas[f"{section}.{key}"] = after - before
        summary["global_profile_adaptation"] = {
            "enabled": bool(getattr(args, "use_profile_learner", 0)),
            "changed_parameter_count": sum(
                abs(value) > 1e-12
                for value in parameter_deltas.values()
            ),
            "parameter_delta_l1": sum(
                abs(value) for value in parameter_deltas.values()
            ),
            "parameter_deltas": parameter_deltas,
            "initial_global": initial_profile.get("global", {}),
            "final_global": final_profile.get("global", {}),
        }
    except Exception as exc:
        summary["global_profile_adaptation"] = {
            "enabled": bool(getattr(args, "use_profile_learner", 0)),
            "error": str(exc),
        }
    api_usage = service.llm.usage_summary()
    phase_usage = service.llm.phase_usage_summary()
    reactive_usage = api_usage.get("reactive", {})
    planning_usage = api_usage.get("planning", {})
    reflection_usage = api_usage.get("reflection", {})
    phase_costs = {}
    for phase in ("adaptation", "evaluation"):
        reactive_phase = phase_usage.get(
            f"{phase}_reactive", {}
        )
        planning_phase = phase_usage.get(
            f"{phase}_planning", {}
        )
        reflection_phase = phase_usage.get(f"{phase}_reflection", {})
        phase_frames = int(
            summary["profile_protocol"].get(
                f"{phase}_frames", 0
            ) or 0
        )
        phase_costs[phase] = {
            "reflection_attempts": int(reflection_phase.get("attempts", 0) or 0),
            "reflection_total_tokens": int(reflection_phase.get("total_tokens", 0) or 0),
            "reflection_successes": int(reflection_phase.get("successes", 0) or 0),
            "frames": phase_frames,
            "reactive_attempts": int(
                reactive_phase.get("attempts", 0) or 0
            ),
            "reactive_successes": int(
                reactive_phase.get("successes", 0) or 0
            ),
            "reactive_total_tokens": int(
                reactive_phase.get("total_tokens", 0) or 0
            ),
            "reactive_cache_hits": int(
                reactive_phase.get("cache_hits", 0) or 0
            ),
            "reactive_cache_misses": int(
                reactive_phase.get("cache_misses", 0) or 0
            ),
            "reactive_latency_ms_p50": reactive_phase.get(
                "latency_ms_p50", 0.0
            ),
            "reactive_latency_ms_p95": reactive_phase.get(
                "latency_ms_p95", 0.0
            ),
            "reactive_attempt_rate": (
                int(reactive_phase.get("attempts", 0) or 0)
                / phase_frames if phase_frames else 0.0
            ),
            "planning_attempts": int(
                planning_phase.get("attempts", 0) or 0
            ),
            "planning_successes": int(
                planning_phase.get("successes", 0) or 0
            ),
            "planning_total_tokens": int(
                planning_phase.get("total_tokens", 0) or 0
            ),
            "planning_cache_hits": int(
                planning_phase.get("cache_hits", 0) or 0
            ),
            "planning_cache_misses": int(
                planning_phase.get("cache_misses", 0) or 0
            ),
            "planning_latency_ms_p50": planning_phase.get(
                "latency_ms_p50", 0.0
            ),
            "planning_latency_ms_p95": planning_phase.get(
                "latency_ms_p95", 0.0
            ),
            "planning_attempt_rate": (
                int(planning_phase.get("attempts", 0) or 0)
                / phase_frames if phase_frames else 0.0
            ),
            "rag_calls": int(
                rag_phase_stats[phase]["calls"]
            ),
            "rag_latency_ms_mean": (
                sum(rag_phase_stats[phase]["latencies_ms"])
                / len(rag_phase_stats[phase]["latencies_ms"])
                if rag_phase_stats[phase]["latencies_ms"] else 0.0
            ),
            "rag_latency_ms_p95": service.llm._percentile(
                rag_phase_stats[phase]["latencies_ms"], 0.95
            ),
        }
    summary["phase_costs"] = phase_costs
    summary["primary_metric_scope"] = "evaluation"
    summary["overall_total_events"] = int(
        summary.get("total_events", 0) or 0
    )
    summary["overall_total_frames"] = int(
        summary.get("total_frames", 0) or 0
    )
    summary["evaluation_total_events"] = int(
        summary["profile_protocol"].get("evaluation_events", 0) or 0
    )
    summary["evaluation_total_frames"] = evaluation_frames
    summary["evaluation_llm_call_rate"] = (
        phase_costs["evaluation"]["reactive_successes"]
        / evaluation_frames if evaluation_frames else 0.0
    )
    summary["llm_attempts"] = int(reactive_usage.get("attempts", 0) or 0)
    summary["planning_llm_attempts"] = int(
        planning_usage.get("attempts", 0) or 0
    )
    summary["llm_cache_hits"] = int(
        reactive_usage.get("cache_hits", summary.get("llm_cache_hits", 0)) or 0
    )
    summary["llm_cache_misses"] = int(
        reactive_usage.get(
            "cache_misses", summary.get("llm_cache_misses", 0)
        ) or 0
    )
    planning_service_cache_stats = planning_service.cache_stats()
    rag_cache_stats = rag.cache_stats()
    summary["planning_cache_hits"] = int(
        summary.get("planning_cache_hits", 0) or 0
    )
    summary["planning_cache_misses"] = int(
        summary.get("planning_cache_misses", 0) or 0
    )
    summary["rag_cache_hits"] = int(
        summary.get("rag_cache_hits", 0) or 0
    )
    summary["rag_cache_misses"] = int(
        summary.get("rag_cache_misses", 0) or 0
    )
    summary["api_usage"] = api_usage
    summary["cache_stats"] = {
        "llm": service.llm.cache.stats(),
        "planning": planning_service_cache_stats,
        "rag": rag_cache_stats,
    }
    reactive_budget = service.llm.budget_status("reactive")
    planning_budget = service.llm.budget_status("planning")
    summary["llm_budget_exhausted"] = bool(
        summary.get("llm_budget_exhausted")
        or reactive_budget["exhausted"]
    )
    summary["planning_budget_exhausted"] = bool(
        summary.get("planning_budget_exhausted")
        or planning_budget["exhausted"]
    )
    summary["reactive_request_budget_exhausted"] = bool(
        reactive_budget["attempts_exhausted"]
    )
    summary["reactive_token_budget_exhausted"] = bool(
        reactive_budget["tokens_exhausted"]
    )
    summary["planning_request_budget_exhausted"] = bool(
        planning_budget["attempts_exhausted"]
    )
    summary["planning_token_budget_exhausted"] = bool(
        planning_budget["tokens_exhausted"]
    )
    summary["reactive_token_overshoot"] = int(
        reactive_budget["token_overshoot"]
    )
    summary["planning_token_overshoot"] = int(
        planning_budget["token_overshoot"]
    )
    summary["case_memory"] = case_memory.stats()
    if dilu_method:
        decisions = [row["decision"] for row in global_frame_records_for_rag
                     if row.get("decision_source") in {"llm", "llm_cache_hit"}
                     and row.get("decision", {}).get("_dilu")]
        embedding_tokens = [d["_dilu"].get("embedding_total_tokens") for d in decisions]
        summary["dilu"] = {
            **dilu_protocol,
            "scope": "evaluation_decision_ticks",
            "decision_count": len(decisions),
            "action_distribution": dict(Counter(str(d["action_id"]) for d in decisions)),
            "retrieved_examples": sum(len(d["_dilu"]["retrieved_memory_ids"]) for d in decisions),
            "embedding_requests": sum(d["_dilu"].get("embedding_requests", 0) for d in decisions),
            "embedding_total_tokens": (sum(embedding_tokens)
                                       if all(value is not None for value in embedding_tokens) else None),
            "overall_embedding_usage": service.embedding_usage(),
            "risk_classification_available": False,
            "closed_loop_outcomes_available": False,
        }
        # Count transitions within an episode, never across unrelated clips.
        tick_rows = [row for row in global_frame_records_for_rag
                     if row.get("decision_source") in {"llm", "llm_cache_hit"}
                     and row.get("decision", {}).get("_dilu")]
        pairs = [(left, right) for left, right in zip(tick_rows, tick_rows[1:])
                 if left["event_index"] == right["event_index"]]
        summary["dilu"]["action_flip_rate_per_decision"] = (
            sum(left["decision"]["action_id"] != right["decision"]["action_id"]
                for left, right in pairs) / len(pairs) if pairs else None
        )
        summary["global_alignment"]["available"] = False
        summary["global_behavior"]["reaction_censored_episodes"] = None
    summary["budget_governor"] = budget_governor.stats()
    summary["global_planning_freshness"] = compute_planning_freshness_metrics(
        global_frame_records_for_rag, enabled=bool(getattr(args, "use_planning_thread", 0))
    )
    summary["token_time_efficiency"] = {
        "llm_calls": summary.get("llm_calls", 0),
        "llm_cache_hits": summary.get("llm_cache_hits", 0),
        "llm_cache_misses": summary.get("llm_cache_misses", 0),
        "llm_attempts": summary.get("llm_attempts", 0),
        "planning_calls": summary.get("planning_calls", 0),
        "planning_cache_hits": summary.get("planning_cache_hits", 0),
        "planning_cache_misses": summary.get("planning_cache_misses", 0),
        "planning_llm_attempts": summary.get("planning_llm_attempts", 0),
        "planning_reuse_frames": summary.get("planning_reuse_frames", 0),
        "planning_reactive_conflict_frames": summary.get(
            "planning_reactive_conflict_frames", 0
        ),
        "phase_transition_count": summary.get("phase_transition_count", 0),
        "rag_cache_hits": summary.get("rag_cache_hits", 0),
        "rag_cache_misses": summary.get("rag_cache_misses", 0),
        "non_llm_frames": summary.get("non_llm_frames", 0),
        "dry_run_frames": summary.get("dry_run_frames", 0),
        "inspect_frames": summary.get("inspect_frames", 0),
        "reactive_frames": summary.get("reactive_frames", 0),
        "total_frames": summary.get("total_frames", 0),
        "max_llm_calls": summary.get("max_llm_calls", 0),
        "max_planning_calls": summary.get("max_planning_calls", 0),
        "max_reactive_api_attempts": summary.get(
            "max_reactive_api_attempts", 0
        ),
        "max_reactive_tokens": summary.get("max_reactive_tokens", 0),
        "max_planning_api_attempts": summary.get(
            "max_planning_api_attempts", 0
        ),
        "max_planning_tokens": summary.get("max_planning_tokens", 0),
        "reactive_budget": reactive_budget,
        "planning_budget": planning_budget,
        "llm_budget_exhausted": summary.get("llm_budget_exhausted", False),
        "planning_budget_exhausted": summary.get("planning_budget_exhausted", False),
        "llm_budget_exhausted_frames": summary.get("llm_budget_exhausted_frames", 0),
        "planning_budget_exhausted_frames": summary.get("planning_budget_exhausted_frames", 0),
        "case_memory": summary["case_memory"],
        "budget_governor": summary["budget_governor"],
        "llm_cache_hit_rate": (
            summary.get("llm_cache_hits", 0)
            / (
                summary.get("llm_cache_hits", 0)
                + summary.get("llm_cache_misses", 0)
            )
            if (
                summary.get("llm_cache_hits", 0)
                + summary.get("llm_cache_misses", 0)
            ) else 0.0
        ),
        "planning_cache_hit_rate": (
            summary.get("planning_cache_hits", 0)
            / (
                summary.get("planning_cache_hits", 0)
                + summary.get("planning_cache_misses", 0)
            )
            if (
                summary.get("planning_cache_hits", 0)
                + summary.get("planning_cache_misses", 0)
            ) else 0.0
        ),
        "rag_cache_hit_rate": (
            summary.get("rag_cache_hits", 0)
            / (
                summary.get("rag_cache_hits", 0)
                + summary.get("rag_cache_misses", 0)
            )
            if (
                summary.get("rag_cache_hits", 0)
                + summary.get("rag_cache_misses", 0)
            ) else 0.0
        ),
        "planning_reuse_rate": (
            summary.get("planning_reuse_frames", 0) / summary["reactive_frames"]
            if summary.get("reactive_frames", 0) else 0.0
        ),
        "risk_phase_transition_rate": (
            summary.get("phase_transition_count", 0) / summary["reactive_frames"]
            if summary.get("reactive_frames", 0) else 0.0
        ),

        "reactive_llm_call_rate": (
            summary.get("llm_calls", 0) / summary["reactive_frames"]
            if summary.get("reactive_frames", 0) else 0.0
        ),
        "reactive_llm_attempt_rate": (
            summary.get("llm_attempts", 0) / summary["reactive_frames"]
            if summary.get("reactive_frames", 0) else 0.0
        ),
        "reactive_total_tokens": int(
            reactive_usage.get("total_tokens", 0) or 0
        ),
        "planning_total_tokens": int(
            planning_usage.get("total_tokens", 0) or 0
        ),
        "reflection_total_tokens": int(reflection_usage.get("total_tokens", 0) or 0),
        "reflection_api_attempts": int(reflection_usage.get("attempts", 0) or 0),
        "all_context_total_tokens": sum(int(item.get("total_tokens", 0) or 0) for item in api_usage.values()),
        "reactive_latency_ms_p50": reactive_usage.get("latency_ms_p50", 0.0),
        "reactive_latency_ms_p95": reactive_usage.get("latency_ms_p95", 0.0),
        "planning_latency_ms_p50": planning_usage.get("latency_ms_p50", 0.0),
        "planning_latency_ms_p95": planning_usage.get("latency_ms_p95", 0.0),
        "phase_costs": phase_costs,
        "evaluation_reactive_llm_attempt_rate": (
            phase_costs["evaluation"]["reactive_attempts"]
            / evaluation_frames if evaluation_frames else 0.0
        ),
        "evaluation_reactive_llm_call_rate": (
            phase_costs["evaluation"]["reactive_successes"]
            / evaluation_frames if evaluation_frames else 0.0
        ),
        "evaluation_planning_call_rate": (
            phase_costs["evaluation"]["planning_attempts"]
            / evaluation_frames if evaluation_frames else 0.0
        ),
        "evaluation_non_llm_frame_rate": (
            max(
                0,
                evaluation_frames
                - phase_costs["evaluation"]["reactive_successes"],
            )
            / evaluation_frames if evaluation_frames else 0.0
        ),
        "planning_call_rate": (
            summary.get("planning_calls", 0) / summary["reactive_frames"]
            if summary.get("reactive_frames", 0) else 0.0
        ),
        "non_llm_frame_rate": (
            summary.get("non_llm_frames", 0) / summary["reactive_frames"]
            if summary.get("reactive_frames", 0) else 0.0
        ),
    }
    planning_enabled = bool(getattr(args, "use_planning_thread", 0))
    planning_quality_available = (
        planning_enabled
        and not dry_run
        and not inspect_only
        and any(
            int(record.get("planning_call_count", 0) or 0) > 0
            for record in global_planning_quality_records
        )
    )

    if dry_run:
        planning_skip_reason = "dry_run skips Planning Thread and Reactive decisions"
    elif inspect_only:
        planning_skip_reason = "inspect_only only validates data loading"
    elif not planning_enabled:
        planning_skip_reason = "planning thread disabled"
    elif not planning_quality_available:
        planning_skip_reason = "no successful planning records generated"
    else:
        planning_skip_reason = None

    summary["global_planning"] = {
        "planning_enabled": planning_enabled,
        "planning_quality_available": planning_quality_available,
        "planning_skip_reason": planning_skip_reason,

        "total_planning_calls": summary.get("planning_calls", 0),
        "overall_planning_calls": summary.get("planning_calls", 0),
        "evaluation_planning_calls": phase_costs[
            "evaluation"
        ]["planning_attempts"],
        "planning_failures": summary.get("planning_failures", 0),

        "avg_planning_calls_per_event": (
            summary.get("planning_calls", 0) / summary["total_events"]
            if summary["total_events"] else 0.0
        ),
        "overall_avg_planning_calls_per_event": (
            summary.get("planning_calls", 0) / summary["total_events"]
            if summary["total_events"] else 0.0
        ),
        "avg_evaluation_planning_calls_per_event": (
            phase_costs["evaluation"]["planning_attempts"]
            / summary["profile_protocol"]["evaluation_events"]
            if summary["profile_protocol"]["evaluation_events"] else 0.0
        ),

        "num_planning_quality_records": sum(
            1
            for record in global_planning_quality_records
            if int(record.get("planning_call_count", 0) or 0) > 0
        ),

        "avg_planning_hit_rate": (
            _avg(global_planning_quality_records, "planning_hit_rate")
            if planning_quality_available else None
        ),
        "avg_planning_precision": (
            _avg(global_planning_quality_records, "planning_precision")
            if planning_quality_available else None
        ),
        "avg_planning_miss_rate": (
            _avg(global_planning_quality_records, "planning_miss_rate")
            if planning_quality_available else None
        ),
        "avg_planning_false_alarm_rate": (
            _avg(global_planning_quality_records, "planning_false_alarm_rate")
            if planning_quality_available else None
        ),
        "avg_planning_reactive_consistency": (
            _avg(global_planning_quality_records, "planning_reactive_consistency")
            if planning_quality_available else None
        ),
    }

    observations={}
    for name in ['planning_hit_rate','planning_precision','planning_miss_rate','planning_false_alarm_rate','planning_reactive_consistency']:
        observations['avg_'+name]=pool_observations([metric_from_record(r,name) for r in global_planning_quality_records])
        summary['global_planning']['avg_'+name]=observations['avg_'+name]['value']
    summary['global_planning']['metric_observations']=observations
    summary['global_planning']['censored_count']=sum(r.get('censored_count',0) for r in global_planning_quality_records)
    summary['global_planning']['unknown_count']=sum(r.get('unknown_count',0) for r in global_planning_quality_records)
    summary['global_rag'] = compute_rag_metrics(global_frame_records_for_rag)

    summary['qualification_version']='execution_qualification_v1'
    summary['frame_schema_version']=FRAME_SCHEMA_VERSION
    summary['technical_complete']=not bool(failed_events) and set(completed_event_indices)==set(selection['planned_execution_ids'])
    summary['evaluation_valid']=False
    summary['claim_supported']=False
    summary['qualification_reason']='Historical replay/inspection has no independent hidden simulated target or executed new-method control loop'
    summary['result_readiness']='DRY_RUN' if dry_run else 'INSPECT_ONLY' if inspect_only else 'ENGINEERING_ONLY'
    summary['runtime_resources']={'history_limit':HISTORY_FRAMES,'max_run_frames':MAX_RUN_FRAMES,'cache':cache_budget.stats() if cache_budget else None,'source_frames':summary.get('runtime_source_frames',0),'history_peak':summary.get('runtime_history_peak',0)}
    summary['request_ledger']=logger.ledger.summary()
    atomic_json(os.path.join(logger.run_dir,'summary.json'),summary)
    commit_episode_checkpoint(completed=True)

    with open(os.path.join(logger.run_dir, "summary.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["metric", "value"])
        for k, v in summary.items():
            if isinstance(v, (dict, list)):
                writer.writerow([k, json.dumps(v, ensure_ascii=False)])
            else:
                writer.writerow([k, v])

    trigger_csv_path = os.path.join(logger.run_dir, "trigger_summary.csv")
    with open(trigger_csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["trigger_type", "count"])
        for trigger_type, count in sorted(global_trigger_stats.items(), key=lambda x: x[0]):
            writer.writerow([trigger_type, count])

    try:
        plotter = TriggerPlotter(run_dir=logger.run_dir)
        plotter.plot_all()
    except Exception as e:
        print("[WARN] Trigger plotting failed:", e)

    return summary
