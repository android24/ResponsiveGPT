# ResponsiveGPT Experiment Utilities

This directory contains existing replay matrices, sampling, analysis, plotting,
and baseline utilities. It does not contain an accepted formal experiment for
the current preference-adaptation route.

## Current Execution Entry

Use the [staged execution plan](../../../docs/plans/20261028_execution/README.md).
As of 2026-11-08, G0-G5 are PASS. W6 real longitudinal execution, independent feedback and recovery are verified.
W7 closed all 17 findings and six architecture controls; current-source revalidation and two bounded gpt-5.2 pilot episodes are complete;
G6-G8 are not started and require their own gates.
Method design is frozen; the formal protocol remains unfrozen. The repaired
legacy replay identity is responsivegpt_replay_w4_v35 and does not implement
the frozen new preference method.

```bash
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
```

The current target is risk-constrained ego preference adaptation using public
data and controlled simulation feedback. Formal evaluation requires hidden
simulation targets and executed behavior, with feedback, state, and holdout
boundaries fixed before use.

The historical highD/inD/rounD matrices remain historical evidence. Replaying
their fixed-window, multi-agent clips cannot establish the consequences of
ResponsiveGPT actions or validate the new preference-learning mechanism.
All-three-dataset expansion and old-matrix reruns are not current prerequisites.

## Historical Operations

The previous manual is preserved byte-for-byte as
[experiments.original.md](../../../docs/reference/20261102_legacy_workflows/experiments.original.md).
It retains dataset paths, BSSE sampling, batch/episode commands, RAG/planning
ablations, profile ablations, and figure/table instructions for historical
reference. Its labels such as "main", "required", and "primary" describe the
old protocol and must not be interpreted as current acceptance or authorization.

See the [reference index](../../../docs/reference/20261102_legacy_workflows/README.md)
for the preserved root manual, NAS operation instructions, and result limits.

## Versioned Local Analysis

New metrics use responsivegpt_metrics_v2_clock_missingness and preserve missing,
invalid and censored observations with valid/total counts and explicit units.
Historical metrics stay legacy; replay diagnostics cannot establish new-method
or scientific eligibility. Source frame rate is explicit metadata or
--source_frame_rate_hz; no dataset-name rate is assumed.

aggregate_runs, aggregate_shards and weighted_estimator create a fresh local
analysis_outputs/*_metrics_v2_<id> directory by default. --output_dir must also
name a new directory. The input directory and historical derived tables remain
read-only. For shard aggregation, use the directory containing a newly produced
aggregate_summary.csv; raw run paths remain in that table. Missing required
identity or raw request latency is reported, never guessed from shard P95s.

Current builder caches are bounded and run-owned under private_cache_v1; explicit --user_id binds their private scope. Timed controlled feedback uses --feedback_events_jsonl and source time, requires disabled legacy learning/triggers, and provides temporal visibility only. See the G2 evidence for historical replay boundaries; current execution and recovery are described in simulator-contract.md and the W6/W7 evidence.

W4 inference no longer writes legacy profiles from risk, driver_type, raw strings or tuning. Typed updates use PreferenceSession/PreferenceCommitter and the new SQLite authority; old --use_profile_learner flags do not implement the new method. See docs/plans/20261028_execution/preference-contract.md for state capabilities and simulator-contract.md for integrated execution, independent feedback and recovery.

2026-11-08 named-backbone extension: config/cloud_backbones_v1 provides Claude Sonnet 5.5, Qwen3.8-27B and DeepSeek V4 Pro in the actual execution chain. The initial545 offline checks passed; Qwen/DeepSeek30-frame live integration checks pass, Claude is HOLD after an unknown planning request. See docs/verification/20261108_multimodel_integration_v1/README.md. This is not a formal cross-model comparison.

Current .env-driven entry: docs/configuration/cloud-backbones.md. CLAUDE_MODEL/PROFILE, QWEN_MODEL/PROFILE and DEEPSEEK_MODEL/PROFILE are consumed by prepare_cloud_pilot; changing a frozen model/profile is rejected. New552 regressions and three30-frame live rechecks pass; prior unknown stays unchanged. Evidence: docs/verification/20261108_env_flow_recheck_v1/README.md.
