"""Seal the completed W3 evidence once; future changes need new evidence."""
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
assert final['success'] and final['run']==405
for name,want in final['source_sha256'].items():assert sha(ROOT/name)==want,name
for name,saved in registration['immutable_inputs'].items():
 p=ROOT/name;assert sha(p)==saved['sha256']
 for rel,want in json.loads(p.read_text())['files'].items():assert sha(p.parent/rel)==want,(name,rel)
for record in json.loads((HERE/'gates-after.json').read_text()):
 assert record['exit_code']==record['expected_exit_code'] and not json.loads(record['stdout'])['errors']
controls={'cwd':str(ROOT),'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'src:.'},'commands':[
 {'command':['/opt/anaconda3/bin/python',str(HERE/'prepare.py')],'exit_code':0,'evidence':['before.json','gates-before.json'],
  'scope':'Baseline capture, immutable W0/W1/W2 and audit/plan hashes plus route gates verified, F01/F15 current evidence invalidation recorded'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'review_and_register.py')],'exit_code':0,
  'evidence':['content-review.json','raw-output-review.json','registration-verification.json','gates-after.json'],
  'stdout':'W3 reviewed: 405 offline tests, 8/17 findings verified; G2 remains IN_PROGRESS, next G2 closure'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'seal.py')],'exit_code':0,'evidence':['manifest.json'],
  'scope':'All baseline/source/control/immutable-input hashes rechecked; immutable manifest/read-only permissions'}],
 'other_commands':'commands.json holds all regression and baseline-witness attempts; gates-before/after contain exact arguments, raw outputs and exit codes.'}
(HERE/'control-commands.json').write_text(json.dumps(controls,ensure_ascii=False,indent=2)+'\n')
files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file() and p!=HERE/'manifest.json'}
manifest={'schema_version':1,'evidence_id':'20261107_remediation_W3_v1',
 'sealed_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'hash_algorithm':'SHA-256',
 'scope':'All W3 evidence including failed attempts, raw SQL/response/CSV/process artifacts and nested recovery manifests; exclude only this top-level manifest. New work uses new directories.',
 'files':files}
(HERE/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
for p in HERE.rglob('*'):
 if p.is_file():p.chmod(0o444)
for p in sorted((p for p in HERE.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True):p.chmod(0o555)
HERE.chmod(0o555)
for name,want in files.items():assert sha(HERE/name)==want,name
print(json.dumps({'result':'SEALED','files':len(files),'manifest_sha256':sha(HERE/'manifest.json'),
 'tests':405,'verified_findings':8,'verified_architecture_controls':0,'G2':'IN_PROGRESS','next_work_package':'G2 closure before W4'}))
