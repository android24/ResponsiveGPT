"""Seal only a reproduced offline trace and passing diagnostic tests."""
import json
import subprocess
import sys
from audit import HERE, ROOT, LIVE_SHA, WINDOW_SHA, PLAN, digest

if __name__=="__main__":
    for name,args in (("audit.py",[]),("test_audit.py",["-v"])):
        subprocess.run([sys.executable,"-B",str(HERE/name),*args],cwd=ROOT,check=True)
    files={name:digest(HERE/name) for name in ("audit.py","test_audit.py","seal.py","feedback-trace.json","README.md","results.html")}
    rec=dict(scope="offline G6 P1 provenance, single unit; not G7",plan_sha256=PLAN,
             source_manifests=[LIVE_SHA,WINDOW_SHA],files=files,
             base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip())
    with (HERE/"manifest.json").open("x") as f: print(json.dumps(rec,indent=2),file=f)
    print(digest(HERE/"manifest.json"),len(files))
