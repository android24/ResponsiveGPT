"""Seal the source-unchanged engineering closure package."""
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
assert not (HERE/'manifest.json').exists()
registration=json.loads((HERE/'registration-verification.json').read_text());assert registration['result']=='PASS'
for n,want in registration['registration_hashes'].items():assert sha(ROOT/n)==want,n
review=json.loads((HERE/'content-review.json').read_text());assert review['result']=='PASS'
for n,want in review['source_sha256'].items():assert sha(ROOT/n)==want,n
files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file()}
(HERE/'manifest.json').write_text(json.dumps({'schema_version':'responsivegpt_remediation_evidence_manifest_v1','work_package':'W7','status':'SEALED',
    'scope':'Original remediation engineering COMPLETE: 17 findings and six architecture controls. No source changes; G5 real-model pilot HOLD, no scientific promotion.',
    'files':files},ensure_ascii=False,indent=2)+'\n')
for n,want in files.items():assert sha(HERE/n)==want,n
for p in HERE.rglob('*'):
    if p.is_file():p.chmod(0o444)
for p in sorted([p for p in HERE.rglob('*') if p.is_dir()],key=lambda p:len(p.parts),reverse=True):p.chmod(0o555)
HERE.chmod(0o555)
print({'result':'SEALED_AND_VERIFIED','files':len(files),'manifest_sha256':sha(HERE/'manifest.json'),'engineering_complete':True})
