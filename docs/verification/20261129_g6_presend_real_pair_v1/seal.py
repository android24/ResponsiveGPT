"""Seal the unstarted admission once; never refresh a historical manifest."""
import json
import subprocess
from pathlib import Path
from audit import ROOT, pair, c

folder=Path(__file__).resolve().parent
plan_folder=(ROOT/pair.DEST).parent
report=json.loads((folder/"admission-review.json").read_bytes())
assert report["plan_sha256"]==c.sha(ROOT/pair.DEST)
assert not any((plan_folder/k).exists() for k in report["launch_artifacts"])
assert "Ran 83 tests" in (folder/"regression-final.log").read_text()
assert (folder/"regression-final.log").read_text().rstrip().endswith("OK")
files=["README.md","commands.md","audit.py","seal.py","admission-review.json","native-check.json",
       "regression.log","regression-final.log","results.html"]
inputs=[pair.DESIGN,pair.INTEGRATION,pair.OFFLINE,pair.second.DISPATCH_DEST,pair.second.RATES,
        Path(pair.fixture.POLICY),Path(pair.fixture.ADAPTER),Path("tests/test_g6_presend_pair.py"),
        *map(Path,report["historical_terminal"])]
raw=["development-plan.json","development-split.json","exposure-index.json","evaluation-inputs.json",
     "authorization-request.json","run-manifest.csv"]
record=dict(scope="Independent two-arm technical draft only; no receipt, inference or G7.",plan_sha256=report["plan_sha256"],
    base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
    files={k:c.sha(folder/k) for k in files},inputs={str(k):c.sha(ROOT/k) for k in inputs},
    raw={str((plan_folder/k).relative_to(ROOT)):c.sha(plan_folder/k) for k in raw})
with (folder/"manifest.json").open("x") as f:
    json.dump(record,f,indent=2)
    f.write("\n")
