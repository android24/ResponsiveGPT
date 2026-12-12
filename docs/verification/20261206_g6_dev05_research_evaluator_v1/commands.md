# 验收命令（仓库根目录）

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m scripts.g6_dev05_research_evaluator --catalog | diff - docs/verification/20261206_g6_dev05_research_evaluator_v1/public-catalog.json
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider tests/test_g6_dev05_research_evaluator.py --tb=short
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider tests/test_g6_dev05_evaluator_owner.py tests/test_g6_dev05_bound_evaluation.py tests/test_g6_dev05_matched_entry.py tests/test_g6_dev05_native_routing_v2.py --tb=short
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_research_evaluator_v1/replay.py
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_prospective_admission_v1/review.py | diff - docs/verification/20261206_g6_dev05_prospective_admission_v1/decision.json
shasum -a 256 -c docs/verification/20261206_g6_dev05_research_evaluator_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

证据收集时，26 项新测试实际使用临时空目录：
```sh
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider tests/test_g6_dev05_research_evaluator.py --basetemp=/private/tmp/g6-owner-final.kuUbaP8h/pytest --tb=short
cp -R /private/tmp/g6-owner-final.kuUbaP8h/pytest/test_two_units_ten_owner_openi0/verification-evidence docs/verification/20261206_g6_dev05_research_evaluator_v1/raw
```
不要复用旧 pytest 目录或覆盖封存结果。重新验证可运行上方不带 --basetemp 的命令；新 run ID、PID 和测试公钥会变化。归档仅包含十个替代回执、准备好的请求示例和公钥；无 grant 文件、账本或私钥。旧准入复核结果逐字节不变。G7 门禁预期拒绝。
