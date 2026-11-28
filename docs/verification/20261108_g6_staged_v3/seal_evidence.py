"""Seal fresh staged engineering and independent unused-candidate evidence."""
import datetime,hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def main():
    mp=HERE/'manifest.json';assert not mp.exists()
    before=json.loads((HERE/'before/acceptance-registry.json').read_text())
    registry=json.loads((ROOT/'docs/plans/20261028_execution/acceptance-registry.json').read_text())
    assert before['stages'][:6]==registry['stages'][:6]
    g6=registry['stages'][6];assert g6['status']=='IN_PROGRESS'
    assert {r['criterion_id'] for r in g6['evidence_records'] if r['result']=='PASS'}=={'DEV-01','DEV-02','DEV-03'}
    for record in g6['evidence_records']:
        for a in record['artifacts']:assert sha(ROOT/a['path'])==a['sha256']
        for name,want in record['code_sha256'].items():assert sha(ROOT/name)==want
    tests=json.loads((HERE/'offline-final/result.json').read_text())
    assert tests['success'] and tests['run']==584 and tests['blocked_socket_attempts']==0
    for name,want in tests['source_sha256'].items():assert sha(ROOT/name)==sha(HERE/'source-snapshot'/name)==want
    before_code=json.loads((HERE/'before.json').read_text())['accepted_code_sha256']
    for name,want in before_code.items():assert sha(ROOT/name)==want
    identity=json.loads((HERE/'development/identity.json').read_text())
    for name,want in identity['source_sha256'].items():assert sha(ROOT/name)==want
    assert sha(HERE/'development/run-manifest.csv')==identity['manifest_sha256']
    frozen=ROOT/'docs/plans/20261028_execution/protocol-freeze.json'
    assert frozen.read_bytes()==(HERE/'before/protocol-freeze.json').read_bytes()
    assert json.loads(frozen.read_text())['formal_protocol_frozen'] is False
    pool=json.loads((HERE/'holdout-independence-review.json').read_text())
    assert sha(ROOT/pool['pool_manifest_path'])==pool['pool_manifest_sha256']
    assert pool['executed_formal_units']==pool['model_calls']==pool['target_overlap']==pool['context_overlap']==0
    assert pool['all_including_ignored_exposure_sources']==522
    from responsivegpt.application.cloud_pilot import load_private_env
    env=load_private_env()
    secrets=[v.encode() for k,v in env.items() if isinstance(v,str) and len(v)>=12
        and any(label in k.upper() for label in ('API_KEY','PASSWORD','SECRET','ACCESS_TOKEN'))]
    for path in HERE.rglob('*'):
        assert not path.is_symlink()
        if path.is_file():
            assert path.name not in ('.env','accounts.local.json')
            data=path.read_bytes();assert not any(secret in data for secret in secrets),'Credential scan failed; no value printed'
    with (HERE/'commands.jsonl').open('a') as f:f.write(json.dumps(dict(command='/opt/anaconda3/bin/python docs/verification/20261108_g6_staged_v3/seal_evidence.py',purpose='Verify sources, immutable stage data and candidate provenance, scan credentials, seal; no formal freeze or paid authorization'))+'\n')
    files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file()}
    manifest=dict(schema_version='responsivegpt_g6_staged_v3_evidence_manifest',status='SEALED',
        sealed_at=datetime.datetime.now().astimezone().isoformat(),
        scope='20 zero-API 600+300 staged development slots; DEV-01/02/03 engineering/data PASS, G6 IN_PROGRESS; unused pool not sample size or execution authorization',
        files=files,file_count=len(files),size_bytes=sum((HERE/name).stat().st_size for name in files),
        external_unused_pool_manifest=dict(path=pool['pool_manifest_path'],sha256=pool['pool_manifest_sha256']))
    mp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    for name,want in files.items():assert sha(HERE/name)==want
    for path in sorted(HERE.rglob('*'),key=lambda p:len(p.parts),reverse=True):path.chmod(0o444 if path.is_file() else 0o555)
    HERE.chmod(0o555)
    for name,want in files.items():assert sha(HERE/name)==want
    print(json.dumps(dict(result='SEALED',manifest_sha256=sha(mp),members=len(files),size_bytes=manifest['size_bytes'],
        G6='IN_PROGRESS',formal_protocol_frozen=False)))


if __name__=='__main__':main()
