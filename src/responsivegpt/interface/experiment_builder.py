import os
import json
import csv
from pathlib import Path
from types import SimpleNamespace
from dataclasses import asdict
from ..application.call_identity import endpoint_identity, semantic_hash
from ..experiments.selection_manifest import selection_config, census_candidates
from ..experiments.aggregation_identity import build_aggregation_identity
from ..evaluation.metric_observation import METRIC_VERSION
from ..application.runtime_resources import RunCacheBudget
from ..application.run_recovery import restore_checkpoint
from ..infrastructure.atomic_io import atomic_json

from ..application.service import ResponsiveGPTService
from ..application.dilu_baseline import DiLuBaselineService, load_baseline_memory
from ..infrastructure.dilu_embedder import make_memory_embedder
from ..application.trigger_manager import TriggerManager
from ..application.layered_profile_learner import LayeredProfileLearner
from ..application.baselines import (
    BaselineController,
    BASELINE_PROTOCOL_VERSION,
    baseline_protocol,
    is_llm_method,
    is_dilu_method,
    normalize_baseline_variant,
    artifact_sha256,
)
from ..application.online_inputs import replay_input_policy
from ..application.planning_policy import planning_policy

from ..infrastructure.embed_ollama import OllamaEmbedder
from ..infrastructure.llm_jiekou import JiekouChatModel
from ..infrastructure.profile_repo import JsonProfileRepository
from ..infrastructure.knowledge_base import KnowledgeBase
from ..infrastructure.kb_seed import default_kb_docs
from ..infrastructure.kb_json_loader import load_kb_json_dir, resolve_kb_dir
from ..infrastructure.hybrid_retriever import HybridRetriever
from ..infrastructure.null_modules import NullRetriever
from ..infrastructure.null_modules import NullTriggerManager
from ..infrastructure.null_modules import NullProfileLearner
from ..infrastructure.account_config import load_private_env
from ..infrastructure.noop_llm import NoOpLLM

from ..evaluation.run_logger import RunLogger


_RESUMABLE_RUN_ARTIFACTS = (
    "adapted_profile.json",
    "config.json",
    "decisions.jsonl",
    "episode_checkpoint.json.tmp",
    "episode_summary.jsonl",
    "final_profile.json",
    "frame_metrics.csv",
    "guardrail_trace.jsonl",
    "initial_profile.json",
    "planning_trace.jsonl",
    "profile_delta.jsonl",
    "profile_split_manifest.json",
    "profile_trace.jsonl",
    "temporal_trace.jsonl",
    "rag_trace.jsonl",
    "runtime_profile.json",
    "summary.csv",
    "summary.json",
    "trigger_summary.csv",
    "trigger_trace.jsonl",
)


def _prepare_resume_run_dir(run_dir: str) -> None:
    """Recover a pointer from immutable commits; never remove prior evidence."""
    path = Path(run_dir)
    checkpoint_path = path / "episode_checkpoint.json"
    if checkpoint_path.exists() and not (path/'checkpoint_commits').exists():
        return
    restore_checkpoint(checkpoint_path)


def load_env(path: str = ".env") -> dict:
    return load_private_env(path)


def resolve_profile_template_path(profiles_dir: str, profile_name: str) -> str:
    """
    对齐 highD / inD 已验证脚本：
    从项目根目录解析 profile 模板。
    同时保留相对路径 fallback，兼容 rounD 原写法。
    """
    current_file = Path(__file__).resolve()
    project_root = current_file.parents[3]

    candidate = project_root / profiles_dir / f"{profile_name}.json"
    if candidate.exists():
        return str(candidate)

    fallback = Path(profiles_dir) / f"{profile_name}.json"
    if fallback.exists():
        return str(fallback)

    raise FileNotFoundError(
        f"\n❌ Profile template not found:\n"
        f"  Tried: {candidate}\n"
        f"  Fallback: {fallback}\n"
    )


def select_model(env: dict, model_role: str):
    selected_model = env.get("PRIMARY_MODEL", "gpt-5.2")
    selected_fallback = env.get("FALLBACK_MODEL", "gpt-4.1")

    if model_role == "fallback":
        selected_model = env.get("FALLBACK_MODEL", "gpt-4.1")
        selected_fallback = None
    elif model_role == "cheap":
        selected_model = env.get("CHEAP_MODEL", "gpt-4o-mini")
        selected_fallback = None

    return selected_model, selected_fallback


def build_service(
    *,
    env: dict,
    template_profile_path: str,
    runtime_profile_path: str,
    model_role: str,
    use_trigger: bool,
    use_profile_learner: bool,
    use_retriever: bool,
    dataset: str,
    repeat_seed: int = 0,
    llm_cache_dir: str | None = None,
    llm_cache_enabled: bool = True,
    request_ledger=None,
    cache_budget=None,
) -> ResponsiveGPTService:
    embedder = OllamaEmbedder(
        base_url=env.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        model=env.get("OLLAMA_EMBED_MODEL", "nomic-embed-text"),
        request_ledger=request_ledger,
        cache_budget=cache_budget,
    )

    if use_retriever:
        kb_dir = resolve_kb_dir(env.get("KB_DIR"))
        if kb_dir:
            docs = load_kb_json_dir(kb_dir)
        else:
            docs = default_kb_docs()

        kb = KnowledgeBase(docs)
        retriever = HybridRetriever(kb=kb, embedder=embedder)
    else:
        retriever = NullRetriever()

    selected_model, selected_fallback = select_model(env, model_role)

    llm = JiekouChatModel(
        api_key=env.get("JIEKOU_API_KEY", ""),
        base_url=env.get("JIEKOU_BASE_URL", "https://api.jiekou.ai/openai"),
        primary_model=selected_model,
        fallback_model=selected_fallback,
        max_completion_tokens=int(env.get("LLM_MAX_COMPLETION_TOKENS", "2048")),
        timeout_s=float(env.get("LLM_TIMEOUT_S", "120")),
        max_retries=int(env.get("LLM_MAX_RETRIES", "1")),
        seed=repeat_seed,
        cache_dir=llm_cache_dir,
        cache_enabled=llm_cache_enabled,
        transport=env.get("LLM_TRANSPORT", "openai_chat"),
        anthropic_base_url=env.get("ANTHROPIC_BASE_URL") or None,
        request_ledger=request_ledger,
    )
    llm.cache.budget=cache_budget

    repo = JsonProfileRepository(
        template_path=template_profile_path,
        runtime_path=runtime_profile_path,
        auto_init=True,
    )

    if use_trigger:
        # 对齐已验证脚本：
        # highD / rounD distance_threshold=2.0
        # inD distance_threshold=2.5
        distance_threshold = 2.5 if dataset.lower() == "ind" else 2.0

        trigger_manager = TriggerManager(
            ttc_threshold=3.0,
            distance_threshold=distance_threshold,
            persistent_risk_ratio_threshold=0.4,
            persistent_window=5,
        )
        # Profile updates are already persisted in the runtime repository.
        # The legacy trigger store was write-only in this execution path and
        # accumulated TTL events without affecting decisions.
        trigger_state_store = None
    else:
        trigger_manager = NullTriggerManager()
        trigger_state_store = None

    profile_learner = LayeredProfileLearner(lr=0.2) if use_profile_learner else NullProfileLearner()

    return ResponsiveGPTService(
        retriever=retriever,
        chat_model=llm,
        profile_repo=repo,
        trigger_manager=trigger_manager,
        profile_learner=profile_learner,
        trigger_state_store=trigger_state_store,
    )


def apply_baseline_protocol(args) -> str:
    """Enforce the declared component budget of deterministic comparators."""
    variant = normalize_baseline_variant(
        getattr(args, "baseline_variant", "responsivegpt_full")
    )
    args.baseline_variant = variant
    for name, value in baseline_protocol(variant).items():
        setattr(args, name, value)
    return variant


def build_baseline_service(
    *,
    template_profile_path: str,
    runtime_profile_path: str,
    dataset: str,
    variant: str,
    model_path: str = "",
):
    repo = JsonProfileRepository(
        template_path=template_profile_path,
        runtime_path=runtime_profile_path,
        auto_init=True,
    )
    if variant == "trigger_only":
        trigger_manager = TriggerManager(
            ttc_threshold=3.0,
            distance_threshold=2.5 if dataset.lower() == "ind" else 2.0,
            persistent_risk_ratio_threshold=0.4,
            persistent_window=5,
        )
    else:
        trigger_manager = NullTriggerManager()
    service = SimpleNamespace(
        repo=repo,
        llm=NoOpLLM(),
        retriever=NullRetriever(),
        trigger_manager=trigger_manager,
    )
    controller = BaselineController(
        variant,
        trigger_manager=trigger_manager,
        model_path=model_path,
    )
    return service, controller


def build_experiment_context(args):
    selection = selection_config(args)
    env = load_private_env()
    baseline_variant = apply_baseline_protocol(args)
    action_output = bool(getattr(args, "action_output", 0))
    if action_output and (baseline_variant != "responsivegpt_full" or args.mode != "episode"
                          or getattr(args, "frame_selection", "all") != "all"
                          or int(getattr(args, "action_decision_interval_frames", 25)) <= 0):
        raise ValueError("Native full-method actions require episode/all frames and a positive source-frame cadence")
    dilu_memory = None
    if is_dilu_method(baseline_variant):
        if args.mode != "episode":
            raise ValueError("DiLu requires episode mode with current-frame multi-actor observations")
        shots = int(getattr(args, "dilu_few_shot_num", 3))
        dilu_memory = load_baseline_memory(
            baseline_variant, getattr(args, "dilu_memory_path", ""), shots,
        )
    if is_llm_method(baseline_variant) and not env.get("JIEKOU_API_KEY"):
        raise RuntimeError(
            "Missing JIEKOU_API_KEY in .env or config/accounts.local.json"
        )

    # Reject incompatible historical protocols before resolving assets or
    # opening a writer. This is read-only even for legacy run directories.
    requested_resume = str(getattr(args,"resume_run_dir","") or "")
    early_checkpoint = Path(requested_resume)/"episode_checkpoint.json" if requested_resume else None
    if early_checkpoint is not None and early_checkpoint.is_file():
        try:early = json.loads(early_checkpoint.read_text(encoding="utf-8"))
        except ValueError:
            if not (Path(requested_resume)/'checkpoint_commits').exists():raise
            early={}
        # Recover a corrupt current pointer only after RunIdentity/lock checks.
        if not early:early=None
        if early is not None:
            if early.get("baseline_protocol_version") != BASELINE_PROTOCOL_VERSION:
                raise ValueError("Checkpoint uses an older baseline protocol; start a new run")
            if early.get("input_policy") != replay_input_policy(args):
                raise ValueError("Replay input policy changed since checkpoint; start a new run")
            if early.get("planning_policy") != planning_policy(args):
                raise ValueError("Planning freshness policy changed since checkpoint; start a new run")

    template_profile_path = resolve_profile_template_path(args.profiles_dir,args.profile_name)
    from ..experiments.experiment_fingerprint import _method_source_hashes, _kb_hashes, _sequence_hashes, METHOD_VERSION
    selected_model,selected_fallback = select_model(env,args.model_role)
    identity_args = {k:v for k,v in vars(args).items() if k not in {"resume_run_dir","selection_config"}}
    identity_args["selection"] = asdict(selection)
    sequences = _sequence_hashes({"dataset":args.dataset,"summary_csv":args.summary_csv,
        "sequence_root":args.sequence_root,"limit":args.limit,"extra_args":identity_args})
    run_identity = {"version":"replay_run_identity_v1","method_version":METHOD_VERSION,
        "config_hash":semantic_hash(identity_args),"source_hash":semantic_hash(_method_source_hashes()),
        "summary_hash":artifact_sha256(args.summary_csv),"sequence_hash":semantic_hash(sequences),
        "adaptation_census_hash":{str(p):artifact_sha256(p) for p in census_candidates(args.summary_csv,args.dataset) if p.is_file()}
            if getattr(args,"profile_protocol_enabled",0) else {},
        "initial_profile_hash":artifact_sha256(template_profile_path),"knowledge_hash":semantic_hash(_kb_hashes(env)),
        "model":{"primary":selected_model,"fallback":None if action_output or is_dilu_method(baseline_variant) else selected_fallback,
                 "transport":env.get("LLM_TRANSPORT","openai_chat"),
                 "endpoint":endpoint_identity(env.get("ANTHROPIC_BASE_URL") if env.get("LLM_TRANSPORT")=="anthropic_messages" else env.get("JIEKOU_BASE_URL","https://api.jiekou.ai/openai")),
                 "tokens":int(env.get("LLM_MAX_COMPLETION_TOKENS","2048")),
                 "timeout":float(env.get("LLM_TIMEOUT_S","120")),"retries":int(env.get("LLM_MAX_RETRIES","1")),
                 "embedding_model":env.get("OLLAMA_EMBED_MODEL","nomic-embed-text"),
                 "embedding_endpoint":endpoint_identity(env.get("OLLAMA_BASE_URL","http://localhost:11434"))}}
    resume_run_dir = str(
        getattr(args, "resume_run_dir", "") or ""
    )
    run_identity['metric_version']=METRIC_VERSION
    run_identity['feedback_schedule_hash']=artifact_sha256(args.feedback_events_jsonl) if getattr(args,'feedback_events_jsonl','') else None
    run_identity['protocol_hash']=semantic_hash({'baseline_protocol_version':BASELINE_PROTOCOL_VERSION,'input_policy':replay_input_policy(args),'planning_policy':planning_policy(args)})
    with open(args.summary_csv,encoding='utf-8-sig',newline='') as stream:
        source_count=sum(1 for _ in csv.DictReader(stream))
    aggregation_identity=build_aggregation_identity(vars(args),run_identity,source_count=source_count)
    resuming = bool(resume_run_dir and (Path(resume_run_dir)/"run_identity.json").exists())
    logger = RunLogger(runs_root="runs",tag=f"{args.tag}_{args.profile_name}",run_dir=resume_run_dir or None,
                       mode="resume" if resuming else "create",identity=run_identity)
    if resuming:
        checkpoint_path = Path(resume_run_dir) / "episode_checkpoint.json"
        try:_prepare_resume_run_dir(resume_run_dir)
        except BaseException:logger.close();raise
        costs=logger.ledger.recover()
        if costs['unresolved_requests']:
            logger.close()
            raise ValueError('Unresolved requests require reconciliation; original evidence preserved')
        if checkpoint_path.exists():
            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            if checkpoint.get("baseline_protocol_version") != BASELINE_PROTOCOL_VERSION:
                raise ValueError("Checkpoint uses an older baseline protocol; start a new run")
            if checkpoint.get("input_policy") != replay_input_policy(args):
                raise ValueError("Replay input policy changed since checkpoint; start a new run")
            if checkpoint.get("planning_policy") != planning_policy(args):
                raise ValueError("Planning freshness policy changed since checkpoint; start a new run")
        _prepare_resume_run_dir(resume_run_dir)

    runtime_profile_path = os.path.join(logger.run_dir, "runtime_profile.json")
    cache_budget=RunCacheBudget(Path(logger.run_dir)/'private_cache_v1')
    initial_profile_copy_path = os.path.join(logger.run_dir, "initial_profile.json")
    final_profile_path = os.path.join(logger.run_dir, "final_profile.json")

    with open(template_profile_path, "r", encoding="utf-8") as f:
        init_profile = json.load(f)

    if not os.path.exists(initial_profile_copy_path):
        atomic_json(initial_profile_copy_path,init_profile)

    effective_driver_type = args.driver_type or init_profile.get("driver_type", "均衡")

    baseline_controller = None
    if is_llm_method(baseline_variant):
        service = build_service(
            env=env,
            template_profile_path=template_profile_path,
            runtime_profile_path=runtime_profile_path,
            model_role=args.model_role,
            use_trigger=bool(args.use_trigger),
            use_profile_learner=bool(args.use_profile_learner),
            use_retriever=bool(args.use_retriever),
            dataset=args.dataset,
            repeat_seed=int(getattr(args, "repeat_seed", 0) or 0),
            llm_cache_dir=str(cache_budget.root/'llm'),
            llm_cache_enabled=not bool(
                getattr(args, "disable_llm_cache", False)
            ),
            request_ledger=logger.ledger,
            cache_budget=cache_budget,
        )
        if is_dilu_method(baseline_variant):
            service.llm.fallback_model = None
            if dilu_memory is not None:
                dilu_memory.embedder = make_memory_embedder(
                    dilu_memory.embedding_spec, client=service.llm.client, env=env,
                )
            service = DiLuBaselineService(
                llm=service.llm, repo=service.repo,
                memory=dilu_memory,
                few_shot_num=int(getattr(args, "dilu_few_shot_num", 3)),
                variant=baseline_variant,
                reflection_enabled=baseline_variant == "dilu_style_memory",
                decision_interval_frames=int(getattr(args, "dilu_decision_interval_frames", 25)),
                frame_rate_hz=float(getattr(args, "dilu_frame_rate_hz", 25.0)),
            )
    else:
        service, baseline_controller = build_baseline_service(
            template_profile_path=template_profile_path,
            runtime_profile_path=runtime_profile_path,
            dataset=args.dataset,
            variant=baseline_variant,
            model_path=str(getattr(args, "baseline_model_path", "") or ""),
        )
    if action_output:
        service.action_output = True
        service.llm.fallback_model = None
    baseline_model_provenance = {}
    if getattr(baseline_controller, "model", None) is not None:
        if resume_run_dir and checkpoint_path.exists() and checkpoint.get("baseline_model_sha256") != baseline_controller.model.artifact_sha256:
            raise ValueError("Baseline model artifact changed since checkpoint; start a new run")
        training_metadata = baseline_controller.model.training_metadata
        baseline_model_provenance = {
            "artifact_sha256": baseline_controller.model.artifact_sha256,
            "label_sources": training_metadata.get("label_sources"),
            "validation_recording_ids_sha256": training_metadata.get("validation_recording_ids_sha256"),
            "path": baseline_controller.model.path,
            "training_split_id": training_metadata.get("split_id"),
            "training_recording_count": len(
                baseline_controller.model.training_recording_ids
            ),
            "training_recording_ids_sha256": training_metadata.get(
                "training_recording_ids_sha256"
            ),
            "train_csv_sha256": training_metadata.get("train_csv_sha256"),
        }
    service.llm.configure_budget(
        "reactive",
        max_attempts=int(
            getattr(args, "max_reactive_api_attempts", 0) or 0
        ),
        max_tokens=int(getattr(args, "max_reactive_tokens", 0) or 0),
    )
    service.llm.configure_budget(
        "planning",
        max_attempts=int(
            getattr(args, "max_planning_api_attempts", 0) or 0
        ),
        max_tokens=int(getattr(args, "max_planning_tokens", 0) or 0),
    )
    service.llm.configure_budget(
        "reflection",
        max_attempts=int(getattr(args, "max_reflection_api_attempts", 0) or 0),
        max_tokens=int(getattr(args, "max_reflection_tokens", 0) or 0),
    )

    service.cache_namespace={'user_id':getattr(args,'user_id','') or logger.run_id,
        'protocol':run_identity['protocol_hash'],'knowledge_hash':getattr(getattr(service,'retriever',None),'retrieval_fingerprint','')}
    logger.write_config({
        'cache_namespace':service.cache_namespace,'private_cache_root':str(cache_budget.root),
        'feedback_schedule_sha256':run_identity['feedback_schedule_hash'],
        "aggregation_identity":aggregation_identity,
        "metric_version":METRIC_VERSION,
        "run_id":logger.run_id,
        "run_identity":run_identity,
        "selection_config":asdict(selection),
        "comparison_assets": {"source_sha256": _method_source_hashes(), "kb_sha256": _kb_hashes(env),
                              "initial_profile_sha256": artifact_sha256(initial_profile_copy_path)},
        "input_policy": replay_input_policy(args),
        "planning_policy": planning_policy(args),
        "dataset": args.dataset,
        "mode": args.mode,
        "summary_csv": args.summary_csv,
        "sequence_root": args.sequence_root,
        "profile_name": args.profile_name,
        "profiles_dir": args.profiles_dir,
        "template_profile_path": template_profile_path,
        "runtime_profile_path": runtime_profile_path,
        "initial_profile_copy_path": initial_profile_copy_path,
        "driver_type": effective_driver_type,
        "feedback": args.feedback,
        "limit": args.limit,
        "model_role": args.model_role,
        "baseline_variant": baseline_variant,
        "baseline_protocol_version": BASELINE_PROTOCOL_VERSION,
        "max_reflection_api_attempts": int(getattr(args, "max_reflection_api_attempts", 0) or 0),
        "max_reflection_tokens": int(getattr(args, "max_reflection_tokens", 0) or 0),
        "baseline_model_path": str(
            getattr(args, "baseline_model_path", "") or ""
        ),
        "baseline_model_provenance": baseline_model_provenance,
        "experiment_fingerprint": getattr(args, "experiment_fingerprint", ""),
        "method_version": getattr(args, "method_version", ""),
        "repeat_seed": int(getattr(args, "repeat_seed", 0) or 0),
        "episode_order_seed": int(getattr(args, "episode_order_seed", 0) or 0),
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
        "cache": {
            "llm_cache_enabled": not bool(
                getattr(args, "disable_llm_cache", False)
            ),
            "llm_cache_dir": str(
                getattr(args, "llm_cache_dir", "") or ""
            ),
            "rag_cache_enabled": not bool(
                getattr(args, "disable_rag_cache", False)
            ),
            "rag_cache_dir": str(
                getattr(args, "rag_cache_dir", "") or ""
            ),
            "planning_cache_enabled": not bool(
                getattr(args, "disable_planning_cache", False)
            ),
            "planning_cache_dir": str(
                getattr(args, "planning_cache_dir", "") or ""
            ),
        },
        "ttc_threshold": getattr(args, "ttc_threshold", None),
        "distance_threshold": getattr(args, "distance_threshold", None),
        "drac_threshold": getattr(args, "drac_threshold", None),
        "history_window": args.history_window,
        "ablation": {
            "use_trigger": bool(args.use_trigger),
            "use_profile_learner": bool(args.use_profile_learner),
            "use_retriever": bool(args.use_retriever),
        },
        "baseline_protocol": {
            "action_output": action_output,
            "action_decision_interval_frames": int(getattr(args, "action_decision_interval_frames", 25)) if action_output else None,
            "variant": baseline_variant,
            "is_llm_method": is_llm_method(baseline_variant),
            "isolation_settings": baseline_protocol(baseline_variant),
            "dilu": service.protocol_metadata() if is_dilu_method(baseline_variant) else None,
        },
        "safety_metrics": {
            "version": "full_v1",
            "prediction_horizon_s": 5.0,
            "prediction_dt_s": 0.2,
            "risk_index": "UPRI_v1",
        },
        "env": {
            "JIEKOU_BASE_URL": env.get("JIEKOU_BASE_URL", "https://api.jiekou.ai/openai"),
            "PRIMARY_MODEL": env.get("PRIMARY_MODEL"),
            "FALLBACK_MODEL": env.get("FALLBACK_MODEL"),
            "CHEAP_MODEL": env.get("CHEAP_MODEL"),
            "OLLAMA_BASE_URL": env.get("OLLAMA_BASE_URL", "http://localhost:11434"),
            "OLLAMA_EMBED_MODEL": env.get("OLLAMA_EMBED_MODEL", "nomic-embed-text"),
            "KB_DIR": env.get("KB_DIR", "src/responsivegpt/data/kb"),
            "KB_DIR_EFFECTIVE": resolve_kb_dir(env.get("KB_DIR")) or "default_kb_docs",
            "LLM_TIMEOUT_S": env.get("LLM_TIMEOUT_S", "120"),
            "LLM_MAX_RETRIES": env.get("LLM_MAX_RETRIES", "1"),
            "LLM_MAX_COMPLETION_TOKENS": env.get("LLM_MAX_COMPLETION_TOKENS", "2048"),
            "LLM_TRANSPORT": env.get("LLM_TRANSPORT", "openai_chat"),
            "ANTHROPIC_BASE_URL": env.get("ANTHROPIC_BASE_URL", ""),
        },
        "llm_call_policy": {
            "policy": args.llm_policy,
            "stride": args.llm_stride,
            "risk_threshold": args.llm_risk_threshold,
            "max_stale_frames": getattr(args, "llm_max_stale_frames", None),
            "risk_delta_threshold": getattr(args, "llm_risk_delta_threshold", None),
            "reuse_last_decision": bool(args.reuse_last_decision),
        },
        "planning_thread": {
            "enabled": bool(args.use_planning_thread),
            "planning_peek": bool(getattr(args, "planning_peek", 1)),
            "interval": args.planning_interval,
            "min_gap": args.planning_min_gap,
            "risk_threshold": args.planning_risk_threshold,
            "time_horizon_s": args.planning_time_horizon_s,
            "max_history": args.planning_max_history,
            "quality_horizon": args.planning_quality_horizon,
        },
        "token_time_abstraction": {
            "reactive_thread": "frame-level bounded reasoning",
            "planning_thread": "low-frequency long-horizon reasoning",
            "planning_hint_injection": bool(args.use_planning_thread and getattr(args, "planning_peek", 1)),
            "stale_planning_protection": True,
        },
        "rag": {
            "rag_version": "rag_v1_grounded",
            "use_retriever": bool(args.use_retriever),
            "rag_mode": getattr(args, "rag_mode", "full"),
            "rag_budget": getattr(args, "rag_budget", "reactive"),
            "rag_top_k": getattr(args, "rag_top_k", 12),
            "require_grounded_decision": bool(getattr(args, "require_grounded_decision", 0)),
        },
        "trace": {
            "detail": bool(getattr(args, "trace_detail", True)),
        },
    })

    return {
        'cache_budget':cache_budget,
        "aggregation_identity":aggregation_identity,
        "env": env,
        "logger": logger,
        "service": service,
        "baseline_controller": baseline_controller,
        "baseline_variant": baseline_variant,
        "effective_driver_type": effective_driver_type,
        "runtime_profile_path": runtime_profile_path,
        "final_profile_path": final_profile_path,
        "template_profile_path": template_profile_path,
    }
