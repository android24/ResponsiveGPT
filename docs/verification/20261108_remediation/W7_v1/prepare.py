"""Start the original engineering closure work package, not G7 experiments."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,shutil,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3];W6=ROOT/'docs/verification/20261107_remediation/W6_v1'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
rp=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';registry=json.loads(rp.read_text());program=registry['remediation_programs'][-1]
assert all(program['work_packages'][f'W{i}']['status']=='VERIFIED' for i in range(1,7))
assert 'W7' not in program['work_packages']
assert sha(W6/'manifest.json')=='9d37efcd7208324cd190de44a86cc0a57c2d5e16c7090f34679a062297fa83ec'
plan=json.loads((ROOT/'docs/plans/20261107_remediation_v1/repair-plan.json').read_text())
assert next(p for p in plan['work_packages'] if p['id']=='W7')['gate']=='engineering_closure'
names=['README.md','src/responsivegpt/experiments/README.md',*[f'docs/plans/20261028_execution/{n}' for n in ['README.md','acceptance-registry.json','acceptance-criteria.csv','protocol-freeze.json','execution-log.md','current-status.json','integration-contract.md','simulator-contract.md']]]
files={}
for name in names:
    p=ROOT/name;dest=HERE/'before'/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,dest);files[name]=sha(p)
gates=[]
for script,args,want in [('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--before','G5'],0),('check_route_acceptance.py',['--before','G6'],2),('check_remediation_completion.py',['--require-all'],2)]:
    cmd=['python3','scripts/'+script,*args];r=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True);d=json.loads(r.stdout)
    assert r.returncode==want and not d['errors'];gates.append({'command':cmd,'exit_code':r.returncode,'expected_exit':want,'stdout':r.stdout,'stderr':r.stderr})
now=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
save(HERE/'before.json',{'time':now,'files':files,'W6_manifest_sha256':sha(W6/'manifest.json'),'scope':'Engineering closure audit only; no source/method/model/metric changes or formal experiment.'})
save(HERE/'gates-before.json',gates)
program['work_packages']['W7']={'status':'IN_PROGRESS','started_at':now,'path':str(HERE.relative_to(ROOT)),'notes':'原专项工程终验，依赖W1—W6；不是G7正式实验，不改变G5真实模型pilot HOLD。'}
save(rp,registry)
print({'W7':'IN_PROGRESS','prerequisites':'W1-W6 VERIFIED','G5':'HOLD','code_changes':0})
