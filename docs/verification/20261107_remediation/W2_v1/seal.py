"""Seal the completed W2 evidence once; future changes need new evidence."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
if (HERE/'manifest.json').exists():raise RuntimeError('Already sealed')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
registration=json.loads((HERE/'registration-verification.json').read_text())
for name,want in registration['registration_hashes'].items():assert sha(ROOT/name)==want,name
before=json.loads((HERE/'before.json').read_text())
for name,want in before['files'].items():assert sha(HERE/'before'/name)==want,('baseline snapshot modified',name)
final=json.loads((HERE/'final2/result.json').read_text())
assert final['success'] and final['run']==378
for name,want in final['source_sha256'].items():assert sha(ROOT/name)==want,name
for name,saved in registration['immutable_inputs'].items():
 p=ROOT/name;assert sha(p)==saved['sha256']
 for rel,want in json.loads(p.read_text())['files'].items():assert sha(p.parent/rel)==want,(name,rel)
for record in json.loads((HERE/'gates-after.json').read_text()):
 assert record['exit_code']==record['expected_exit_code'] and not json.loads(record['stdout'])['errors']
controls={'cwd':str(ROOT),'environment':{'PYTHONDONTWRITEBYTECODE':'1'},'commands':[
 {'command':['/opt/anaconda3/bin/python',str(HERE/'prepare.py')],'exit_code':0,'evidence':['before.json','gates-before.json'],
  'scope':'Baseline capture, immutable W1 and route gates verified, F01 current evidence invalidation recorded'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'review_and_register.py')],'exit_code':0,
  'evidence':['content-review.json','raw-output-review.json','registration-verification.json','gates-after.json'],
  'stdout':'W2 reviewed and registered; 378 offline tests; F01 reverified; F15 verified; G2 in progress; next W3'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'seal.py')],'exit_code':0,'evidence':['manifest.json'],
  'scope':'All baseline/source/control/immutable-input hashes rechecked; immutable manifest/read-only permissions'}],
 'other_commands':'commands.json holds all regression and baseline-witness attempts; gates-before/after contain exact arguments, raw outputs and exit codes.'}
(HERE/'control-commands.json').write_text(json.dumps(controls,ensure_ascii=False,indent=2)+'\n')
files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file() and p.name!='manifest.json'}
# Nested manifests (e.g. recovery archives) are evidence too. Exclude only our
# top-level manifest, not every file sharing that basename.
files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file() and p!=HERE/'manifest.json'}
manifest={'schema_version':1,'evidence_id':'20261107_remediation_W2_v1',
 'sealed_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'hash_algorithm':'SHA-256',
 'scope':'All W2 evidence including failed attempts, raw SQL/response/CSV/process artifacts and nested recovery manifests; exclude only this top-level manifest. New work uses new directories.',
 'files':files}
(HERE/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
for p in HERE.rglob('*'):
 if p.is_file():p.chmod(0o444)
for p in sorted((p for p in HERE.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True):p.chmod(0o555)
HERE.chmod(0o555)
for name,want in files.items():assert sha(HERE/name)==want,name
print(json.dumps({'result':'SEALED','files':len(files),'manifest_sha256':sha(HERE/'manifest.json'),
 'tests':378,'verified_findings':2,'verified_architecture_controls':0,'G2':'IN_PROGRESS','next_work_package':'W3'}))
