"""Seal new analysis and non-executable plan without touching historical bundles."""
from datetime import datetime,timedelta,timezone
import hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];PLAN=ROOT/'docs/plans/20261125_g6_decision_v1'
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.infrastructure.account_config import load_private_env
from responsivegpt.application.g6_cloud_contract import source_hashes
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text())
assert source_hashes()==read(HERE/'input-integrity.json')['current_source_sha256']
assert read(HERE/'verification.json')['status']=='PASS_DEVELOPMENT_DECISION_GUARDS'
assert read(HERE/'reproducibility-review.json')['first_output_sha256']==read(HERE/'reproducibility-review.json')['rerun_output_sha256']
assert read(PLAN/'protocol-draft-v3.json')['executable'] is False
env=load_private_env();secrets=[v.encode() for k,v in env.items() if isinstance(v,str) and len(v)>=12 and any(s in k.upper() for s in ('API_KEY','PASSWORD','SECRET','ACCESS_TOKEN'))]
for root,schema in [(PLAN,'g6_development_decision_plan_v1'),(HERE,'g6_development_decision_evidence_v1')]:
    assert not (root/'manifest.json').exists()
    files={}
    for p in sorted(root.rglob('*')):
        assert not p.is_symlink()
        if p.is_file():
            assert p.name not in ('.env','accounts.local.json')
            data=p.read_bytes();assert not any(secret in data for secret in secrets),'Credential scan failed'
            files[str(p.relative_to(root))]=hashlib.sha256(data).hexdigest()
    manifest=dict(schema_version=schema,status='SEALED',sealed_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
        files=files,file_count=len(files),new_model_calls=0,formal_protocol_frozen=False,decision='NO_GO_FORMAL_CURRENT_EVIDENCE')
    (root/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    for name,digest in files.items():assert sha(root/name)==digest
    for p in sorted(root.rglob('*'),key=lambda p:len(p.parts),reverse=True):p.chmod(p.stat().st_mode & 0o7555)
    root.chmod(root.stat().st_mode & 0o7555)
    if root==PLAN:
        (HERE/'plan-manifest-link.json').write_text(json.dumps(dict(path=str((PLAN/'manifest.json').relative_to(ROOT)),sha256=sha(PLAN/'manifest.json')),indent=2)+'\n')
    print(json.dumps(dict(path=str(root.relative_to(ROOT)),manifest_sha256=sha(root/'manifest.json'),members=len(files))))
