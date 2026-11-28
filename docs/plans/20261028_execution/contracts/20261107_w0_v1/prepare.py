"""Start W0/G1 contract work without executing the business pipeline."""
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
EXECUTION = ROOT / "docs/plans/20261028_execution"
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def save(n, x): (HERE/n).write_text(json.dumps(x, ensure_ascii=False, indent=2)+"\n")
if (HERE/"input-provenance.json").exists(): raise RuntimeError("Use a new W0 version")
names = ["README.md","acceptance-registry.json","protocol-freeze.json","current-status.json","execution-log.md"]
for name in names:
    dest=HERE/"before"/name
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(EXECUTION/name,dest)
audit=ROOT/"docs/audits/20261107_independent_code_v1"
source=json.loads((audit/"source-snapshot.json").read_text())
assert all(sha(ROOT/p)==h for p,h in source.items())
gates=[]
for args,expected in [([],0),(["--before","G1"],0),(["--before","G2"],2)]:
    cmd=["python3","scripts/check_route_acceptance.py",*args]
    r=subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True)
    gates.append(dict(command=cmd,exit_code=r.returncode,stdout=r.stdout,stderr=r.stderr))
    assert r.returncode==expected
save("gates-before.json",gates)
save("input-provenance.json",dict(started_at=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
    authorization="User explicitly requested W0; contracts/schema/semantic checks/registration only; zero paid requests",
    input_hashes={str((EXECUTION/n).relative_to(ROOT)):sha(EXECUTION/n) for n in names},
    criteria_sha256=sha(EXECUTION/"acceptance-criteria.csv"),
    source_identity={"path":str((audit/"source-snapshot.json").relative_to(ROOT)),"sha256":sha(audit/"source-snapshot.json"),"unchanged_files":len(source)},
    prior_immutable_manifests={str(p.relative_to(ROOT)):sha(p) for p in [audit/"manifest.json",ROOT/"docs/plans/20261107_remediation_v1/manifest.json"]},
    python=sys.version,executable=sys.executable,
    environment={n:importlib.metadata.version(n) for n in ["jsonschema"]},
    optional_simulator_installed=False,simulator_note="gymnasium/highway_env absent; no installation attempted",
    git_head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()))
registry=json.loads((EXECUTION/"acceptance-registry.json").read_text())
registry["stages"][1]["status"]="IN_PROGRESS"
program=registry["remediation_programs"][-1]
program["status"]="IN_PROGRESS"
program.setdefault("work_packages",{})["W0"]={"status":"IN_PROGRESS","started_at":datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),"path":str(HERE.relative_to(ROOT))}
(EXECUTION/"acceptance-registry.json").write_text(json.dumps(registry,ensure_ascii=False,indent=2)+"\n")
print("W0 started; G1 prerequisites passed; business sources unchanged; no downstream work started")
