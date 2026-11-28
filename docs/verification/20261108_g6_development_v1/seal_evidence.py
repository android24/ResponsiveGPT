"""Seal this finite G6 development bundle; never mark formal acceptance PASS."""
from pathlib import Path
import datetime
import hashlib
import json
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/'src'))


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda:handle.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    marker = HERE/'manifest.json'
    assert not marker.exists(), 'Existing sealed bundle is not editable'
    before = json.loads((HERE/'before/acceptance-registry.json').read_text())
    current = json.loads((ROOT/'docs/plans/20261028_execution/acceptance-registry.json').read_text())
    assert before['stages'][:6] == current['stages'][:6]
    assert current['stages'][6]['status'] == 'IN_PROGRESS'
    assert all(r['result'] == 'HOLD' for r in current['stages'][6]['evidence_records'])
    for record in current['stages'][6]['evidence_records']:
        for artifact in record['artifacts']:
            assert sha(ROOT/artifact['path']) == artifact['sha256']
    source = json.loads((HERE/'offline-final/result.json').read_text())['source_sha256']
    for path, want in source.items():
        assert sha(ROOT/path) == sha(HERE/'source-snapshot'/path) == want
    freeze = ROOT/'docs/plans/20261028_execution/protocol-freeze.json'
    assert freeze.read_bytes() == (HERE/'before/protocol-freeze.json').read_bytes()
    assert json.loads(freeze.read_text())['formal_protocol_frozen'] is False
    # Do not put configuration values into a log. Check only live credentials,
    # in memory, against the complete local bundle before sealing.
    from responsivegpt.application.cloud_pilot import load_private_env
    private = load_private_env()
    secrets = [v.encode() for k,v in private.items() if isinstance(v,str) and len(v)>=12
        and any(label in k.upper() for label in ('API_KEY','PASSWORD','SECRET','ACCESS_TOKEN'))]
    files = sorted(p for p in HERE.rglob('*') if p.is_file())
    for path in files:
        assert path.name not in ('.env','accounts.local.json'), 'Private configuration is not evidence'
        data = path.read_bytes()
        assert not any(value in data for value in secrets), 'Credential scan failed; no value printed'
    with (HERE/'commands.jsonl').open('a') as handle:
        handle.write(json.dumps(dict(command='/opt/anaconda3/bin/python docs/verification/20261108_g6_development_v1/seal_evidence.py',
            purpose='Validate identities, credential absence and all members, then seal zero-API development evidence',
            formal_protocol_frozen=False))+'\n')
    members = {str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file()}
    manifest = dict(schema_version='responsivegpt_g6_development_evidence_manifest_v1',status='SEALED',
        sealed_at=datetime.datetime.now().astimezone().isoformat(),
        scope='16 zero-API matched development slots, candidate calibration and limitations; G6 IN_PROGRESS, not formal evidence',
        files=members,file_count=len(members),size_bytes=sum((HERE/name).stat().st_size for name in members))
    marker.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    for name,want in members.items():
        assert sha(HERE/name) == want
    for path in sorted(HERE.rglob('*'), key=lambda p:len(p.parts), reverse=True):
        path.chmod(0o444 if path.is_file() else 0o555)
    HERE.chmod(0o555)
    for name,want in members.items():
        assert sha(HERE/name) == want
    print(json.dumps(dict(result='SEALED',manifest_sha256=sha(marker),members=len(members),size_bytes=manifest['size_bytes'],
                          G6='IN_PROGRESS',formal_protocol_frozen=False)))


if __name__ == '__main__':
    main()
