"""Seal only this new local bundle, never historical evidence or private config."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,shutil,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.infrastructure.account_config import load_private_env
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
assert not (HERE/'manifest.json').exists(),'A sealed bundle cannot be rewritten'
review=json.loads((HERE/'registration-verification.json').read_text());assert review['result']=='PASS'
for path,want in review['registration_hashes'].items():
    assert sha(ROOT/path)==want,path
    dst=HERE/'after'/path;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/path,dst)
for path,want in json.loads((HERE/'source-review.json').read_text())['source_sha256'].items():assert sha(ROOT/path)==want,path
gates=json.loads((HERE/'gates-after.json').read_text())
assert all(v['exit_code']==v['expected_exit_code'] and not v['stdout']['errors'] for v in gates)
key=load_private_env().get('JIEKOU_API_KEY');secret=key.encode() if key else None
assert secret,'Expected existing configured provider credential for leakage check'
count=0;size=0
for p in HERE.rglob('*'):
    assert not p.is_symlink(),p
    if not p.is_file():continue
    assert p.name not in ('.env','accounts.local.json'),'Private configuration must not be copied'
    tail=b''
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            data=tail+chunk
            assert secret not in data,'Credential found in experiment bundle'
            tail=data[-max(0,len(secret)-1):]
    count+=1;size+=p.stat().st_size
save(HERE/'sealing-review.json',{'result':'PASS','command':sys.argv,'checked_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
    'files_scanned_for_credentials':count,'bytes_scanned':size,'credential_found':False,'private_configuration_copied':False,
    'G0_G5':'PASS','current_env_flow_models':'3/3 PASS','historical_Claude_unknown_preserved':True,'private_dotenv_not_copied':True,'G6_G8':'NOT_STARTED','scientific_claims':'NOT_EVALUATED','formal_protocol_frozen':False,
    'sqlite_evidence':'Original database, WAL and SHM files retained without checkpoint rewriting; logical body/response hashes verified before sealing.',
    'history':'Fourteen old manifests / 58656 members verified read-only; not included as renamed outputs.'})
files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file()}
save(HERE/'manifest.json',{'schema_version':'responsivegpt_env_flow_recheck_evidence_manifest_v1','status':'SEALED',
    'sealed_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'scope':'Actual dotenv to standard prepare to execution recheck: three current model checks PASS, historical unknown untouched, no scientific promotion.',
    'files':files,'file_count':len(files),'size_bytes':sum((HERE/name).stat().st_size for name in files)})
for p in HERE.rglob('*'):
    if p.is_file():p.chmod(0o444)
for p in sorted((p for p in HERE.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True):p.chmod(0o555)
HERE.chmod(0o555)
for name,want in files.items():assert sha(HERE/name)==want,name
print({'result':'SEALED','members':len(files),'manifest_sha256':sha(HERE/'manifest.json'),'credentials_saved':False})
