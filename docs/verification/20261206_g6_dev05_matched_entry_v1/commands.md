# 复核命令

工作目录为仓库根目录。诊断没有放行或模型运行选项；正常退出表示审查完成，不表示试点获准。

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/check_g6_dev05_matched_entry.py
env PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.check_g6_dev05_native_admission import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -s -q -p no:logging -p no:faulthandler -p no:cacheprovider tests/test_g6_dev05_matched_entry.py tests/test_g6_dev05_native_routing_v2.py::test_all_bindings_and_cloud_config_refusals tests/test_g6_dev05_native_routing_v2.py::test_unknown_or_cross_wired_routes_fail tests/test_g6_dev05_native_routing_v2.py::test_legacy_role_and_runner_types --tb=short
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/check_g6_dev05_matched_entry.py | diff - docs/verification/20261206_g6_dev05_matched_entry_v1/matched-entry.json
shasum -a 256 -c docs/verification/20261206_g6_dev05_matched_entry_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

审查和所有测试在同一只读 guard 下运行。G7 最后一道门禁预期拒绝进入。
