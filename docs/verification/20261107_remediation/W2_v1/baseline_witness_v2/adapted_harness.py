def runner(root, *, options=None, frames=None):
    root.mkdir()
    logger = RunLogger(run_dir=str(root))
    summary_csv = root / "events.csv"
    summary_csv.write_text("recordingId,minTTC\n0,1\n1,1\n2,1\n3,1\n")
    clip = root / "clip.csv"
    clip.write_text("synthetic clip placeholder; adapter is explicitly stubbed\n")
    template = root / "template.json"
    template.write_text(json.dumps(default_profile()))
    repo = JsonProfileRepository(str(template), str(root / "runtime_profile.json"))
    llm = JiekouChatModel(api_key="synthetic-not-a-key", base_url="http://audit.invalid", cache_enabled=False)
    llm.client.chat.completions.create = Mock(return_value=SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=6, completion_tokens=4, total_tokens=10),
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"risk_level":"low","is_potential_violation":false}'))]))
    svc = ResponsiveGPTService(NullRetriever(), llm, repo, NullTriggerManager(), NullProfileLearner())
    adapter = SimpleNamespace(iter_rows=lambda: iter([{"recordingId": i, "minTTC": "1"} for i in range(4)]),
                              row_metadata=lambda row: dict(row))
    sequence = SimpleNamespace(iter_scenes=lambda: iter(frames or [scene()]), validate_schema=lambda: None)
    args = SimpleNamespace(dataset="highd", mode="episode", summary_csv=str(summary_csv),
        profile_name="balanced", use_trigger=0, use_profile_learner=0, use_retriever=0,
        history_window=10, use_planning_thread=0, inspect_only=False, dry_run=False,
        limit=0, feedback="", ttc_threshold=3., distance_threshold=2., drac_threshold=8.,
        baseline_variant="responsivegpt_full", llm_policy="always", use_case_memory=0,
        rag_mode="none", use_budget_governor=0, disable_rag_cache=True, action_output=0,
        planning_time_horizon_s=3., planning_max_history=8)
    for key, value in (options or {}).items():
        setattr(args, key, value)
    logger.write_config({"synthetic_fixture": True, "dataset": args.dataset})
    ctx = dict(logger=logger, service=svc, effective_driver_type="balanced",
               template_profile_path=str(template), baseline_variant="responsivegpt_full")
    with patch("responsivegpt.interface.runner_core.build_event_adapter", return_value=adapter), \
            patch("responsivegpt.interface.runner_core.build_sequence_adapter", return_value=(sequence, str(clip), None)), \
            patch("responsivegpt.interface.runner_core.TriggerPlotter"):
        result = run_interaction_experiment(args, ctx)
    return result, args
