"""Create the successor of an unapproved draft with exactly the same predeclared unit."""
import json
from pathlib import Path
import shutil
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/"src"),str(ROOT)]
from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.interface.g6_cloud_development import gate
from responsivegpt.infrastructure.atomic_io import atomic_json

def main():
    parent=ROOT/"docs/plans/20261127_g6_r4_cloud_development_v1"
    path=parent/"development-plan.json"
    if contract.sha(path)!="f5efd341d7a62da9360c82e765398d492b7c327bcdc46cd9b4381cd8b8be2174":
        raise ValueError("Unexpected predecessor")
    if any((parent/n).exists() for n in ("authorization.json","batch-started.json","runs")):
        raise ValueError("Cannot refresh an authorized or started draft")
    original=contract.validate_plan(path,check_sources=False)
    out=ROOT/"docs/plans/20261127_g6_r4_cloud_development_v2"
    out.mkdir(exist_ok=False)
    for n in (original["targets"],original["split"],original["exposure_index"],"run-manifest.csv"):
        shutil.copyfile(parent/n,out/n)
    new=out/"development-plan.json"
    plan=dict(original,execution_path=str(new),source_sha256=contract.source_hashes())
    atomic_json(out/"prepare-gate.json",gate())
    atomic_json(new,plan)
    contract.validate_plan(new)
    auth=json.loads((parent/"authorization-request.json").read_bytes())
    atomic_json(out/"authorization-request.json",dict(auth,plan_sha256=contract.sha(new)))
    atomic_json(out/"predecessor.json",dict(previous_plan_sha256=contract.sha(path),reason="Isolate R4 constructor and restore exact legacy runner identity",
        changed_plan_fields=["execution_path","source_sha256"],same_slots=True,same_targets=True,same_split=True,
        first_draft_launched=False,prior_authorization=False))
    for member in out.iterdir():
        member.chmod(0o444)
    print(contract.sha(new))
if __name__=="__main__":
    main()
