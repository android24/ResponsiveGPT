import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(n,x):(HERE/n).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
if (HERE/'before.json').exists():raise RuntimeError('New evidence directory required')
gates=[]
for script,args,want in [('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--before','G2'],0),('check_route_acceptance.py',['--before','G3'],2),('check_remediation_completion.py',['--issues','F01,F15'],0)]:
 cmd=['python3','scripts/'+script,*args];r=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
 gates.append(dict(command=cmd,exit_code=r.returncode,stdout=r.stdout,stderr=r.stderr));assert r.returncode==want
save('gates-before.json',gates)
files=sorted([*ROOT.glob('src/**/*.py'),*ROOT.glob('tests/*.py'),*ROOT.glob('scripts/*.py')])
files += [ROOT/p for p in ['README.md','requirements.txt','src/responsivegpt/application/dilu_upstream_prompts.json','src/responsivegpt/experiments/README.md',*[f'docs/plans/20261028_execution/{n}' for n in ['README.md','acceptance-criteria.csv','acceptance-registry.json','protocol-freeze.json','current-status.json','execution-log.md']]]]
for p in files:
 q=HERE/'before'/p.relative_to(ROOT);q.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,q)
manifests=['docs/audits/20261107_independent_code_v1/manifest.json','docs/plans/20261107_remediation_v1/manifest.json','docs/plans/20261028_execution/contracts/20261107_w0_v1/manifest.json',*[f'docs/verification/20261107_remediation/W{n}_v1/manifest.json' for n in (1,2,3)]]
for name in manifests:
 p=ROOT/name
 for child,want in json.loads(p.read_text())['files'].items():assert sha(p.parent/child)==want,(name,child)
save('before.json',{'started_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'files':{str(p.relative_to(ROOT)):sha(p) for p in files},'immutable_manifests':{n:sha(ROOT/n) for n in manifests}})
p=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';r=json.loads(p.read_text());program=r['remediation_programs'][-1]
program['work_packages']['G2_closure']={'status':'IN_PROGRESS','path':str(HERE.relative_to(ROOT))}
for issue in ['F01','F10','F12','F13','F14','F15','F16','F17']:program['finding_statuses'][issue]='IN_PROGRESS'
old=program['evidence_records'];program['evidence_history'] += [dict(x,invalidation_reason='G2 closure changes shared runner/cache/clock/resource boundaries; reverify all eight findings against new source',invalidated_at=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()) for x in old if x['issue_id'] in ('F01','F10','F12','F13','F14','F15','F16','F17')]
program['evidence_records']=[x for x in old if x['issue_id'] not in ('F01','F10','F12','F13','F14','F15','F16','F17')];program['verified_finding_count']=0
program['notes']='G2收口进行中；八项当前VERIFIED证据因共享代码变更失效并存history，完成后重验。不得越级G3。'
p.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
print('G2 closure baseline saved; W3 immutable; all eight current findings invalidated pending revalidation')
