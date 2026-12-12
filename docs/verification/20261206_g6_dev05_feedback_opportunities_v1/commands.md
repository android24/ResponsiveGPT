# 复核命令

仓库根执行。脚本只接收已封存的公开五臂归档与矩阵（固定 SHA-256），只在临时目录解包白名单成员并以只读不可变模式查询 SQLite。运行期 guard 禁止外部通信与访问隐藏目标。没有恢复或重跑任何实验。

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
shasum -a 256 -c docs/verification/20261206_g6_dev05_five_arm_export_v1/SHA256SUMS
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/audit_g6_dev05_feedback_opportunities.py | diff - docs/verification/20261206_g6_dev05_feedback_opportunities_v1/audit.json
jq -r '(["arm","ordinal","start_frame","observed_s","arrival_s","dimension","direction","risk_at_decision","infeasible_frames_in_15","profile_at_start","ingest_reason","dispatch","slow_eligibility","evidence_count","context_count","task_delta","task_result","first_effective_frame","status_at_freeze","consumed_version"]|@tsv), (.arms[] as $a | $a.rows | to_entries[] | .value as $r | [$a.arm,(.key+1),$r.start_frame,$r.observed_s,$r.arrival_s,$r.dimension,$r.direction,$r.risk_at_decision,($r.infeasible_window_frames|join(",")),$r.start_profile_version,$r.ingest_reason,$r.dispatch,$r.task.eligibility,(if $r.task then ($r.task.evidence_ids|length) else null end),(if $r.task then ($r.task.contexts|length) else null end),$r.task.delta,$r.task.result,$r.task.first_effective_frame,$r.final_status,$r.consumed_version] | @tsv)' docs/verification/20261206_g6_dev05_feedback_opportunities_v1/audit.json | diff - docs/verification/20261206_g6_dev05_feedback_opportunities_v1/opportunities.tsv
env PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider tests/test_g6_dev05_feedback_opportunities.py tests/test_g6_disclosed_five_arm.py::test_stopped_partial_keeps_windows_without_promoting_contrast tests/test_g6_disclosed_five_arm.py::test_pattern_match_is_not_a_changed_action --tb=short
shasum -a 256 -c docs/verification/20261206_g6_dev05_feedback_opportunities_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

11 项定向检查通过。包含 40 条记录的归档核验、同钟不同反馈、暂缓后消费、窗口不可行与起点低风险并存、归一化损失核对，以及拒绝未来/重复证据、交叉快照、时钟漂移、响应漂移、存储哈希不符。G7 门禁应拒绝。
