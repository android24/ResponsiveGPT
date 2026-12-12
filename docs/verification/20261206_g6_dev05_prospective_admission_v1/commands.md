# 复核入口与观察

在仓库根目录，以归档复核时刻为准，不读取 owner/hidden-targets.json、密钥、账户或正式池。

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/check_g6_dev05_matched_entry.py | diff - docs/verification/20261206_g6_dev05_matched_entry_v1/matched-entry.json
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.check_g6_dev05_native_admission import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -s -q -p no:logging -p no:faulthandler -p no:cacheprovider tests/test_g6_dev05_matched_entry.py tests/test_g6_dev05_native_routing_v2.py::test_all_bindings_and_cloud_config_refusals tests/test_g6_dev05_native_routing_v2.py::test_unknown_or_cross_wired_routes_fail tests/test_g6_dev05_native_routing_v2.py::test_legacy_role_and_runner_types --tb=short
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_prospective_admission_v1/review.py | diff - docs/verification/20261206_g6_dev05_prospective_admission_v1/decision.json
shasum -a 256 -c docs/verification/20261206_g6_dev05_prospective_admission_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

当前入口检查与旧的逐槽公开记录逐字节一致。39 项定向回归通过。review.py 对研究入口实际调用只允许预期的拒绝，并复核已归档签名、范围、首停、费用记录与剩余时间。重算历史结果不重新启动业务进程。初始及最终 G6 依赖通过；G7 因 G6 未 PASS 而拒绝。没有新角色签名、研究槽或付费调用。
