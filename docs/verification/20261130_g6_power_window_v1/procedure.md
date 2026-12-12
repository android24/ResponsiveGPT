# G6 prospective host observation, one hour

Scope: passive local diagnostics only. No caffeinate, cloud gateway, embedding, account settings, training, study execution, or new model authorization. Preserve the stopped slot, its missing 59 frames, and the outstanding planning reservation.

Command actually launched, once, from the worktree root:

```sh
/opt/anaconda3/bin/python -B scripts/g6_power_trace.py watch --seconds 3600 --out docs/verification/20261130_g6_power_window_v1/samples.jsonl
```

The existing observer is pinned to SHA-256 `e8b6873fef8b1cde4ba49e42efe584b44808bd7933d5013e82e418f9adeecaa8` by the previous host incident audit. No threshold or code changes. It samples immediately and once per scheduled second through second 3600. Preserve the first unsafe, unreadable or clock-gap stop, or an incomplete file if interrupted. No restart or merging windows.

For a clean sampled window, require an exit code of 0, the native terminal marker, 3,601 readable AC samples at or above 20%, and no gap violating the observer's two-second limit. A power-source change independently observed in system history is contrary evidence even if samples missed it. No historical log entry is not proof that no change occurred. Record sample times in Shanghai time, min/max charge, largest gap, and the raw file hash. The scope is this window only, not an assertion that AC was physically continuous or will remain available.

Before starting, both `python3 scripts/check_route_acceptance.py` and its `--before G6` check passed. G6 remains in progress; G7 remains out of scope regardless of the outcome. All raw files and the terminal report are local.

Actual terminal disposition: the original foreground session returned 2. These are the local verification commands (create-only outputs; do not overwrite existing evidence):

```sh
V=docs/verification/20261130_g6_power_window_v1
set -o pipefail
/usr/bin/pmset -g log | /opt/anaconda3/bin/python -B scripts/g6_power_trace.py history pmset --start '2026-11-30T07:34:48.603982+08:00' --end '2026-11-30T07:54:28.326522+08:00' --out "$V/pmset.json"
/usr/bin/pmset -g log | awk '$1=="2026-11-30" && $2>="07:47:20" && $2<="07:54:34" {e=""; if ($4=="Sleep" && /Entering Sleep state/) e=(/Maintenance Sleep/?"MAINTENANCE_SLEEP":"SLEEP"); if ($4=="DarkWake" && /DarkWake from/) e="DARK_WAKE"; if (e!="") {p=(/Using AC/?"AC":(/Using Batt/?"BATT":"UNREPORTED")); b=(/Charge: *100%?\)/?"100":"UNREPORTED"); print $1,$2,$3,e,p,b}}' > "$V/sleep-events.txt"
/opt/anaconda3/bin/python -B "$V/review.py" --terminal-exit-code 2
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_power_trace tests.test_g6_power_continuation.PowerProtectionTests
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

The short sleep-event extract does not report a scheduled wake request as an actual wake. The full set of parsed power readings is in pmset.json. An experimental batch, a second host window, or a change to macOS power settings was not part of this run.
