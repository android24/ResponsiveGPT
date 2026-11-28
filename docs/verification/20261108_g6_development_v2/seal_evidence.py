"""Seal G6 v2 without promoting engineering evidence to formal execution."""
from pathlib import Path
import datetime,hashlib,json,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def main():
    marker=HERE/'manifest.json';assert not marker.exists()
    before=json.loads((HERE/'before/acceptance-registry.json').read_text())
    registry=json.loads((ROOT/'docs/plans/20261028_execution/acceptance-registry.json').read_text())
    assert before['stages'][:6]==registry['stages'][:6]
    g6=registry['stages'][6];assert g6['status']=='IN_PROGRESS'
    assert {r['criterion_id'] for r in g6['evidence_records'] if r['result']=='PASS'}=={'DEV-01','DEV-03'}
    for record in g6['evidence_records']:
        for artifact in record['artifacts']:assert sha(ROOT/artifact['path'])==artifact['sha256']
        for path,want in record['code_sha256'].items():assert sha(ROOT/path)==want
    current=json.loads((HERE/'offline-current/result.json').read_text())
    assert current['success'] and current['run']==572 and current['blocked_socket_attempts']==0
    for path,want in current['source_sha256'].items():assert sha(ROOT/path)==sha(HERE/'source-snapshot'/path)==want
    captured=json.loads((HERE/'offline-final/result.json').read_text())
    assert captured['success'] and captured['run']==571
    for path,want in captured['source_sha256'].items():assert sha(HERE/'captured-source-before-resume-guard'/path)==want
    bridge=json.loads((HERE/'resume-boundary-review.json').read_text())
    assert bridge['fresh_execution_AST_identical_after_removing_rejecting_guard'] and bridge['all_previous_test_and_helper_AST_unchanged']
    for path,want in json.loads((HERE/'development/identity.json').read_text())['source_sha256'].items():
        assert sha(HERE/'captured-source-before-resume-guard'/path)==want
    freeze=ROOT/'docs/plans/20261028_execution/protocol-freeze.json'
    assert freeze.read_bytes()==(HERE/'before/protocol-freeze.json').read_bytes()
    assert json.loads(freeze.read_text())['formal_protocol_frozen'] is False
    from responsivegpt.application.cloud_pilot import load_private_env
    env=load_private_env()
    secrets=[v.encode() for k,v in env.items() if isinstance(v,str) and len(v)>=12
             and any(label in k.upper() for label in ('API_KEY','PASSWORD','SECRET','ACCESS_TOKEN'))]
    for path in HERE.rglob('*'):
        assert not path.is_symlink()
        if path.is_file():
            assert path.name not in ('.env','accounts.local.json')
            data=path.read_bytes();assert not any(secret in data for secret in secrets),'Credential found; no value printed'
    with (HERE/'commands.jsonl').open('a') as f:f.write(json.dumps(dict(command='/opt/anaconda3/bin/python docs/verification/20261108_g6_development_v2/seal_evidence.py',purpose='Verify current/captured identities, privacy and raw bundle; seal G6 v2, formal flag remains false'))+'\n')
    files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file()}
    manifest=dict(schema_version='responsivegpt_g6_development_v2_evidence_manifest',status='SEALED',
        sealed_at=datetime.datetime.now().astimezone().isoformat(),
        scope='20 fresh zero-API matched development slots; DEV-01/03 engineering PASS, G6 IN_PROGRESS, no formal protocol or model-effect claim',
        files=files,file_count=len(files),size_bytes=sum((HERE/name).stat().st_size for name in files))
    marker.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    for name,want in files.items():assert sha(HERE/name)==want
    for path in sorted(HERE.rglob('*'),key=lambda p:len(p.parts),reverse=True):path.chmod(0o444 if path.is_file() else 0o555)
    HERE.chmod(0o555)
    for name,want in files.items():assert sha(HERE/name)==want
    print(json.dumps(dict(result='SEALED',manifest_sha256=sha(marker),members=len(files),size_bytes=manifest['size_bytes'],G6='IN_PROGRESS',formal_protocol_frozen=False)))


if __name__=='__main__':main()
