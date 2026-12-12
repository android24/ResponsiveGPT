# One guarded host window, not a model run

The user requested the proposed independent 60-minute local check with temporary G6 sleep protection. No credentials, network, model jobs, test-set edits, persistent power settings or study restarts. Prior observations and the interrupted 841-frame arm are not reused.

Prerequisites: the route checker and its `--before G6` check passed. A short setup probe acquired, checked and released the two native assertions before starting the actual window. The worktree's pinned observer and host guard are reused without modification. From the worktree root:

```sh
V=docs/verification/20261130_g6_awake_window_v1
/opt/anaconda3/bin/python -B "$V/run.py"
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_power_trace tests.test_g6_power_continuation.PowerProtectionTests
```

The launch is single-use and its raw directory is create-only. The window contains seconds 0 through 3600. Each OK power sample is also checked by the real `verify_awake` on the owned `hold_awake` process. Unreadable power, non-AC or charge below 20%, observer gap over two seconds, native protection failure or incomplete termination is not a pass. Do not merge data between windows or re-run to replace a stop.

At the end use `review.py --collect <actual process exit code>` once, then `review.py --verify` to replay using the retained data. The reviewer reuses the preceding sealed count/timeline validator and cross-checks the native guard count, release, and time-matched local pmset records. A contrary OS power or sleep record prevents a protected-window pass. No retained log entry is not a guarantee against unobservable transitions. Raw OS log text is neither printed nor retained.

Success is a host-readiness observation only: 3,601 qualifying samples, intact guard and no contrary evidence during this particular window. It is neither a guarantee of future uptime nor authorization for a paid run. No G6 criterion or scientific claim is promoted by this check.

The midway check ran `/usr/bin/pmset -g assertions`, selecting only the two named assertion types on lines matching `pid <started.json caffeinate_pid>(caffeinate)`. Only the matching names, PID, and timestamp were retained in raw/guard-checkpoint.json. No third-party assertion text was saved. The live session exited 0.

```sh
/opt/anaconda3/bin/python -B "$V/review.py" --collect 0
/opt/anaconda3/bin/python -B "$V/review.py" --verify
/opt/anaconda3/bin/python -B "$V/seal.py"
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

Only `--verify` is needed to replay the review. Leave the original raw files and create-only manifest intact.
