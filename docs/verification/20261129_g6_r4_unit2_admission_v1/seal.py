"""Seal the offline review, both bridge attempts, and the exact pending native plan."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess

here=Path(__file__).resolve().parent
root=here.parents[2]
def digest(p):
    return sha256(p.read_bytes()).hexdigest()
def members(folder):
    return {str(p.relative_to(folder)):digest(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name not in (".DS_Store","manifest.json") and "__pycache__" not in p.parts}
plan=root/"docs/plans/20261129_g6_r4_unit2_admission_v1"
runs=root/"runs/g6_r4_unit2_admission_v1"
implementation=["src/responsivegpt/application/g6_cloud_contract.py","src/responsivegpt/interface/g6_cloud_development.py",
                "src/responsivegpt/application/g6_r4_second_unit.py","tests/test_g6_r4_unit2_admission.py"]
m=dict(scope="Offline second-unit admission; account clearance not established. No dispatch.",
       base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip(), files=members(here),
       implementation={k:digest(root/k) for k in implementation},
       native_plan={str(plan.relative_to(root)/k):v for k,v in members(plan).items()},
       raw={str(runs.relative_to(root)/k):v for k,v in members(runs).items()})
with (here/"manifest.json").open("x") as out:
    json.dump(m,out,indent=2)
    out.write("\n")
