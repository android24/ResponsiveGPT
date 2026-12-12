import json
import subprocess
import sys
from regression import HERE, ID, PLAN, RAW, ROOT, sha

if __name__=="__main__":
    for name,args in (("compare.py",[]),("test_comparison.py",["-v"])):
        subprocess.run([sys.executable,"-B",str(HERE/name),*args],cwd=ROOT,check=True)
    files={n:sha(HERE/n) for n in ("regression.py","compare.py","test_comparison.py","comparison.json",
                                    "seal.py","README.md","commands.md","results.html")}
    raw={str(p.relative_to(ROOT)):sha(p) for p in sorted(RAW.rglob("*")) if p.is_file()
         and not p.name.endswith("-shm") and not (p.name.endswith("-wal") and p.stat().st_size==0)
         and p.name!=".DS_Store"}
    with (HERE/"manifest.json").open("x") as f:
        print(json.dumps(dict(scope="Selected known fault only; no independent N or G7",files=files,raw=raw,
            inputs={str(p.relative_to(ROOT)):sha(p) for p in (PLAN,ID)},
            base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()),indent=2),file=f)
    print(sha(HERE/"manifest.json"),len(files),len(raw))
