import argparse
import os
import json

from .experiment_builder import build_experiment_context
from .experiment_builder import apply_baseline_protocol
from ..application.baselines import BASELINE_VARIANTS
from .runner_core import run_interaction_experiment
from ..experiments.selection_manifest import selection_config


def main():
    parser = argparse.ArgumentParser(description="Unified multi-scenario ablation runner")

    parser.add_argument("--dataset", type=str, required=True, choices=["highd", "round", "ind"])
    parser.add_argument("--action_output", type=int, choices=[0, 1], default=0,
                        help="Opt-in native discrete-action benchmark for the full method; not alarm-to-action mapping.")
    parser.add_argument("--action_decision_interval_frames", type=int, default=25,
                        help="Source-frame cadence for the opt-in controlled action benchmark.")
    parser.add_argument("--mode", type=str, required=True, choices=["batch", "episode"],
                        help="episode: source-frame replay; batch: retrospective event-summary diagnostic only.")

    parser.add_argument("--summary_csv", type=str, required=True)
    parser.add_argument(
        "--sequence_root",
        type=str,
        default="",
        help="highD: root containing clips_multi_fixed_window; rounD: clips root; inD: scenes root",
    )

    parser.add_argument("--dry_run", type=int, default=0)
    parser.add_argument("--inspect_only", type=int, default=0)

    # LLM 策略
    # always      每帧调用
    # stride      每 N 帧调用
    # risk_only   只在物理风险帧调用
    # hybrid      风险帧 + 每 N 帧刷新
    # event_triggered 风险/证据/规划显著变化或决策过期时调用
    parser.add_argument(
        "--llm_policy",
        type=str,
        default="hybrid",
        choices=["always", "stride", "risk_only", "hybrid", "event_triggered", "none"],
    )
    parser.add_argument("--llm_stride", type=int, default=5)
    parser.add_argument("--llm_risk_threshold", type=float, default=0.35)
    parser.add_argument("--llm_max_stale_frames", type=int, default=30)
    parser.add_argument("--llm_risk_delta_threshold", type=float, default=0.15)
    parser.add_argument(
        "--llm_error_cooldown_frames",
        type=int,
        default=30,
        help="Frames to suppress reactive LLM retries after a timeout/connection/rate-limit failure.",
    )
    parser.add_argument("--max_llm_calls", type=int, default=0, help="Maximum LLM calls per run. 0 disables the cap.")
    parser.add_argument(
        "--max_reactive_api_attempts",
        type=int,
        default=0,
        help="Maximum reactive network requests, including explicit retries and fallback requests. 0 disables the cap.",
    )
    parser.add_argument(
        "--max_reactive_tokens",
        type=int,
        default=0,
        help="Maximum observed reactive tokens. The final admitted request may overshoot because usage is reported after completion.",
    )
    parser.add_argument("--reuse_last_decision", type=int, default=1)

    parser.add_argument("--use_planning_thread", type=int, default=1)
    parser.add_argument(
        "--planning_mode",
        type=str,
        default="interval_risk",
        choices=["off", "interval", "risk", "interval_risk"],
    )
    parser.add_argument("--planning_interval", type=int, default=20)
    parser.add_argument("--planning_min_gap", type=int, default=10)
    parser.add_argument("--planning_risk_threshold", type=float, default=0.45)
    parser.add_argument("--planning_time_horizon_s", type=float, default=3.0)
    parser.add_argument("--planning_max_history", type=int, default=12)
    parser.add_argument("--planning_quality_horizon", type=int, default=10)
    parser.add_argument("--max_planning_calls", type=int, default=0, help="Maximum planning calls per run. 0 disables the cap.")
    parser.add_argument("--max_reflection_api_attempts", type=int, default=0)
    parser.add_argument("--max_reflection_tokens", type=int, default=0)
    parser.add_argument("--dilu_memory_path", default="")
    parser.add_argument("--dilu_few_shot_num", type=int, default=3)
    parser.add_argument("--dilu_decision_interval_frames", type=int, default=25)
    parser.add_argument("--dilu_frame_rate_hz", type=float, default=25.0)
    parser.add_argument(
        "--max_planning_api_attempts",
        type=int,
        default=0,
        help="Maximum planning network requests, including explicit retries and fallback requests. 0 disables the cap.",
    )
    parser.add_argument(
        "--max_planning_tokens",
        type=int,
        default=0,
        help="Maximum observed planning tokens. The final admitted request may overshoot because usage is reported after completion.",
    )
    parser.add_argument(
        "--planning_peek",
        type=int,
        default=1,
        help="Whether Reactive Thread can read PlanningMemory hint.",
    )

    parser.add_argument(
        "--use_case_memory",
        type=int,
        default=0,
        help=(
            "Enable causal case memory. Only prior completed episodes are "
            "retrieved and no ground-truth labels are stored."
        ),
    )
    parser.add_argument("--case_memory_top_k", type=int, default=3)
    parser.add_argument("--case_memory_min_similarity", type=float, default=0.72)
    parser.add_argument(
        "--case_memory_novelty_threshold",
        type=float,
        default=0.45,
        help="If the best prior-case similarity is below this value, mark the frame as novel.",
    )
    parser.add_argument(
        "--case_memory_include_in_prompt",
        type=int,
        default=1,
        help="Append compact prior-case hints to the reactive planning hint when available.",
    )

    parser.add_argument(
        "--use_budget_governor",
        type=int,
        default=0,
        help="Enable dynamic token/time governor for RAG top-k, stale window, risk gates, and planning cadence.",
    )
    parser.add_argument("--budget_governor_warn_ratio", type=float, default=0.80)
    parser.add_argument("--budget_governor_critical_ratio", type=float, default=0.95)
    parser.add_argument(
        "--max_wall_time_s",
        type=float,
        default=0.0,
        help="Optional wall-time budget used by the dynamic governor. 0 disables wall-time pressure.",
    )

    # RAG
    parser.add_argument(
        "--rag_mode",
        type=str,
        default="full",
        choices=["none", "naive", "dataset_aware", "scenario_metric_aware", "full"],
    )

    parser.add_argument(
        "--rag_budget",
        type=str,
        default="reactive",
        choices=["reactive_low", "reactive_medium", "reactive", "planning", "episode"],
    )

    parser.add_argument("--rag_top_k", type=int, default=12)
    parser.add_argument("--require_grounded_decision", type=int, default=0)
    parser.add_argument(
        "--rag_evidence_debounce_frames",
        type=int,
        default=10,
        help="Require a semantic RAG evidence change to persist this many frames before it refreshes the reactive LLM.",
    )
    parser.add_argument(
        "--rag_evidence_signature_top_k",
        type=int,
        default=3,
        help="Number of top evidence items used to build the semantic RAG change signature.",
    )
    parser.add_argument(
        "--grounding_refresh_debounce_frames",
        type=int,
        default=10,
        help="Require missing cited evidence to persist this many frames before forcing a grounded refresh.",
    )
    parser.add_argument(
        "--llm_cache_dir",
        type=str,
        default=".cache/responsivegpt/llm",
        help="Persistent cache directory for exact LLM JSON responses.",
    )
    parser.add_argument(
        "--disable_llm_cache",
        type=int,
        default=0,
        help="Set 1 to disable exact LLM response cache.",
    )
    parser.add_argument(
        "--rag_cache_dir",
        type=str,
        default=".cache/responsivegpt/rag",
        help="Persistent cache directory for RAG evidence packs.",
    )
    parser.add_argument(
        "--disable_rag_cache",
        type=int,
        default=0,
        help="Set 1 to disable RAG evidence cache.",
    )
    parser.add_argument(
        "--planning_cache_dir",
        type=str,
        default=".cache/responsivegpt/planning",
        help="Persistent cache directory for validated planning outputs.",
    )
    parser.add_argument(
        "--disable_planning_cache",
        type=int,
        default=0,
        help="Set 1 to disable planning phase cache.",
    )

    parser.add_argument("--model_role", type=str, default="primary", choices=["primary", "fallback", "cheap"])
    parser.add_argument(
        "--baseline_variant",
        type=str,
        default="responsivegpt_full",
        choices=sorted(BASELINE_VARIANTS),
        help=(
            "Method identity. Non-LLM variants force no RAG, no planning, "
            "and no profile learner so the comparator is auditable."
        ),
    )
    parser.add_argument(
        "--baseline_model_path",
        type=str,
        default="",
        help=(
            "Required only by simple_risk_model. It must be a saved model "
            "trained on a recording-disjoint split."
        ),
    )
    parser.add_argument("--tag", type=str, default="ablation")
    parser.add_argument("--experiment_fingerprint", type=str, default="")
    parser.add_argument("--method_version", type=str, default="")
    parser.add_argument("--repeat_seed", type=int, default=0)
    parser.add_argument("--episode_order_seed", type=int, default=0)
    parser.add_argument("--driver_type", type=str, default="")
    parser.add_argument("--feedback", type=str, default="优先安全，避免明显危险操作")
    parser.add_argument('--user_id',type=str,default='',help='Visible simulated subject identity; missing identity isolates caches by run.')
    parser.add_argument('--feedback_events_jsonl',type=str,default='',help='Versioned controlled feedback schedule; source-clock visibility only, no preference commits.')
    parser.add_argument(
        "--feedback_once_per_episode",
        type=int,
        default=0,
        help="Inject non-empty human feedback only on the first successful LLM call of each episode.",
    )
    parser.add_argument(
        "--profile_adaptation_episodes",
        type=int,
        default=0,
        help=(
            "Use the first N ordered episodes for profile adaptation, then "
            "freeze the learned profile for held-out evaluation."
        ),
    )
    parser.add_argument(
        "--profile_protocol_enabled",
        type=int,
        default=0,
        help=(
            "Enable adaptation-then-frozen-evaluation protocol. With an "
            "adaptation budget of zero, the full run is frozen evaluation."
        ),
    )
    parser.add_argument(
        "--profile_adaptation_pool_episodes",
        type=int,
        default=0,
        help=(
            "Size of the fixed adaptation pool excluded from every evaluation "
            "condition. Each budget uses a prefix of this common pool."
        ),
    )
    parser.add_argument(
        "--profile_adaptation_allocation",
        type=str,
        default="neyman",
        choices=["neyman", "proportional"],
    )
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--resume_run_dir",
        type=str,
        default="",
        help="Stable run directory used for episode-level checkpoint resume.",
    )
    parser.add_argument(
        "--frame_selection",
        type=str,
        default="all",
        choices=["all", "critical"],
        help="'all' evaluates source frames. 'critical' is retrospective top-risk selection, not online evaluation.",
    )
    parser.add_argument(
        "--critical_top_k",
        type=int,
        default=5,
        help="Number of highest physical-risk frames kept per episode when --frame_selection=critical.",
    )
    parser.add_argument(
        "--start_index",
        type=int,
        default=0,
        help="Start row index in the summary CSV, inclusive. Use with --end_index for ranged full-data runs.",
    )
    parser.add_argument(
        "--end_index",
        type=int,
        default=-1,
        help="End row index in the summary CSV, exclusive. Negative means no upper bound.",
    )
    parser.add_argument(
        "--shard_id",
        type=int,
        default=-1,
        help="Shard id for modulo-based dataset sharding. Negative disables sharding.",
    )
    parser.add_argument(
        "--num_shards",
        type=int,
        default=0,
        help="Total number of modulo shards. Must be > shard_id when sharding is enabled.",
    )
    parser.add_argument("--profile_name", type=str, default="balanced", choices=["aggressive", "balanced", "conservative"])
    parser.add_argument("--profiles_dir", type=str, default="src/responsivegpt/data/profiles")

    parser.add_argument("--use_trigger", type=int, default=1)
    parser.add_argument("--use_profile_learner", type=int, default=1)
    parser.add_argument("--use_retriever", type=int, default=1)
    parser.add_argument("--history_window", type=int, default=10)
    parser.add_argument(
        "--trace_detail",
        type=int,
        default=1,
        help="Whether decision/rag traces store full evidence text. Set 0 for long matrix runs.",
    )

    parser.add_argument("--ttc_threshold", type=float, default=3.0)
    parser.add_argument("--distance_threshold", type=float, default=2.0)
    parser.add_argument("--drac_threshold", type=float, default=8.0)
    parser.add_argument('--source_frame_rate_hz',type=float,default=None)
    parser.add_argument('--aggregation_partition_json',default='')

    args = parser.parse_args()
    if not 0<=args.history_window<=64 or not 0<=args.planning_max_history<=64:raise ValueError('Selected-route history exceeds the frozen 64-frame bound')
    args.rag_top_k=min(args.rag_top_k,4)
    if args.feedback_events_jsonl:
        if not args.user_id or args.feedback or args.use_profile_learner or args.use_trigger or args.mode!='episode':
            raise ValueError('Timed feedback visibility currently requires episode mode, explicit user_id, empty legacy feedback, and disabled legacy learner/triggers')
    if args.source_frame_rate_hz is not None:
        import math
        if not math.isfinite(args.source_frame_rate_hz) or args.source_frame_rate_hz<=0:raise ValueError('source_frame_rate_hz must be finite and positive')
    selection_config(args)
    args.dry_run = bool(args.dry_run)
    args.inspect_only = bool(args.inspect_only)
    args.reuse_last_decision = bool(args.reuse_last_decision)
    args.trace_detail = bool(args.trace_detail)
    args.disable_llm_cache = bool(args.disable_llm_cache)
    args.disable_rag_cache = bool(args.disable_rag_cache)
    args.disable_planning_cache = bool(args.disable_planning_cache)

    if args.inspect_only and args.dry_run:
        raise ValueError("inspect_only and dry_run should not both be enabled.")
    if args.critical_top_k < 1:
        raise ValueError("--critical_top_k must be >= 1.")
    if args.max_llm_calls < 0:
        raise ValueError("--max_llm_calls must be >= 0.")
    if args.max_planning_calls < 0:
        raise ValueError("--max_planning_calls must be >= 0.")
    if args.max_reactive_api_attempts < 0:
        raise ValueError("--max_reactive_api_attempts must be >= 0.")
    if args.max_reactive_tokens < 0:
        raise ValueError("--max_reactive_tokens must be >= 0.")
    if args.max_reflection_api_attempts < 0 or args.max_reflection_tokens < 0:
        raise ValueError("Reflection budgets must be >= 0")
    if args.max_planning_api_attempts < 0:
        raise ValueError("--max_planning_api_attempts must be >= 0.")
    if args.max_planning_tokens < 0:
        raise ValueError("--max_planning_tokens must be >= 0.")
    if args.start_index < 0:
        raise ValueError("--start_index must be >= 0.")
    if args.end_index >= 0 and args.end_index < args.start_index:
        raise ValueError("--end_index must be >= --start_index when provided.")
    if args.shard_id >= 0:
        if args.num_shards <= 0:
            raise ValueError("--num_shards must be > 0 when --shard_id is set.")
        if args.shard_id >= args.num_shards:
            raise ValueError("--shard_id must be smaller than --num_shards.")

    # batch 模式强制无历史，避免 batch 误变 episode
    if args.mode == "batch":
        args.history_window = 0

    if args.use_retriever == 0:
        args.rag_mode = "none"

    apply_baseline_protocol(args)
    if args.baseline_variant == "simple_risk_model" and not args.baseline_model_path:
        raise ValueError(
            "--baseline_model_path is required for --baseline_variant "
            "simple_risk_model"
        )

    ctx = build_experiment_context(args)

    try:
        summary = run_interaction_experiment(args, ctx)
        runtime_profile_path = ctx["runtime_profile_path"]
        final_profile_path = ctx["final_profile_path"]
        if os.path.exists(runtime_profile_path):
            from ..infrastructure.atomic_io import atomic_json
            with open(runtime_profile_path, "r", encoding="utf-8") as f:
                final_profile = json.load(f)
            atomic_json(final_profile_path,final_profile)
        print("\nRun saved to:", ctx["logger"].run_dir)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    finally:ctx['logger'].close()


if __name__ == "__main__":
    main()
