"""Reconcile the registered five-slot comparison with the actual candidate receipts."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(HERE.parent / '20261126_g6_window_writer_shadow_v1'))
from window_writer import replay_window
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.application.g6_window_candidate import METHOD
from review_live import read, sha, db_read

review = read(HERE / 'live-content-review.json')
raw = HERE / 'raw'
full = next(row for row in review['records'] if row['arm'] == 'full')
root = raw / 'runs' / full['slot_id']
report = {'status': full['batch_status'], 'matched_unit_count': 1, 'candidate_method': METHOD}
if (root/'candidate-binding.json').is_file():
    binding = read(root/'candidate-binding.json')
    entry = read(root/'candidate-entry.json')
    assert binding['run_id'] == entry['run_id'] and binding['method_hash'] == METHOD
if (root/'candidate-windows.json').is_file():
    packet = read(root/'candidate-windows.json')
    assert packet['run_id'] == binding['run_id'] and packet['method_hash'] == METHOD
    assert packet['inputs'].keys() == packet['qualifications'].keys()
    classifications = {}
    for key, data in packet['inputs'].items():
        result = replay_window(data['capsule'],data['window'],data['feedback'],data['owner'])
        q = packet['qualifications'][key]
        assert q['input_hash'] == content_hash(data) and q['result'] == result
        assert q['result_hash'] == content_hash(result) and q['method_hash'] == METHOD
        classifications[key] = result.get('status')
    assert read(root/'summary.json')['candidate_evidence']['receipt_sha256'] == content_hash(packet)
    report.update(window_count=len(classifications), window_status_by_feedback=classifications)
if (root/'preferences.sqlite').is_file():
    with db_read(root/'preferences.sqlite') as db:
        report['feedback_statuses'] = dict(db.execute('SELECT status, count(*) FROM feedback GROUP BY status'))
        report['persistent_updates'] = db.execute('SELECT count(*)-1 FROM versions').fetchone()[0]
if full['batch_status'] == 'COMPLETED':
    assert (root/'candidate-windows.json').is_file()
    summary = read(root/'summary.json')
    assert summary['frozen_store_unchanged'] and summary['frozen_state_checks'] == 300
    report['frozen_checks'] = summary['frozen_state_checks']
def frozen(row):
    return row['trajectory']['frozen'] if 'trajectory' in row else row['declared_missing_frozen']
def observed(row):
    outcome = frozen(row)
    return outcome['value'] if row['batch_status']=='COMPLETED' and outcome['status']=='observed' else None
comparisons = []
for other in review['records']:
    if other['arm'] == 'full':
        continue
    a,b = observed(full),observed(other)
    fa,fb = frozen(full)['identification_interval'],frozen(other)['identification_interval']
    comparisons.append(dict(control=other['arm'],observed_pair=a is not None and b is not None,
        full_minus_control=a-b if a is not None and b is not None else None,
        identification_interval=[fa[0]-fb[1],fa[1]-fb[0]] if fa is not None and fb is not None else None))
out = dict(plan_sha256=review['plan_sha256'],full=report,paired_frozen_loss=comparisons,
           observed_pair_count=sum(c['observed_pair'] for c in comparisons),independent_development_units=1,
           formal_N=None,formal_decision='NO_GO_FORMAL_CURRENT_EVIDENCE',claims='NOT_EVALUATED')
(HERE/'candidate-review.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps(out))
