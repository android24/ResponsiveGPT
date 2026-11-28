from pathlib import Path
import json,hashlib,shutil,subprocess,datetime
root=Path.cwd(); out=root/'docs/verification/20261107_remediation/W5_v1'
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v): p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
paths=sorted(set(list(root.glob('src/**/*.py'))+list(root.glob('src/**/*.json'))+list(root.glob('tests/*'))+list(root.glob('scripts/*.py'))+[root/'AGENTS.md']+[p for p in (root/'docs/plans/20261028_execution').iterdir() if p.is_file()]))
files={}
for p in paths:
 if not p.is_file():continue
 rel=p.relative_to(root); target=out/'before'/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target);files[str(rel)]=sha(p)
save(out/'before-source.json',files)
cmd=['python3','scripts/check_route_acceptance.py','--before','G4']
p=subprocess.run(cmd,capture_output=True,text=True);(out/'gate-before.txt').write_text(p.stdout+p.stderr)
save(out/'start.json',{'time':datetime.datetime.now(datetime.timezone.utc).isoformat(),'command':cmd,'exit_code':p.returncode,'files':len(files),'before_source_sha256':sha(out/'before-source.json')})
if p.returncode:raise SystemExit(p.returncode)
rp=root/'docs/plans/20261028_execution/acceptance-registry.json';r=json.loads(rp.read_text())
for s in r['stages']:
 if s['id'] in ('G2','G3'):
  s.setdefault('evidence_history',[]).append({'reason':'W5 shared implementation changes; earlier PASS remains a historical identity only','invalidated_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'status':s['status'],'evidence_records':s['evidence_records']})
  s['status']='IN_PROGRESS';s['evidence_records']=[]
 if s['id']=='G4':s['status']='IN_PROGRESS'
program=r['remediation_programs'][0]
# Keep finding history intact; PASS counts describe the previous sealed code only.
program['notes'] += '\nW5 begins: G2/G3 evidence moved into history pending impact review and revalidation. No new finding or architecture closure claimed.'
save(rp,r)
