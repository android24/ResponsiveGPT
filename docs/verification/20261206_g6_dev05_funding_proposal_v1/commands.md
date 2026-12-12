# Actual checks (from repository root)

```sh
python3 scripts/check_route_acceptance.py --before G6
python3 -I -B docs/verification/20261206_g6_dev05_funding_proposal_v1/review.py
python3 -I -B docs/verification/20261206_g6_dev05_funding_proposal_v1/review.py | diff - docs/verification/20261206_g6_dev05_funding_proposal_v1/proposal.json
python3 -I -B docs/verification/20261206_g6_dev05_funding_proposal_v1/review.py --run
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); from responsivegpt.application.g6_cloud_contract import validate_plan
try: validate_plan("docs/verification/20261206_g6_dev05_funding_proposal_v1/proposal.json")
except PermissionError as e:
    if str(e) != "A versioned development-only draft is required": raise
    print("PASS: native reader refused budget proposal before slot or target access")
else: raise SystemExit("FAIL: budget proposal accepted as plan")'
shasum -a 256 -c docs/verification/20261206_g6_dev05_funding_proposal_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

The fixed offline calculator was run twice and compared to proposal.json byte for byte. The --run probe must refuse (exit 1). The native reader refusal is intentional, not a validation pass for dispatch. G7 must refuse (exit 2). Price review used only public model documentation, not an SDK or account/billing endpoint. No live price binding, account lookup, protected target access, runner, or monetary book was used.
