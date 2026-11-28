"""Seal current actual 600-test SDK-entry evidence; no inference authorization."""
import datetime,hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
def sha(path):
    digest=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()
def main():
    manifest_path=HERE/'manifest.json';assert not manifest_path.exists()
    tests=json.loads((HERE/'offline-final/result.json').read_text())
    assert tests['success'] and tests['run']==600 and tests['blocked_socket_attempts']==0
    assert len(tests['source_sha256'])==285
    for name,want in tests['source_sha256'].items():assert sha(ROOT/name)==sha(HERE/'source-snapshot'/name)==want
    before=json.loads((HERE/'before/acceptance-registry.json').read_text())
    registry=json.loads((ROOT/'docs/plans/20261028_execution/acceptance-registry.json').read_text())
    assert before['stages'][:6]==registry['stages'][:6]
    for name in ('acceptance-criteria.csv','protocol-freeze.json'):
        assert (HERE/'before'/name).read_bytes()==(ROOT/'docs/plans/20261028_execution'/name).read_bytes()
    assert registry['stages'][6]['status']=='IN_PROGRESS'
    assert {r['criterion_id'] for r in registry['stages'][6]['evidence_records'] if r['result']=='PASS'}=={'DEV-01','DEV-02','DEV-03'}
    for record in registry['stages'][6]['evidence_records']:
        for item in record['artifacts']:assert sha(ROOT/item['path'])==item['sha256']
        for name,want in record['code_sha256'].items():assert sha(ROOT/name)==want
    old=json.loads((HERE/'before.json').read_text())['accepted_code_sha256'];assert len(old)==279
    for name,want in old.items():assert sha(ROOT/name)==want
    raw=json.loads((HERE/'raw-content-review.json').read_text())
    assert raw['reintegrated_frames']==4500 and raw['raw_response_sha256_verified']==2293
    assert raw['frozen_state_hash_checks']==1500 and raw['withheld_frozen_feedback']==20
    assert raw['frozen_metric_status']==dict(observed=4,partially_identified=1)
    from responsivegpt.application.g6_cloud_contract import validate_plan
    path=ROOT/'docs/plans/20261109_g6_cloud_development_v1/development-plan.json'
    draft=validate_plan(path)
    assert sha(path)=='3d48cf59eab352c8de94ee8a18ba6c61b9a1157b184e54a4b228156bac27d962'
    assert len(draft['slots'])==10 and draft['real_model_calls_authorized'] is False
    assert not(path.parent/'authorization.json').exists() and not(path.parent/'runs').exists() and not(path.parent/'batch-started.json').exists()
    prep=json.loads((path.parent/'preparation-manifest.json').read_text())
    for name,want in prep['files'].items():assert sha(path.parent/name)==sha(HERE/'prepared-inputs'/name)==want
    assert sha(path.parent/'preparation-manifest.json')==sha(HERE/'prepared-inputs/preparation-manifest.json')
    history=json.loads((HERE/'immutable-inputs.json').read_text())
    assert len(history['manifests'])==19 and history['files_verified']==86745
    for name,details in history['manifests'].items():assert sha(ROOT/name)==details['sha256']
    from responsivegpt.infrastructure.account_config import load_private_env
    env=load_private_env();secrets=[v.encode() for k,v in env.items() if isinstance(v,str) and len(v)>=12 and any(s in k.upper() for s in ('API_KEY','PASSWORD','SECRET','ACCESS_TOKEN'))]
    for p in HERE.rglob('*'):
        assert not p.is_symlink()
        if p.is_file():
            assert p.name not in ('.env','accounts.local.json')
            assert not any(secret in p.read_bytes() for secret in secrets),'Credential scan failed; no value printed'
    with (HERE/'commands.jsonl').open('a') as f:f.write(json.dumps(dict(command=sys.argv,purpose='Verify source/raw/pending draft/privacy and seal evidence, no paid authorization'))+'\n')
    files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file()}
    manifest=dict(schema_version='g6_cloud_entry_v1_evidence_manifest',status='SEALED',
        sealed_at=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
        scope='600 offline tests and five 900-frame SDK/HTTP fixtures, actual process group fault; two-unit ten-slot real draft pending explicit approval; no real model calls or G7',
        files=files,file_count=len(files),size_bytes=sum((HERE/name).stat().st_size for name in files),
        pending_plan_sha256=sha(path),preparation_manifest_sha256=sha(path.parent/'preparation-manifest.json'))
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    for name,want in files.items():assert sha(HERE/name)==want
    for p in sorted(HERE.rglob('*'),key=lambda p:len(p.parts),reverse=True):p.chmod(0o444 if p.is_file() else 0o555)
    HERE.chmod(0o555)
    print(json.dumps(dict(result='SEALED',manifest_sha256=sha(manifest_path),members=len(files),size_bytes=manifest['size_bytes'],G6='IN_PROGRESS',real_model_calls=0)))
if __name__=='__main__':main()
