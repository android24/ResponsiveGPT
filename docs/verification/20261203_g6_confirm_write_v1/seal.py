import json
import subprocess
import sys
from experiment import HERE, IDENTITY, PLAN, RAW, ROOT, sha

if __name__=="__main__":
    for name,args in (("review.py",[]),("test_gate.py",["-v"]),("test_review.py",["-v"])):
        subprocess.run([sys.executable,"-B",str(HERE/name),*args],cwd=ROOT,check=True)
    files={n:sha(HERE/n) for n in ("experiment.py","write_gate.py","test_gate.py","review.py","test_review.py",
                                     "review.json","README.md","commands.md","results.html","seal.py")}
    raw={str(p.relative_to(ROOT)):sha(p) for p in sorted(RAW.rglob("*")) if p.is_file()
         and not p.name.endswith("-shm") and not (p.name.endswith("-wal") and p.stat().st_size==0)
         and p.name!=".DS_Store"}
    with (HERE/"manifest.json").open("x") as f:
        print(json.dumps(dict(scope="G6 only; offline CW1; joint result inconclusive",files=files,raw=raw,
            inputs={str(p.relative_to(ROOT)):sha(p) for p in (IDENTITY,PLAN)},
            base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()),indent=2),file=f)
    print(sha(HERE/"manifest.json"),len(files),len(raw))
