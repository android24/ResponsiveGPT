"""Cross-check every offline dispatch body and finalize current documentation links."""
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

proof = []
for index in range(4):
    root = HERE / 'resource_full4' / f'run_{index}'
    expected = Counter()
    db = sqlite3.connect('file:' + str(root / 'run/requests.sqlite') + '?mode=ro', uri=True)
    try:
        for context, request in db.execute('SELECT context,request FROM attempts'):
            body = json.loads(request)
            if context == 'retrieval':
                key = ('embedding', hashlib.sha256(body['prompt'].encode()).hexdigest())
            else:
                key = (context, hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest())
            expected[key] += 1
    finally:
        db.close()
    observed = Counter()
    with (root / 'provider_calls.jsonl').open() as stream:
        for line in stream:
            call = json.loads(line)
            key = (call['context'] if call['kind'] == 'chat' else 'embedding', call['request_hash'])
            observed[key] += 1
    assert observed == expected, (index, sum(observed.values()), sum(expected.values()))
    proof.append({'run': index, 'dispatches': sum(observed.values()), 'distinct_context_request_hashes': len(observed), 'all_body_hash_multiplicities_match_durable_attempts': True})

documents = {}
for relative in ('README.md','src/responsivegpt/experiments/README.md'):
    path = ROOT / relative
    old = sha(path)
    text = path.read_text().replace('python3 scripts/check_route_acceptance.py --before G2', 'python3 scripts/check_route_acceptance.py --before G3')
    path.write_text(text)
    documents[relative] = {'before_sha256': old, 'after_sha256': sha(path), 'change': 'Current entry command checks G2 prerequisite before G3.'}
report = HERE / 'README.md'
text = report.read_text().replace('| 64 |\n已完成run', '| 64 |\n\n已完成run')
report.write_text(text)
registry_path = ROOT / 'docs/plans/20261028_execution/acceptance-registry.json'
registry = json.loads(registry_path.read_text())
report_path = str(report.relative_to(ROOT))
def refresh_report(value):
    if isinstance(value, dict):
        if value.get('path') == report_path:
            value['sha256'] = sha(report)
        for child in value.values():
            refresh_report(child)
    elif isinstance(value, list):
        for child in value:
            refresh_report(child)
refresh_report(registry)
registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + '\n')

gates = []
for script, args, expected_code in [
    ('check_route_acceptance.py', [], 0),
    ('check_route_acceptance.py', ['--require','G2'], 0),
    ('check_route_acceptance.py', ['--before','G3'], 0),
    ('check_route_acceptance.py', ['--before','G4'], 2),
    ('check_remediation_completion.py', [], 0),
    ('check_remediation_completion.py', ['--issues','F01,F10,F12,F13,F14,F15,F16,F17'], 0),
    ('check_remediation_completion.py', ['--require-all'], 2),
]:
    command = ['python3', 'scripts/' + script, *args]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == expected_code and not json.loads(result.stdout)['errors']
    gates.append({'command': command, 'exit_code': result.returncode, 'expected_exit_code': expected_code, 'stdout': result.stdout, 'stderr': result.stderr})
(HERE / 'gates-after-doc-crosscheck.json').write_text(json.dumps(gates, ensure_ascii=False, indent=2) + '\n')
registration_path = HERE / 'registration-verification.json'
registration = json.loads(registration_path.read_text())
for relative in registration['registration_hashes']:
    registration['registration_hashes'][relative] = sha(ROOT / relative)
registration['final_dispatch_body_hash_review'] = 'final-crosscheck.json'
registration_path.write_text(json.dumps(registration, ensure_ascii=False, indent=2) + '\n')
record = {'result': 'PASS', 'checked_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(), 'runs': proof,
          'documents': documents, 'report_change': 'Blank line after resource table only; substantive results unchanged.',
          'gates_rechecked': 7, 'scope': 'Read-only cross-check of final retained raw request bodies and provider dispatch hashes; only current entry commands and report formatting edited. Source code, standards, protocol, conclusions and raw evidence unchanged.'}
(HERE / 'final-crosscheck.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n')
print(json.dumps({'result': 'PASS', 'runs': 4, 'exact_dispatch_body_hashes_checked': sum(row['dispatches'] for row in proof), 'gates': 7}))
