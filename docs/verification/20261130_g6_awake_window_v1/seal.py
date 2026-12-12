"""Create the manifest once, only after independently reproducing the host review."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]


if __name__=="__main__":
    subprocess.run([sys.executable,"-B",str(HERE/"review.py"),"--verify"],check=True)
    log=(HERE/"regression.log").read_text()
    if "Ran 8 tests" not in log or not log.rstrip().endswith("OK"):
        raise ValueError("Missing host regression record")
    def digest(p):
        return sha256(p.read_bytes()).hexdigest()
    files={p.name:digest(p) for p in sorted(HERE.iterdir()) if p.is_file() and p.name!="manifest.json"}
    raw={str(p.relative_to(ROOT)):digest(p) for p in sorted((HERE/"raw").iterdir()) if p.is_file()}
    pins=json.loads((HERE/"raw/started.json").read_bytes())["source_sha256"]
    result=json.loads((HERE/"review.json").read_bytes())
    manifest=dict(scope="Single guarded hour on AC, local engineering observation only",files=files,raw=raw,
        inputs=pins,protected_window_pass=result["protected_window_pass"],model_calls=0,
        paid_execution_authorized=False,base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip())
    with (HERE/"manifest.json").open("x") as f:
        print(json.dumps(manifest,indent=2),file=f)
    print(digest(HERE/"manifest.json"),len(files),len(raw))
