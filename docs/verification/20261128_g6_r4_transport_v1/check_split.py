"""Reconstruct the development split under both exposure snapshots without reserving any unit."""
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from scripts.prepare_g6_holdout import generate_units, target_fingerprint
from responsivegpt.application import g6_window_candidate as candidate
from responsivegpt.interface.g6_cloud_development import POOL

def read(p):
    return json.loads(p.read_bytes())

raw=HERE.parent/'20261128_g6_r4_cloud_live_v2/raw'
snapshots=[raw/'exposure-index.json', ROOT/'docs/verification/20261109_g6_cloud_entry_v1/offline-final/fixtures/g6_cloud_raw/full_history_direct/declared-inputs/exposure-index.json']
pool=read(POOL/'pool.json')
target_pool={r['target_fingerprint'] for r in pool['ordered_units']}
context_pool={c for r in pool['ordered_units'] for c in r['context_fingerprints']}
declared=read(raw/'development-split.json')['units'][0]
target=target_fingerprint(read(raw/'evaluation-inputs.json')['targets_by_unit'][declared['unit_id']][declared['user_id']])
checks=[]
for snapshot in snapshots:
    exp=read(snapshot)
    targets=set(exp['target_fingerprints'])|target_pool
    contexts=set(exp['context_fingerprints'])|context_pool
    units,rejections=generate_units(capacity=1,seed=candidate.SEED,bounds=pool['initial_prior_bounds'],excluded_targets=targets,excluded_contexts=contexts)
    unit=units[0]
    assert rejections==0 and unit['target_fingerprint']==target and unit['context_fingerprints']==declared['context_fingerprints']
    assert target not in targets and not set(declared['context_fingerprints'])&contexts
    checks.append({'source':str(snapshot.relative_to(ROOT)), 'same_original_unit':True, 'prior_targets':len(exp['target_fingerprints']),'prior_contexts':len(exp['context_fingerprints'])})
print(json.dumps({'pool_units':len(target_pool),'formal_units_used':0,'new_sampled_target_or_context':False,'checks':checks},indent=2))
