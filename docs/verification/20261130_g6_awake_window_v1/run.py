"""One create-only host observation. No model, credentials, or experimental runner."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT/"src"),str(ROOT)]
from responsivegpt.application.g6_host_runtime import hold_awake, verify_awake
from responsivegpt.infrastructure.request_ledger import RequestUnresolved
from scripts.g6_power_trace import read_sample, watch

DURATION = 3600
PINS = {"scripts/g6_power_trace.py":"e8b6873fef8b1cde4ba49e42efe584b44808bd7933d5013e82e418f9adeecaa8",
        "src/responsivegpt/application/g6_host_runtime.py":"82e5104ce338347138666e6bcb09579b703c06021daf2eacb244501b468038e0",
        "docs/verification/20261130_g6_power_window_v1/manifest.json":"9088278232dbe829894c7cf295cfe06903a49969a977ba781daa3e3915ff1383"}


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    with path.open("x") as f:
        print(json.dumps(data,indent=2),file=f)


def main():
    for rel, digest in PINS.items():
        if sha256((ROOT/rel).read_bytes()).hexdigest()!=digest:
            raise ValueError("Source or prior evidence changed: "+rel)
    folder=HERE/"raw"
    folder.mkdir()
    checks=0
    pid=None
    result="HOST_GUARD_STOP"
    detail=None
    try:
        with hold_awake() as guard:
            pid=guard["caffeinate_pid"]
            save(folder/"started.json",dict(at=now(),protection=guard,duration_s=DURATION,source_sha256=PINS,
                                            command="caffeinate -i -s -w <observer-pid>",cloud_calls=0))
            with (folder/"samples.jsonl").open("x") as out:
                def write(row):
                    print(json.dumps(row),file=out,flush=True)
                def guarded_read():
                    nonlocal checks
                    sample=read_sample()
                    if sample["status"]=="OK":
                        verify_awake(guard)
                        checks+=1
                    return sample
                try:
                    result=watch(DURATION,write,read=guarded_read)
                except (RequestUnresolved,PermissionError) as exc:
                    detail=str(exc)
                write(dict(result=result,requested_seconds=DURATION,cloud_calls=0,continuous_ac_proven=False))
    except (RequestUnresolved,PermissionError) as exc:
        detail=str(exc)
    released=False
    if pid is not None:
        try:
            os.kill(pid,0)
        except ProcessLookupError:
            released=True
    ok=(result=="SAMPLED_AC_ONLY" and detail is None and released and checks==DURATION+1)
    terminal=dict(at=now(),result=result,error=detail,verified_samples=checks,guard_pid=pid,
                  guard_process_exited=released,exit_code=0 if ok else 2,model_calls=0)
    save(folder/"terminal.json",terminal)
    print(json.dumps(terminal),flush=True)
    return terminal["exit_code"]


if __name__=="__main__":
    raise SystemExit(main())
