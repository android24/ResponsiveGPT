"""Check the native stop against the original evidence, then seal once."""
import json
import subprocess
from review import HERE,ROOT,WATCH_SHA,digest,summarize


def main():
    history=json.loads((HERE/"pmset.json").read_bytes())
    report=json.loads((HERE/"review.json").read_bytes())
    rows=[json.loads(line) for line in (HERE/"samples.jsonl").read_bytes().splitlines()]
    replay=summarize(rows,2,history["records"])
    if (any(report[k]!=v for k,v in replay.items()) or replay["result"]!="OBSERVATION_GAP"
            or report["raw_sha256"]!=digest(HERE/"samples.jsonl")
            or report["history_sha256"]!=digest(HERE/"pmset.json") or report["observer_sha256"]!=WATCH_SHA):
        raise ValueError("Terminal stop evidence changed")
    inputs={"scripts/g6_power_trace.py":WATCH_SHA,
            "docs/verification/20261130_g6_power_stop_v1/manifest.json":
                "7d8c11fc747eb66fc974b94f157aa0ec97d89e32bdf03e273bd3933fd04dc866",
            "docs/verification/20261129_g6_presend_real_pair_live_v1/manifest.json":
                "157158d01b9799d7f3a2c28ebec0e4e2a5a491ae38f9bc93bdb6c4a24b6c1102"}
    if any(digest(ROOT/k)!=v for k,v in inputs.items()):
        raise ValueError("Prior evidence or observer identity changed")
    files={p.name:digest(p) for p in sorted(HERE.iterdir()) if p.is_file() and p.name!="manifest.json"}
    manifest=dict(scope="Passive prospective host window, interrupted by an observation gap, not a study",
                  base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
                  exit_code=2,model_calls=0,authorizes_model_calls=False,files=files,inputs=inputs)
    with (HERE/"manifest.json").open("x") as f:
        print(json.dumps(manifest,indent=2),file=f)
    print(digest(HERE/"manifest.json"),len(files))


if __name__=="__main__":
    main()
