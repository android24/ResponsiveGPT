from pathlib import Path
from datetime import datetime,timezone
import json,hashlib,shutil,subprocess
ROOT=Path.cwd();HERE=ROOT/'docs/verification/20261107_remediation/W6_v1'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
cmd=['python3','scripts/check_route_acceptance.py','--before','G5'];r=subprocess.run(cmd,capture_output=True,text=True)
(HERE/'gate-before.txt').write_text(r.stdout+r.stderr);assert r.returncode==0
paths=set(ROOT.glob('src/**/*.py'))|set(ROOT.glob('src/**/*.json'))|set(ROOT.glob('tests/*.py'))|set(ROOT.glob('scripts/*.py'))|{ROOT/'AGENTS.md',ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md'}|set(p for p in (ROOT/'docs/plans/20261028_execution').iterdir() if p.is_file())
files={}
for p in sorted(paths):
 dest=HERE/'before'/p.relative_to(ROOT);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,dest);files[str(p.relative_to(ROOT))]=sha(p)
old=json.loads((ROOT/'docs/verification/20261107_remediation/W4_v1/before.json').read_text())['immutable_manifests'];old['docs/verification/20261107_remediation/W4_v1/manifest.json']='50e2121eabf02badc1a3411be714354d427b51799e9adb3c639424c955ffb5d7';old['docs/verification/20261107_remediation/W5_v1/manifest.json']='cf00fc57450c4dd8732ca549f11b3fb967ae9dfd17a0321c2e8cc030a00e4aa8'
for name,want in old.items():assert sha(ROOT/name)==want,name
now=datetime.now(timezone.utc).isoformat();save(HERE/'before.json',{'time':now,'files':files,'immutable_manifests':old,'gate':{'command':cmd,'exit_code':0}})
p=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';reg=json.loads(p.read_text())
for s in reg['stages']:
 if s['id'] in ('G2','G3','G4'):
  s.setdefault('evidence_history',[]).append({'invalidated_at':now,'reason':'W6 changes shared primary inference/cost/session interfaces; prior identity preserved; revalidation required.','status':s['status'],'evidence_records':s['evidence_records']});s['evidence_records']=[];s['status']='IN_PROGRESS'
 if s['id']=='G5':s['status']='IN_PROGRESS'
prog=reg['remediation_programs'][-1];prog['evidence_history'].append({'invalidated_at':now,'reason':'W6 shared-code change; earlier closure remains historical until revalidation','evidence_records':prog['evidence_records']});prog['evidence_records']=[]
for statuses in (prog['finding_statuses'],prog['architecture_statuses']):
 for key,value in statuses.items():
  if value=='VERIFIED':statuses[key]='FIXED_PENDING_REVIEW'
prog['verified_finding_count']=0;prog['verified_architecture_controls']=0
prog['work_packages']['W6']={'status':'IN_PROGRESS','started_at':now,'path':str(HERE.relative_to(ROOT)),'notes':'Local offline execution/control/simulator/recovery work only; no paid inference or formal matrix authorization.'}
prog['notes']+='\nW6 in progress: shared PASS and finding evidence invalidated pending substantive revalidation; old snapshots remain read-only.'
save(p,reg);print({'baseline_files':len(files),'immutable_manifests':len(old),'gate':'PASS'})
