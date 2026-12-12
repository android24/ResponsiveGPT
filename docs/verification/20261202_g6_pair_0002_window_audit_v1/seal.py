"""Create the offline bundle once after the checks pass."""
import json
import subprocess
import sys
from audit import HERE, ROOT, PARENT, PLAN, digest


if __name__ == "__main__":
    for name, args in (("audit.py", []), ("test_audit.py", ["-v"])):
        subprocess.run([sys.executable, "-B", str(HERE/name), *args], cwd=ROOT, check=True)
    files = {name:digest(HERE/name) for name in
             ("audit.py","test_audit.py","seal.py","analysis.json","controls.csv","README.md","results.html")}
    manifest = dict(scope="offline G6 diagnostic only; no stage promotion", plan_sha256=PLAN,
                    parent_manifest_sha256=PARENT, files=files,
                    base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip())
    with (HERE/"manifest.json").open("x") as f:
        print(json.dumps(manifest,indent=2),file=f)
    print(digest(HERE/"manifest.json"), len(files))
