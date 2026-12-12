# Known failure regression only

The only newly run job uses the CW1 gate, not R4. The historical baseline is
`runs/g6_diag_20261202_p1_contrasts_v1/env_slow_lead`. Only the input configuration,
evaluation initial conditions and simulator targets are passed to a fresh runner.
The write gate has the same sealed code and cache binding as the eight-job study.
The public and evaluation stores remain separated; no external account is used.

```sh
V=docs/verification/20261203_g6_cw1_known_fault_v1
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
shasum -a 256 docs/plans/20261203_g6_cw1_known_fault_v1/protocol.json
# Create-only historical commands, not a request to rerun.
/opt/anaconda3/bin/python -B "$V/regression.py" prepare
/opt/anaconda3/bin/python -B "$V/regression.py" execute
/opt/anaconda3/bin/python -B "$V/compare.py" --emit
/opt/anaconda3/bin/python -B "$V/seal.py"
```

Read-only verification: run `compare.py` without flags and `test_comparison.py -v`
with the same interpreter. The comparison checks both upstream manifests, prior
source hashes, the actual configuration and durable evidence. The original CW1
per-job verifier reads the new root without any change to the sealed file.
The exported trajectories provide a second reconstruction of both frozen scores.
Raw hashes exclude volatile shared-memory files and empty WALs only among SQLite
sidecars. A new or missing answer cannot be silently interpreted as confirmation.
