# Local investigation, no inference

The historical plan started at epoch 1795965616.4786172. The query window is its original duration, not a new execution deadline. The OS exports below were run on the same Mac. pmset records have second precision. The supervisor terminal estimate is the original wall start plus suspend-inclusive elapsed duration, not the exact check timestamp. Independent of future OS log retention, the sealed redacted inputs support rechecking the finding.

```sh
V=docs/verification/20261130_g6_power_stop_v1
A='2026-11-29T23:20:16.478617+08:00'
B='2026-11-30T00:20:16.478617+08:00'
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
```

Original extractions below; do not overwrite this directory. Pipe failures must not be interpreted as a clean host window.

```sh
set -o pipefail
/usr/bin/pmset -g log | /opt/anaconda3/bin/python -B scripts/g6_power_trace.py history pmset --start "$A" --end "$B" --out "$V/pmset.json"
/usr/bin/log show --style ndjson --start '2026-11-29 23:20:16' --end '2026-11-30 00:20:17' --info --predicate 'process == "powerd" AND category == "pmSettings" AND eventMessage CONTAINS[c] "power source"' | /opt/anaconda3/bin/python -B scripts/g6_power_trace.py history powerd --start "$A" --end "$B" --out "$V/powerd.json"
/usr/bin/log show --style ndjson --start '2026-11-29 23:20:16' --end '2026-11-30 00:20:17' --info --predicate 'process == "powerd" AND category == "pmSettings" AND eventMessage CONTAINS[c] "power source"' | jq -Rcs 'split("\n") | map(fromjson? | select(.timestamp and .category=="pmSettings") | {at:.timestamp, tokens:(.eventMessage | [scan("(?i)\\b(?:battery power|AC power|power source|AC|battery|from|to|old|new|configuration|profile|changed|change|set|setting|switched|switching|on|now|using|is|type|adapter|at|due)\\b|->|=>|[^[:space:][:alnum:]_]") | select(test("^[a-zA-Z]|^->$|^=>$|^[():=]$"))])})' > "$V/powerd-terms.json"
/opt/anaconda3/bin/python -B scripts/g6_power_trace.py watch --seconds 30 --out "$V/current-samples.jsonl"
```

The original powerd.json parser recognized a direct destination or directional pair only. The second extraction (powerd-v2.json) also accommodated quoting. Neither matched the real `power source change to` wording. The final parser and read-only review were tested against the stored whitelisted term sequences of the two settings messages and contemporaneous pmset observations. No raw unified-log message, device ID, process assertion name or secret is included.

Reproduce from the sanitized evidence without system-log permissions:

```sh
/opt/anaconda3/bin/python -B "$V/review.py"
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_power_trace tests.test_g6_power_continuation.PowerProtectionTests tests.test_g6_presend_pair
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

For a **new optional local observation** on the intended machine, choose a fresh output path and run `python3 scripts/g6_power_trace.py watch --seconds 3600 --out /tmp/g6-power-window-new.jsonl`. The file is create-only. It keeps the rejecting sample and stops on unsafe or unreadable power or a clock/observation gap. No terminal result means incomplete observation. Absence of a change in one-second samples is not a guarantee against subsecond transitions. This command does not start a model, acquire a wake lock, authorize a new study or resume a slot.
