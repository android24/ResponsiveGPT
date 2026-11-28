"""Compute the current development coverage and identified differences."""
from collections import Counter
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BUNDLES = (
    ('20261110_g6_cloud_live_v3','0be9ac432e55043cfaa26fde5bc1b88d86700d8332731d66e60f3eb5bd604f03'),
    ('20261110_g6_cloud_live_v4','c020b8f648d2b5914d72ecbe5131cd348700b5643967b5eb33654aa617ba3e4e'),
    ('20261111_g6_cloud_live_v5','fbf482687f6fc200b07f127d32e3de0434a0b33f54a6e29ac5e6f34d369f01a2'),
)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    return json.loads(path.read_text())

units = {}
refs = []
for name, fingerprint in BUNDLES:
    directory = ROOT/'docs/verification'/name
    manifest = directory/'manifest.json'
    assert sha(manifest) == fingerprint
    path = directory/'live-content-review.json'
    assert sha(path) == read(manifest)['files'][path.name]
    refs.append(dict(path=str(path.relative_to(ROOT)), sha256=sha(path)))
    for record in read(path)['records']:
        if record['batch_status'] == 'NOT_STARTED_BATCH_STOP':
            continue
        arms = units.setdefault(record['unit_id'], {})
        assert record['arm'] not in arms
        trajectory = record['trajectory']
        frozen = trajectory['frozen']
        arms[record['arm']] = dict(slot=record['slot_id'], batch=name, status=record['batch_status'],
                                   frames=trajectory['frames'], frozen_status=frozen['status'],
                                   value=frozen['value'], interval=frozen['identification_interval'],
                                   safety=frozen['safety'])

comparisons = {}
states = Counter()
for unit, arms in sorted(units.items()):
    assert len(arms) == 5
    full_lower, full_upper = arms['full']['interval']
    contrasts = {}
    for arm, entry in arms.items():
        states[entry['status']]+=1
        if arm == 'full':
            continue
        lower, upper = entry['interval']
        contrasts[arm] = dict(full_minus_control=[full_lower-upper,full_upper-lower],
                              status='observed' if entry['frozen_status']=='observed' else 'bounded')
    comparisons[unit] = contrasts
assert states == {'COMPLETED':6, 'FAILED':4}
report = dict(source_evidence=refs, original_slot_status=states, units=units,
              full_minus_control_development_intervals=comparisons,
              paired_5_arm_units=0, formal_N=None, delta_star=None, safety_margin=None,
              scope='Development diagnostics. Identification bounds describe missing outcomes, not sampling confidence intervals.')
(HERE/'development-coverage.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(original_slot_status=states, paired_5_arm_units=0)))
