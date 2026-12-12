# DEV-03 实际审计命令

从工程根目录运行；评分工具使用 Python 3.12.4。以下命令不启动 Agent，不开正式留出池，不向模型发请求。校准检查复用项目禁网及受保护路径访问钩子。两条仿真反例及方向校准为确定性的工程输入，不算独立开发或正式单位。

```sh
python3 scripts/check_route_acceptance.py --before G6
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev03_calibration_v1/check.py
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev03_calibration_v1/check.py --require-pass
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev03_calibration_v1/check.py | diff - docs/verification/20261205_g6_dev03_calibration_v1/review.json
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,unittest; from scripts.audit_g6_development_exposure import guard; sys.addaudithook(guard); unittest.main(module=None,verbosity=2)' tests.test_g6_development_v2.FixedWindowTests tests.test_g6_staged.PhaseMetricTests tests.test_g6_development.G6MetricTests tests.test_g6_commit_permission_plan.FrozenPlanTests.test_equal_window_weight_and_sign_not_gated_by_performance tests.test_g6_commit_permission_plan.FrozenPlanTests.test_missing_not_zero_wrong_owner_or_nonfinite_invalid
shasum -a 256 -c docs/verification/20261205_g6_dev03_calibration_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

审计模式退出 0 表示原始证据和手算核对成功，不是 DEV-03 PASS。严格模式退出 2，逐项列出本版本的两处缺口；修新版需要对其实际报告入口另作版本化验收，而非改写这里的历史归约器。G7 前置检查亦预期退出 2，因为 G6 尚未通过。未改评价公式、阈值、阶段划分或模型。
