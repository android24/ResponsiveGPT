import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(n,x):(HERE/n).write_text(json.dumps(x,ensure_ascii=False,indent=2)+"\n")
if (HERE/"before.json").exists():raise RuntimeError("new evidence version required")
files=sorted([*ROOT.glob("src/**/*.py"),*ROOT.glob("tests/*.py"),*ROOT.glob("scripts/*.py")])
controls=[ROOT/"docs/plans/20261028_execution"/n for n in ["acceptance-registry.json","execution-log.md","README.md","current-status.json","protocol-freeze.json","acceptance-criteria.csv"]]
for p in [*files,*controls]:
    q=HERE/"before"/p.relative_to(ROOT);q.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,q)
save("before.json",{"started_at":datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
    "files":{str(p.relative_to(ROOT)):sha(p) for p in [*files,*controls]},
    "immutable_manifests":{str(p.relative_to(ROOT)):sha(p) for p in [ROOT/"docs/audits/20261107_independent_code_v1/manifest.json",ROOT/"docs/plans/20261107_remediation_v1/manifest.json",ROOT/"docs/plans/20261028_execution/contracts/20261107_w0_v1/manifest.json"]}})
gates=[]
for args,want in [([],0),(["--before","G2"],0),(["--before","G3"],2)]:
    cmd=["python3","scripts/check_route_acceptance.py",*args];r=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
    gates.append(dict(command=cmd,exit_code=r.returncode,stdout=r.stdout,stderr=r.stderr));assert r.returncode==want
save("gates-before.json",gates)
p=controls[0];registry=json.loads(p.read_text());registry["stages"][2]["status"]="IN_PROGRESS"
program=registry["remediation_programs"][-1];program.setdefault("work_packages",{})["W1"]={"status":"IN_PROGRESS","path":str(HERE.relative_to(ROOT))}
for n in ["F01","F08","F15"]:program["finding_statuses"][n]="IN_PROGRESS"
p.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+"\n")
print("W1 prerequisites verified; baseline copied; G2 IN_PROGRESS, no stage promoted")
