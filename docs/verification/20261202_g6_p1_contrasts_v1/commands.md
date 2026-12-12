# Reproducibility and scope

From the bound repository worktree. The protocol was written and hashed before
running any cell. It is a prospective fixture specification, not the G7 protocol.

```sh
V=docs/verification/20261202_g6_p1_contrasts_v1
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
shasum -a 256 docs/plans/20261202_g6_p1_contrasts_v1/protocol.json
# Historical create-only run; do not run again on this evidence path.
/opt/anaconda3/bin/python -B "$V/experiment.py"
/opt/anaconda3/bin/python -B "$V/review.py" --emit
/opt/anaconda3/bin/python -B "$V/seal.py"
```

To verify without executing cells, run `review.py` without flags, then
`test_contrasts.py -v` using the same interpreter. The seal captures the protocol,
analysis scripts, outputs and individual raw file hashes. No credentials loaded
by the fixture entry, outbound connections disabled in both parent and offline worker.
The four raw stores are local under `runs/g6_diag_20261202_p1_contrasts_v1/`.
All 229 method source hashes referenced by the sealed real-run plan were checked
before execution and independent review. Read-only outcome rows are also matched
to the complete exported trajectories. Evaluator-only targets reproduce signed
feedback in review; they are not method inputs. The original 0002 run and its
scientific denominator remain unchanged.
