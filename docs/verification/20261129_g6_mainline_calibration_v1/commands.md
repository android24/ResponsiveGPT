# G6 mainline calibration v1: replay and review

Working tree base: `0c590227c9194e7ee9d617b16a1ff56c10349e6e`; exact analysis, test and review code hashes are in the manifest. Existing development inputs only. No external model, holdout members, runner, retry, new feedback or protocol mutation. No new outcome data. The R4 archive is read-only; only its digest-checked original candidate review is read there. All other analysis inputs and digests are in calibration.json.

Commands run from the repository root (output paths must not already exist):

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -m unittest -v test_g6_mainline_calibration
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python scripts/audit_g6_mainline_calibration.py --archive '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT' --output docs/verification/20261129_g6_mainline_calibration_v1/calibration.json
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python docs/verification/20261129_g6_mainline_calibration_v1/verify.py docs/verification/20261129_g6_mainline_calibration_v1/calibration.json docs/verification/20261129_g6_mainline_calibration_v1/design-check.json
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python scripts/audit_g6_mainline_calibration.py --archive '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT' --output /private/tmp/responsivegpt-g6-20261129-calibration-1507.json
cmp docs/verification/20261129_g6_mainline_calibration_v1/calibration.json /private/tmp/responsivegpt-g6-20261129-calibration-1507.json
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

Review: four focused tests pass. Replay byte-identical. The independent check reconstructs censored widths by summing arm widths, inverts the SD condition with the chi-square CDF, and checks the safety boundary using the binomial survival function. Scenarios condition on historical complete pairs and do not establish IID sampling, a rule for exclusions, a prospective R4 variance, or a formal N. The check before G7 must refuse entry.
