"""Offline macOS power diagnostics. Does not authorize, run or resume an experiment."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import time


PMSTAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4})\s+")
PMSTATE = re.compile(r"\bUsing (AC|Batt(?:ery)?)\s*\(Charge:\s*(\d{1,3})%?\)", re.I)
POWER = r"(AC Power|Battery Power)"
SEP = r"""[\s:'"=]*"""
DESTINATION = re.compile(r"\bpower source(?:\s+change)?\s+to\b" + SEP + POWER + r"\b", re.I)
TRANSITION = re.compile(POWER + r"\b" + SEP + r"\bto\b" + SEP + POWER + r"\b", re.I)


def typed_source(value):
    return {"ac power":"AC","battery power":"BATT"}.get(value.lower(), "OTHER")


def history(lines, kind, start, end):
    """Keep only typed observations; never persist full system log lines."""
    if start.utcoffset() is None or end.utcoffset() is None or end <= start:
        raise ValueError("explicit zoned bounds required")
    records = []
    unmatched = 0
    for line in lines:
        if kind == "pmset":
            stamp, state = PMSTAMP.match(line), PMSTATE.search(line)
            if not stamp or not state:
                continue
            dt = datetime.strptime(stamp[1], "%Y-%m-%d %H:%M:%S %z")
            percent = int(state[2])
            if percent > 100:
                continue
            data = dict(source="AC" if state[1].lower()=="ac" else "BATT", battery_percent=percent)
        else:
            obj = json.loads(line)
            if not isinstance(obj, dict) or not obj.get("timestamp") or obj.get("category") != "pmSettings":
                continue
            if Path(obj.get("processImagePath","")).name != "powerd":
                continue
            dt = datetime.fromisoformat(obj["timestamp"])
            if dt.utcoffset() is None or not start<=dt<=end:
                continue
            msg = obj.get("eventMessage", "")
            dest, change = DESTINATION.search(msg), TRANSITION.search(msg)
            if not (dest or change) or (dest and change and dest[1].lower()!=change[2].lower()):
                unmatched += 1
                continue
            data = dict(source=typed_source(dest[1] if dest else change[2]))
            if change:
                data["previous_source"] = typed_source(change[1])
        if start <= dt <= end:
            records.append(dict(at=dt.isoformat(), **data))
    return dict(source=kind, start=start.isoformat(), end=end.isoformat(), unmatched_messages=unmatched,
                records=records, continuous_ac_proven=False)


def read_sample():
    try:
        text = subprocess.run(["/usr/bin/pmset","-g","batt"],capture_output=True,
                              text=True,timeout=3,check=True).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        return dict(status="UNVERIFIABLE", error=type(exc).__name__)
    return parse_sample(text)


def parse_sample(text):
    source = re.search(r"^Now drawing from '([^'\n]+)'",text)
    values = re.findall(r"^\s+-InternalBattery[^\n]*?\b(\d{1,3})%;",text,re.MULTILINE)
    if not source or len(values)!=1 or int(values[0])>100:
        return dict(status="UNVERIFIABLE")
    src, pct = typed_source(source[1]), int(values[0])
    return dict(status="OK" if src=="AC" and pct>=20 else "UNSAFE", source=src,battery_percent=pct)


def watch(seconds, write, *, read=read_sample, clock=time.time, monotonic=time.monotonic, sleep=time.sleep):
    """One-second sampling; report interruption or clock gaps rather than crediting unobserved time."""
    if not 1<=seconds<=3600:
        raise ValueError("duration must be 1..3600 seconds")
    first=monotonic()
    start=clock()
    last=start
    for i in range(seconds+1):
        sleep(max(0,first+i-monotonic()))
        sample_start=clock()
        sample=read()
        now=clock()
        elapsed=monotonic()-first
        write(dict(at=datetime.fromtimestamp(now,timezone.utc).isoformat(),elapsed_s=round(elapsed,3),**sample))
        if sample["status"]!="OK":
            return sample["status"]
        if (now-last>2 or now<last or now-sample_start>2 or abs(now-start-elapsed)>2
                or elapsed-i>2):
            return "OBSERVATION_GAP"
        last=now
    return "SAMPLED_AC_ONLY"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    h=sub.add_parser("history",help="Read pmset log or filtered powerd NDJSON from stdin")
    h.add_argument("kind",choices=["pmset","powerd"])
    h.add_argument("--start",required=True,type=datetime.fromisoformat)
    h.add_argument("--end",required=True,type=datetime.fromisoformat)
    w=sub.add_parser("watch",help="Passive local observation; no sleep assertion, cloud or G6 launch")
    w.add_argument("--seconds",type=int,required=True,choices=range(1,3601),metavar="1..3600")
    for p in (h,w):
        p.add_argument("--out",required=True,type=Path,help="New file only; existing evidence cannot be overwritten")
    args=parser.parse_args()
    if args.action=="history":
        result=history(sys.stdin,args.kind,args.start,args.end)
        with args.out.open("x") as f:
            print(json.dumps(result,indent=2), file=f)
        return 0
    with args.out.open("x") as f:
        def write(obj):
            print(json.dumps(obj),file=f,flush=True)
        result=watch(args.seconds,write)
        write(dict(result=result,requested_seconds=args.seconds,cloud_calls=0,continuous_ac_proven=False))
    return 0 if result=="SAMPLED_AC_ONLY" else 2


if __name__=="__main__":
    raise SystemExit(main())
