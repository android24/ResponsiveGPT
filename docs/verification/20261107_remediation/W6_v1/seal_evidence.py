"""Seal W6 after concrete registration and full raw review; no earlier edits."""
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
def sha(p):
    d=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):d.update(block)
    return d.hexdigest()
assert not (HERE/'manifest.json').exists()
registration=json.loads((HERE/'registration-verification.json').read_text());assert registration['result']=='PASS'
for n,want in registration['registration_hashes'].items():assert sha(ROOT/n)==want,n
code=json.loads((HERE/'final_v4/result.json').read_text())['source_sha256']
for n,want in code.items():assert sha(ROOT/n)==want,n
files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file()}
manifest={'schema_version':'responsivegpt_remediation_evidence_manifest_v1','work_package':'W6','status':'SEALED',
    'scope':'Actual longitudinal execution and recovery; 527 offline tests, 40000 executed and 40000 legacy replay frames. 17 findings and A01/A06 engineering verified; G5 HOLD for missing real-model pilot, no scientific or paid API claim.',
    'files':files}
(HERE/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
for n,want in files.items():assert sha(HERE/n)==want,n
for p in HERE.rglob('*'):
    if p.is_file():p.chmod(0o444)
for p in sorted([p for p in HERE.rglob('*') if p.is_dir()],key=lambda p:len(p.parts),reverse=True):p.chmod(0o555)
HERE.chmod(0o555)
print(json.dumps({'result':'SEALED_AND_VERIFIED','files':len(files),'manifest_sha256':sha(HERE/'manifest.json'),'source_files':len(code),'tests':527}))
