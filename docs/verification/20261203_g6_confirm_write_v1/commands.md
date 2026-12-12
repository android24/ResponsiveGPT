# CW1 offline development execution

The protocol and two execution source hashes were sealed prior to the first cell.
All eight jobs used the unmodified staged runner and native R4 qualification.
The intervention and simulated responder are enabled only by this candidate entry.
There is no new short-term controller. No caller supplied API credentials.

```sh
V=docs/verification/20261203_g6_confirm_write_v1
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
shasum -a 256 docs/plans/20261203_g6_confirm_write_v1/protocol.json
/opt/anaconda3/bin/python -B "$V/test_gate.py" -v
# Historical, create-only phases. Do not re-run against the sealed paths.
/opt/anaconda3/bin/python -B "$V/experiment.py" prepare
/opt/anaconda3/bin/python -B "$V/experiment.py" execute
/opt/anaconda3/bin/python -B "$V/review.py" --emit
/opt/anaconda3/bin/python -B "$V/seal.py"
```

Read-only repeat verification: run `review.py` with no arguments, and then
`test_gate.py -v` and `test_review.py -v` with the same interpreter.
Each raw store contains the baseline method binding plus a separate write-policy
receipt binding its actual arm to the locked candidate protocol and source.
The decision rule explicitly distinguishes failure, non-exposure, and pass.
