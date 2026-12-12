import json
import subprocess
import sys
from experiment import HERE, P, PIN, RAW, ROOT, sha

if __name__=="__main__":
    for script,args in (("review.py",[]),("test_contrasts.py",["-v"])):
        subprocess.run([sys.executable,"-B",str(HERE/script),*args],cwd=ROOT,check=True)
    files={n:sha(HERE/n) for n in ("experiment.py","review.py","test_contrasts.py","seal.py","contrast-review.json",
                                     "README.md","commands.md","results.html")}
    raw={str(p.relative_to(ROOT)):sha(p) for p in sorted(RAW.rglob("*")) if p.is_file()
         and not p.name.endswith("-shm") and not (p.name.endswith("-wal") and p.stat().st_size==0)
         and p.name!=".DS_Store"}
    with (HERE/"manifest.json").open("x") as f:
        print(json.dumps(dict(scope="G6 deterministic synthetic controls only; no G7",files=files,raw=raw,
            protocol={"path":str(P.relative_to(ROOT)),"sha256":PIN},
            base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()),indent=2),file=f)
    print(sha(HERE/"manifest.json"),len(files),len(raw))
