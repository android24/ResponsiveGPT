"""Seal this new batch only; never modify earlier accepted snapshots."""
from pathlib import Path
import hashlib,json,os
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
 return h.hexdigest()
assert not (HERE/'manifest.json').exists()
registration=json.loads((HERE/'registration-verification.json').read_text());assert registration['result']=='PASS'
for name,want in registration['registration_hashes'].items():assert sha(ROOT/name)==want,name
code=json.loads((HERE/'final/result.json').read_text())['source_sha256']
for name,want in code.items():assert sha(ROOT/name)==want,name
files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file()}
manifest={'schema_version':'responsivegpt_remediation_evidence_manifest_v1','work_package':'W5','status':'SEALED',
 'scope':'G4 six criteria and affected G2/G3 engineering revalidation; 15/17 findings + A01 verified, G5-G8 unaccepted, no scientific or paid API claim',
 'files':files}
(HERE/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
for name,want in files.items():assert sha(HERE/name)==want,name
for p in HERE.rglob('*'):
 if p.is_file():p.chmod(0o444)
for p in sorted([p for p in HERE.rglob('*') if p.is_dir()],key=lambda p:len(p.parts),reverse=True):p.chmod(0o555)
HERE.chmod(0o555)
print(json.dumps({'result':'SEALED_AND_VERIFIED','files':len(files),'manifest_sha256':sha(HERE/'manifest.json'),'source_files':len(code),'tests':498}))
