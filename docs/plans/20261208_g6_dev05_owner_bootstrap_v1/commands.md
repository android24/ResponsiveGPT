# Actual verification commands

```sh
env PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -m pytest -q -p no:cacheprovider --basetemp=/private/tmp/g6issuer.a8Wg7SC9/cases tests/test_g6_dev05_issuer_setup.py
env PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -m pytest -q -p no:cacheprovider --basetemp=/private/tmp/g6issuer.a8Wg7SC9/final tests/test_g6_dev05_issuer_setup.py
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m scripts.g6_dev05_issuer_setup status
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/plans/20261208_g6_dev05_issuer_handoff_v1/export.py
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
shasum -a 256 -c docs/plans/20261208_g6_dev05_owner_bootstrap_v1/SHA256SUMS
git diff --check
```

First 5 passed, final 6 passed. Counts overlap. The real read-only status check returned exit 1 (not installed); no system setup invocation or funding/dispatch occurred. Tests exercised public installation tools without sudo in a temporary folder, not a real root-owned install. The exporter compared existing bytes without generating a new plan.
