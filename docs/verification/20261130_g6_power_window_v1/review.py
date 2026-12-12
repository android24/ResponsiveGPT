"""Review one bounded host observation without opening a model or an execution runner."""
import argparse
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TZ = ZoneInfo("Asia/Shanghai")
WATCH_SHA = "e8b6873fef8b1cde4ba49e42efe584b44808bd7933d5013e82e418f9adeecaa8"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def summarize(rows, exit_code=None, events=()):
    summary = rows[-1] if rows and "result" in rows[-1] else None
    samples = rows[:-1] if summary else rows
    if not samples:
        raise ValueError("No power samples")
    times = [datetime.fromisoformat(r["at"]) for r in samples]
    if any(t.utcoffset() is None for t in times):
        raise ValueError("Unzoned observation")
    elapsed = [r["elapsed_s"] for r in samples]
    if not all(math.isfinite(t) for t in elapsed):
        raise ValueError("Invalid elapsed time")
    gaps = [(b-a).total_seconds() for a,b in zip(times,times[1:])]
    charges = [r["battery_percent"] for r in samples if "battery_percent" in r]
    all_safe = all(r["status"]=="OK" and r.get("source")=="AC" and
                   type(r.get("battery_percent")) is int and 20<=r["battery_percent"]<=100 for r in samples)
    timeline_ok = (all(0<=g<=2 for g in gaps) and all(b>=a for a,b in zip(elapsed,elapsed[1:]))
                   and all(-0.001<=t-i<=2.001 for i,t in enumerate(elapsed)))
    clean = (summary == dict(result="SAMPLED_AC_ONLY",requested_seconds=3600,cloud_calls=0,continuous_ac_proven=False)
             and exit_code==0 and len(samples)==3601 and elapsed[-1]>=3599.999 and all_safe and timeline_ok)
    contrary = [e for e in events if e["source"]!="AC" or
                (e.get("battery_percent") is not None and e["battery_percent"]<20)]
    if exit_code is None:
        result = "MONITORING" if not summary else "TERMINAL_MARKER_SEEN"
    elif contrary:
        result = "CONTRARY_OS_OBSERVATION"
    elif clean:
        result = "FULL_WINDOW_SAMPLED_AC"
    elif summary and summary["result"] in ("UNSAFE","UNVERIFIABLE","OBSERVATION_GAP") and exit_code==2:
        result = summary["result"]
    else:
        result = "INCOMPLETE_OR_INCONSISTENT"
    return dict(result=result,observer_exit_code=exit_code,observer_terminal=summary,
                start=times[0].astimezone(TZ).isoformat(),end=times[-1].astimezone(TZ).isoformat(),
                samples=len(samples),last_elapsed_s=elapsed[-1],expected_clean_samples=3601,
                source_counts=dict(Counter(r.get("source","UNREADABLE") for r in samples)),
                charge_range=[min(charges),max(charges)] if charges else None,
                maximum_gap_s=max(gaps,default=None),last_sample=samples[-1],
                pmset_observations=len(events),contrary_pmset_observations=contrary,
                future_power_guaranteed=False,continuous_ac_proven=False,paid_execution_authorized=False)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--terminal-exit-code",type=int)
    args=parser.parse_args()
    raw=HERE/"samples.jsonl"
    rows=[json.loads(line) for line in raw.read_bytes().splitlines()]
    if args.terminal_exit_code is None:
        print(json.dumps(summarize(rows)))
        return
    if digest(ROOT/"scripts/g6_power_trace.py")!=WATCH_SHA:
        raise ValueError("Observer changed")
    trace=json.loads((HERE/"pmset.json").read_bytes())
    data=summarize(rows,args.terminal_exit_code,trace["records"])
    if (trace["source"]!="pmset" or
            any(datetime.fromisoformat(trace[k])!=datetime.fromisoformat(data[k]) for k in ("start","end"))):
        raise ValueError("OS observation window does not match the sample timestamps")
    data.update(raw_sha256=digest(raw),observer_sha256=WATCH_SHA,history_sha256=digest(HERE/"pmset.json"),
                model_calls=0,official_study=False)
    with (HERE/"review.json").open("x") as f:
        print(json.dumps(data,indent=2),file=f)
    print(json.dumps(data,indent=2))


if __name__=="__main__":
    main()
