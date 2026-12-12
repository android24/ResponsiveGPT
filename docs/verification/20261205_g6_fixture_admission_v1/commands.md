# 实际命令（仓库根目录）

检查和复核可重复；准备与资格运行只执行过一次，不对已有目录重复执行。

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src:tests OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import unittest; from scripts.qualify_g6_presend_v2 import fixture_only; ctx=fixture_only(); ctx.__enter__(); unittest.main(module=None,verbosity=2)' tests.test_g6_five_arm_preflight tests.test_g6_five_arm_fairness tests.test_g6_presend_plan tests.test_g6_development.G6ControlTests tests.test_g6_development_v2.MatchedTimingTests tests.test_g6_development_v2.PatternBaselineTests tests.test_g6_staged.FreezeBoundaryTests tests.test_g6_staged.PhaseMetricTests
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'from scripts.qualify_g6_presend_v2 import fixture_only,native; ctx=fixture_only(); ctx.__enter__(); native.cli.main(["prepare-presend","--output-dir","runs/g6_public_fixture_admission_v1"])'
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/qualify_g6_presend_v2.py check --plan runs/g6_public_fixture_admission_v1/development-plan.json
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/qualify_g6_presend_v2.py qualify --plan runs/g6_public_fixture_admission_v1/development-plan.json
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_fixture_admission_v1/review.py
git apply --reverse --check docs/verification/20261205_g6_fixture_admission_v1/source-changes.patch
shasum -a 256 -c docs/verification/20261205_g6_fixture_admission_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

最后一条预期退出 2。只核对证据时，可将 review.py 的标准输出与 review.json 用 diff 比较；不需要调用模型。
