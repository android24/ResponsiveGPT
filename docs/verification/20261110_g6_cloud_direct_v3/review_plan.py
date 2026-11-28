"""Review v3 scope, unchanged inputs and the live network preflight."""
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT/'src'),str(ROOT)]
from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.interface import g6_cloud_development as cli
from responsivegpt.infrastructure.atomic_io import atomic_json

v2 = ROOT/'docs/plans/20261109_g6_cloud_development_v2'
v3 = ROOT/'docs/plans/20261110_g6_cloud_development_v3'
old = json.loads((v2/'development-plan.json').read_text())
plan = contract.validate_plan(v3/'development-plan.json')
assert all(plan[k] == old[k] for k in old if k not in ('schema_version','source_sha256','execution_path','binding'))
assert all(plan['binding'][k] == v for k,v in old['binding'].items() if k != 'chat_endpoint')
for member in (plan['split'],plan['targets'],plan['exposure_index'],'run-manifest.csv'):
    assert (v2/member).read_bytes() == (v3/member).read_bytes()
assert not any((v3/n).exists() for n in ('runs','authorization.json','batch-started.json'))
preflight = json.loads((HERE/'live-preflight.json').read_text())
assert preflight['plan_sha256'] == contract.sha(v3/'development-plan.json')
assert preflight['cloud_gateway']['url'] == contract.G6_BASE_URL+'/chat/completions'
assert preflight['cloud_gateway']['metadata_only'] and preflight['model_calls'] == 0
assert preflight['local_embedding']['digest'] == plan['binding']['embedding_digest']
index, _ = cli.collect_exposure()
split = json.loads((v3/plan['split']).read_text())
targets = {u['target_fingerprint'] for u in split['units']}
groups = {g for u in split['units'] for g in u['context_fingerprints']}
assert len(targets) == 2 and len(groups) == 6
assert not targets.intersection(index['holdout_target_fingerprints'])
assert not groups.intersection(index['holdout_context_fingerprints'])
assert targets.issubset(index['target_fingerprints'])
result = dict(plan_sha256=preflight['plan_sha256'],fixed_units=2,slots=10,
    historical_development_input_reuse=True,formal_holdout_overlap=0,
    latest_declared_raw_sources=len(index['owned_sources']),
    sdk_and_probe_transport='HTTPS direct, verified TLS, no redirects, 5 s connect per address',
    endpoint_key='G6_JIEKOU_BASE_URL',endpoint=contract.G6_BASE_URL,old_plan_consumed=True,
    prior_unresolved_reserved_tokens=14387,new_inference_requests=0,formal_N=None)
atomic_json(HERE/'plan-content-review.json',result)
print(json.dumps(result))
