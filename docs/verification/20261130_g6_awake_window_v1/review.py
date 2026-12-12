"""Independent terminal review and sanitized macOS history, no model imports."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
RAW=HERE/"raw"
sys.path.insert(0,str(ROOT))
from scripts.g6_power_trace import PMSTAMP, history

prior=HERE.parent/"20261130_g6_power_window_v1"
if sha256((prior/"manifest.json").read_bytes()).hexdigest()!="9088278232dbe829894c7cf295cfe06903a49969a977ba781daa3e3915ff1383":
    raise ValueError("Previous review identity changed")
if sha256((prior/"review.py").read_bytes()).hexdigest()!=json.loads((prior/"manifest.json").read_bytes())["files"]["review.py"]:
    raise ValueError("Previous review source changed")
summarize=run_path(str(prior/"review.py"))["summarize"]


def read(name):
    return json.loads((RAW/name).read_bytes())


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def save(path, data):
    with path.open("x") as f:
        print(json.dumps(data,indent=2),file=f)


def system_history(start,end):
    wake=[]
    with subprocess.Popen(["/usr/bin/pmset","-g","log"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          text=True,errors="replace") as p:
        def lines():
            for line in p.stdout:
                kind=next((key for key,term in (("sleep","Entering Sleep state"),("dark_wake","DarkWake from"),
                                                 ("wake","Wake from")) if term in line),None)
                if kind:
                    stamp=PMSTAMP.match(line)
                    if stamp:
                        dt=datetime.strptime(stamp[1],"%Y-%m-%d %H:%M:%S %z")
                        if start<=dt<=end:
                            wake.append(dict(at=dt.isoformat(),type=kind))
                yield line
        info=history(lines(),"pmset",start,end)
        require(p.wait()==0,"Power history unavailable; don't claim a clean OS history")
    return dict(**info,sleep_lifecycle=wake)


def review(rows,exit_code,oslog):
    started,ended=read("started.json"),read("terminal.json")
    require(ended["exit_code"]==exit_code,"Process exit code disagrees with native result")
    base=summarize(rows,exit_code,oslog["records"])
    require(oslog["source"]=="pmset" and all(datetime.fromisoformat(oslog[k])==datetime.fromisoformat(base[k])
            for k in ("start","end")),"History does not refer to this sample window")
    require(rows[-1].get("result")==ended["result"],"Terminal records disagree")
    for name,h in started["source_sha256"].items():
        require(sha256((ROOT/name).read_bytes()).hexdigest()==h,"Source or prior evidence changed")
    guard=started["protection"]
    require(started["duration_s"]==3600 and started["cloud_calls"]==ended["model_calls"]==0
            and guard["initial_power"]["source"]=="AC Power"
            and guard["initial_power"]["battery_percent"]>=guard["initial_power"]["minimum_battery_percent"]==20,
            "Unbound start")
    require(guard["assertions"]==["PreventSystemSleep","PreventUserIdleSystemSleep"] and
            ended["guard_pid"]==guard["caffeinate_pid"],"Wrong sleep guard")
    checkpoint=read("guard-checkpoint.json")
    require(checkpoint["pid"]==guard["caffeinate_pid"] and checkpoint["assertions"]==guard["assertions"]
            and datetime.fromisoformat(base["start"])<=datetime.fromisoformat(checkpoint["at"])<=datetime.fromisoformat(base["end"]),
            "Intermediate OS assertion inventory is not from this guard/window")
    require(ended["verified_samples"]==sum(row.get("status")=="OK" for row in rows),"Guard coverage drift")
    passed=(base["result"]=="FULL_WINDOW_SAMPLED_AC" and not oslog["sleep_lifecycle"] and not ended["error"]
            and ended["guard_process_exited"] is True and ended["verified_samples"]==3601)
    return dict(**base,protected_window_pass=passed,guard_checks=ended["verified_samples"],
                guard_process_exited=ended["guard_process_exited"],guard_stop_detail=ended["error"],
                wall_span_s=(datetime.fromisoformat(base["end"])-datetime.fromisoformat(base["start"])).total_seconds(),
                confirmed_assertions=checkpoint,sleep_lifecycle=oslog["sleep_lifecycle"],
                model_calls=0,scientific_support="NOT_EVALUATED")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--collect",type=int,metavar="EXIT_CODE")
    p.add_argument("--verify",action="store_true")
    a=p.parse_args()
    rows=[json.loads(line) for line in (RAW/"samples.jsonl").read_bytes().splitlines()]
    info=summarize(rows)
    if a.collect is not None:
        log=system_history(*[datetime.fromisoformat(info[k]) for k in ("start","end")])
        data=review(rows,a.collect,log)
        save(RAW/"system-history.json",log)
        save(HERE/"review.json",data)
        print(json.dumps(data,indent=2))
    elif a.verify:
        data=json.loads((HERE/"review.json").read_bytes())
        require(data==review(rows,data["observer_exit_code"],read("system-history.json")),"Terminal review drift")
        print("Terminal result reproduces:",data["result"],"protected_window_pass:",data["protected_window_pass"])
    else:
        print(json.dumps(info))
