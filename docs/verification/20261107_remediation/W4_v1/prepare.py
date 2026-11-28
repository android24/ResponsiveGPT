"""Record W4 baseline and invalidate shared-code evidence before implementation."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from zoneinfo import ZoneInfo

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def save(name,value):(HERE/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
assert not (HERE/'before.json').exists()
gates=[]
for args in ([],['--before','G3']):
 cmd=['python3','scripts/check_route_acceptance.py',*args]
 r=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True);assert r.returncode==0,r.stdout
 gates.append({'command':cmd,'exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
save('gates-before.json',gates)
paths=sorted([*ROOT.glob('src/**/*.py'),*ROOT.glob('tests/*.py'),*ROOT.glob('scripts/*.py')])
paths += [ROOT/p for p in ('README.md','src/responsivegpt/experiments/README.md',*[f'docs/plans/20261028_execution/{n}' for n in ('README.md','acceptance-registry.json','acceptance-criteria.csv','protocol-freeze.json','execution-log.md','current-status.json')])]
for p in paths:
 target=HERE/'before'/p.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
manifests=[ROOT/p for p in ('docs/audits/20261107_independent_code_v1/manifest.json','docs/plans/20261107_remediation_v1/manifest.json','docs/plans/20261028_execution/contracts/20261107_w0_v1/manifest.json',*[f'docs/verification/20261107_remediation/{n}/manifest.json' for n in ('W1_v1','W2_v1','W3_v1','G2_closure_v1')])]
for p in manifests:
 for name,wanted in json.loads(p.read_text())['files'].items():assert sha(p.parent/name)==wanted,(p,name)
save('before.json',{'started_at':NOW,'files':{str(p.relative_to(ROOT)):sha(p) for p in paths},'immutable_manifests':{str(p.relative_to(ROOT)):sha(p) for p in manifests}})
path=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';registry=json.loads(path.read_text())
reason='W4 changes shared service/profile/snapshot boundaries; preserve history and revalidate current source before restoring G2/G3 acceptance.'
g2=next(s for s in registry['stages'] if s['id']=='G2')
g2.setdefault('evidence_history',[]).extend(dict(r,invalidated_at=NOW,invalidation_reason=reason) for r in g2['evidence_records'])
g2['evidence_records']=[];g2['status']='IN_PROGRESS'
next(s for s in registry['stages'] if s['id']=='G3')['status']='IN_PROGRESS'
program=registry['remediation_programs'][-1]
program['evidence_history'].extend(dict(r,invalidated_at=NOW,invalidation_reason=reason) for r in program['evidence_records'])
for r in program['evidence_records']:program['finding_statuses'][r['issue_id']]='IN_PROGRESS'
program['evidence_records']=[];program['verified_finding_count']=0
program['work_packages']['W4']={'status':'IN_PROGRESS','started_at':NOW,'path':str(HERE.relative_to(ROOT))}
program['notes']='W4已在G2依赖PASS时进入；共享代码变更前失效G2及八项当前缺陷证据，旧证据只读保留，完成返验后恢复。'
path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print('W4 baseline retained; G2 and eight findings invalidated before shared source changes; no downstream acceptance')
