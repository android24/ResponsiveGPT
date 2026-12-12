# DEV-03 v2 复核

从仓库根目录运行。报告与复核器只向标准输出写 JSON；不创建研究槽位或改写原数据。使用仓库环境中的 CPython 3.12。

```sh
python3 scripts/check_route_acceptance.py --before G6
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/report_g6_frozen_preference.py write-context
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,unittest; from scripts.audit_g6_development_exposure import guard; sys.addaudithook(guard); unittest.main(module=None,verbosity=2)' tests.test_g6_qualified_report tests.test_g6_development_v2.FixedWindowTests tests.test_g6_staged.PhaseMetricTests tests.test_g6_development.G6MetricTests tests.test_g6_commit_permission_plan.FrozenPlanTests.test_equal_window_weight_and_sign_not_gated_by_performance tests.test_g6_commit_permission_plan.FrozenPlanTests.test_missing_not_zero_wrong_owner_or_nonfinite_invalid
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev03_qualified_report_v2/verify.py
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev03_qualified_report_v2/verify.py | diff - docs/verification/20261205_g6_dev03_qualified_report_v2/review.json
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/report_g6_frozen_preference.py write-context | diff - docs/verification/20261205_g6_dev03_qualified_report_v2/eight-slot-report.json
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev03_calibration_v1/check.py --require-pass
shasum -a 256 -c docs/verification/20261205_g6_dev03_qualified_report_v2/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

20 项禁网定向回归通过。旧版本的严格复核仍退出 2（两个封存反例）；最后的 G7 前置检查也预期退出 2（G6 未 PASS）。校准不需要任何实验运行授权。单槽用法：`python -B scripts/report_g6_frozen_preference.py slot runs/g6_write_context_dev_v1/s01`。
