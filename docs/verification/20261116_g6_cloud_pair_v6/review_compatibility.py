"""Compare archived v5 fixture execution with v6 fixture execution."""
from collections import Counter
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/'src'))
from responsivegpt.domain.preference_state import content_hash
V5 = ROOT/'docs/verification/20261111_g6_cloud_continuation_v5'
V6_RAW = HERE/'offline-final/fixtures/g6_cloud_raw'
V5_RAW = V5/'offline-final-v5/fixtures/g6_cloud_raw'
TARGETED = {'full_history_direct', 'respond_pattern_plus_transparent'}
ARMS = ('fixed_profile', 'full_history_direct', 'transparent_update', 'respond_pattern_plus_transparent', 'full')

def load(path):
    return json.loads(path.read_text())

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))

def attempts(path):
    assert not path.with_name(path.name+'-wal').exists() or path.with_name(path.name+'-wal').stat().st_size == 0
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
        return db.execute('SELECT context,request,response FROM attempts ORDER BY rowid').fetchall()

def canonical_request(context, serialized, response, *, revised):
    request = json.loads(serialized)
    if context == 'preference':
        user = request['messages'][-1]
        payload = json.loads(user['content'])
        task = payload['task']
        assert payload['input_sha256'] == content_hash(task)
        assert task['permitted_proposal']['proposal_id'] == 'slow:' + task['task_id']
        payload['input_sha256'] = task['task_id'] = task['permitted_proposal']['proposal_id'] = '<verified task identity>'
        user['content'] = canonical(payload)
        return context, canonical(request)
    if context != 'reactive' or not revised:
        return context, canonical(request)
    system, user = request['messages']
    old, marker, suffix = user['content'].rpartition('\n[Control Output Contract]\n')
    instruction, identity = suffix.split('\nRead-only request identity:\n')
    assert instruction.startswith('Return only a JSON object with one field, longitudinal_bias_mps2')
    raw = json.loads(response)['provider_response']['choices'][0]['message']['content']
    assert set(json.loads(raw)) == {'longitudinal_bias_mps2'}
    user['content'] = old + marker + (
        'This call returns ONLY the frozen ControlProposal JSON, '
        'superseding the risk-classification output format above. Do not change preferences or safety limits. '
        'Copy these identity fields exactly, and add longitudinal_bias_mps2 as a finite number in [-1,1]. '
        'Use current observations and available evidence only. No other fields.\n' + identity)
    system['content'] = system['content'].rsplit('\nThe final control output contract supersedes risk JSON.', 1)[0] + (
        '\nReturn only ControlProposal for this call; the final control contract supersedes risk JSON.')
    return context, canonical(request)

def physical_rows(path):
    with gzip.open(path, 'rt') as stream:
        for line in stream:
            raw = json.loads(line)
            execution = raw['execution']
            yield raw['source_frame'], raw['episode_id'], execution['outcome'], execution['effective_snapshot']['values']

manifest = load(V5/'manifest.json')
assert sha(V5/'manifest.json') == 'b9d19e8d8ef9580b41bbaaa538233c795dd454c03775df5dd73010d501aeb6f2'
review = []
for arm in ARMS:
    old = V5_RAW/arm
    new = V6_RAW/arm
    for name in ('requests.sqlite', 'trajectory.jsonl.gz'):
        assert sha(old/name)==manifest['files'][str((old/name).relative_to(V5))]
    rows = list(physical_rows(new/'trajectory.jsonl.gz'))
    assert len(rows)==900
    assert rows == list(physical_rows(old/'trajectory.jsonl.gz')), arm
    v5 = attempts(old/'requests.sqlite')
    v6 = attempts(new/'requests.sqlite')
    expected = Counter(canonical_request(*record,revised=False) for record in v5)
    actual = Counter(canonical_request(*record,revised=arm in TARGETED) for record in v6)
    assert expected == actual, (arm, len(expected-actual), len(actual-expected))
    review.append(dict(arm=arm, frames=len(rows), request_bodies=len(v6),
                       verified_preference_request_identities=sum(r[0]=='preference' for r in v6),
                       reactive_output_contract_changed=arm in TARGETED,
                       comparison='identical_after_reversing_control_output_instruction_and_normalizing_verified_task_ids'
                       if arm in TARGETED else 'identical_after_normalizing_verified_task_ids'))
result=dict(result='PASS_ENGINEERING_INPUT_AND_CONTROLLER_COMPATIBILITY', fixtures=review,
            limitation='Deterministic fixtures do not establish model output distribution equivalence. Mixed revision results are feasibility evidence only.',
            real_model_calls=0)
(HERE/'compatibility-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(result,ensure_ascii=False))
