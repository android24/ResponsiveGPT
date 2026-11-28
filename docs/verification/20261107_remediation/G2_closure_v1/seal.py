"""Seal G2 evidence after substantive review; subsequent work needs a new directory."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
assert not (HERE / 'manifest.json').exists(), 'Already sealed'

def sha(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                return value.hexdigest()
            value.update(chunk)

registration = json.loads((HERE / 'registration-verification.json').read_text())
assert registration['result'] == 'PASS'
assert registration['stage_status']['G2'] == 'PASS'
assert all(registration['stage_status'][s] == 'NOT_STARTED' for s in ('G3','G4','G5','G6','G7','G8'))
for name, wanted in registration['registration_hashes'].items():
    assert sha(ROOT / name) == wanted, name
before = json.loads((HERE / 'before.json').read_text())
for name, wanted in before['files'].items():
    assert sha(HERE / 'before' / name) == wanted, ('baseline snapshot changed', name)
final = json.loads((HERE / 'final3/result.json').read_text())
assert final['success'] and final['run'] == 424
assert all(final[k] == 0 for k in ('failures','errors','skipped','blocked_socket_attempts','real_network_calls'))
for name, wanted in final['source_sha256'].items():
    assert sha(ROOT / name) == wanted, name
    assert sha(HERE / 'source_snapshot' / name) == wanted, name
for name, saved in registration['immutable_inputs'].items():
    path = ROOT / name
    assert sha(path) == saved['sha256']
    for relative, wanted in json.loads(path.read_text())['files'].items():
        assert sha(path.parent / relative) == wanted, (name, relative)
relocation = json.loads((HERE / 'relocation-verification.json').read_text())
assert relocation['result'] == 'BYTE_IDENTICAL'
for name, wanted in relocation['files'].items():
    assert sha(HERE / 'resource_full4' / name) == wanted, name
archive = json.loads((HERE / 'intermediate-archive-verification.json').read_text())
assert archive['result'] == 'PASS' and archive['members_verified'] == 1503
assert sha(HERE / 'resource_full3_intermediate/raw-evidence.tar.gz') == archive['archive_sha256']
assert sha(HERE / 'resource_full3_intermediate/raw-member-sha256.json') == archive['member_map_sha256']
gates = json.loads((HERE / 'gates-after.json').read_text())
assert len(gates) == 7
for gate in gates:
    assert gate['exit_code'] == gate['expected_exit_code']
    assert not json.loads(gate['stdout'])['errors']
for gate in json.loads((HERE / 'gates-after-doc-crosscheck.json').read_text()):
    assert gate['exit_code'] == gate['expected_exit_code'] and not json.loads(gate['stdout'])['errors']
assert json.loads((HERE / 'final-crosscheck.json').read_text())['result'] == 'PASS'
registry = json.loads((ROOT / 'docs/plans/20261028_execution/acceptance-registry.json').read_text())
original = json.loads((HERE / 'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
for stage in ('G0','G1'):
    assert next(s for s in registry['stages'] if s['id'] == stage) == next(s for s in original['stages'] if s['id'] == stage)
assert registry['scientific_claims'] == original['scientific_claims']
for name in ('acceptance-criteria.csv','protocol-freeze.json'):
    relative = 'docs/plans/20261028_execution/' + name
    assert sha(ROOT / relative) == before['files'][relative]
controls = {
    'cwd': str(ROOT),
    'environment': {'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': 'src:.'},
    'commands': [
        {'command': ['/opt/anaconda3/bin/python', str(HERE / 'prepare.py')], 'exit_code': 0,
         'evidence': ['before.json','gates-before.json'],
         'scope': 'Baseline capture, original standards/protocol and immutable audit/plan/W0-W3 hashes; eight current VERIFIED records invalidated with history retained before shared source changes.'},
        {'command': ['/opt/anaconda3/bin/python', str(HERE / 'retain_resources.py')], 'exit_code': 0,
         'evidence': ['relocation-verification.json','intermediate-archive-verification.json','source_snapshot'],
         'scope': 'Closed final output copied byte-for-byte; exact final source saved; all compressed intermediate raw members independently hashed without extraction.'},
        {'command': ['/opt/anaconda3/bin/python', str(HERE / 'review_and_register.py')], 'exit_code': 0,
         'evidence': ['content-review.json','raw-output-review.json','registration-verification.json','gates-after.json'],
         'stdout': 'G2 PASS: 424 tests, four complete 10000-frame offline runs, five original criteria reviewed; next G3/W4'},
        {'command': ['/opt/anaconda3/bin/python', str(HERE / 'final_crosscheck.py')], 'exit_code': 0,
         'evidence': ['final-crosscheck.json','gates-after-doc-crosscheck.json'],
         'scope': 'Every provider dispatch body hash and multiplicity checked against durable attempts; current documentation command points to G3 prerequisite; report table spacing corrected and artifact hashes refreshed.'},
        {'command': ['/opt/anaconda3/bin/python', str(HERE / 'seal.py')], 'exit_code': 0,
         'evidence': ['manifest.json'],
         'scope': 'Baseline, current source, retained raw bytes, controls and immutable inputs rechecked; complete recursive manifest and read-only permissions.'},
    ],
    'other_commands': 'commands.json retains test/stress iterations and failures; worker argv/PIDs in raw results, gates in gates-before/after, controlled interruption in resource_full2/interruption-note.json. No paid or real network invocation.',
}
(HERE / 'control-commands.json').write_text(json.dumps(controls, ensure_ascii=False, indent=2) + '\n')
with (HERE / 'WORKING_STATE.md').open('a') as stream:
    stream.write('\n\n## Final superseding completion record\n\nThe preceding text is an interim checkpoint, not current status. Final3 passed 424/424 tests; resource_full4 passed four concurrent 10000-frame runs and completed-run recovery on the same source. G2 original five criteria PASS, eight findings revalidated, G3-G8 NOT_STARTED. See README.md and registration-verification.json. This directory is now sealed; future work uses new evidence.\n')
files = {str(p.relative_to(HERE)): sha(p) for p in sorted(HERE.rglob('*')) if p.is_file() and p != HERE / 'manifest.json'}
manifest = {
    'schema_version': 1, 'evidence_id': '20261107_remediation_G2_closure_v1',
    'sealed_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(), 'hash_algorithm': 'SHA-256',
    'scope': 'All G2 evidence, before/final/intermediate source identities and snapshots, failed/interrupted attempts, compressed intermediate raw evidence, final complete raw SQL/response/CSV/process/monitor files and nested recovery manifests. Exclude only this top-level manifest. Future modifications require new evidence.',
    'files': files,
}
(HERE / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
for path in HERE.rglob('*'):
    if path.is_file():
        path.chmod(0o444)
for path in sorted((p for p in HERE.rglob('*') if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
    path.chmod(0o555)
HERE.chmod(0o555)
for name, wanted in files.items():
    assert sha(HERE / name) == wanted, name
print(json.dumps({'result': 'SEALED', 'files': len(files), 'manifest_sha256': sha(HERE / 'manifest.json'), 'tests': 424, 'verified_findings': 8, 'verified_architecture_controls': 0, 'G2': 'PASS', 'next_work_package': 'G3/W4'}))
