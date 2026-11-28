"""Check exact scope, prior exposure and approximate capacity against real pilot ledgers."""
from collections import defaultdict
import json
import math
import sqlite3
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]
from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.interface import g6_cloud_development as cli
from responsivegpt.infrastructure.atomic_io import atomic_json
from scripts.prepare_g6_holdout import target_fingerprint, environment_fingerprint

old = ROOT / 'docs/plans/20261109_g6_cloud_development_v1'
new = ROOT / 'docs/plans/20261109_g6_cloud_development_v2'
path = new / 'development-plan.json'
plan = contract.validate_plan(path)
original = json.loads((old / path.name).read_text())
assert all(v == original[k] for k, v in plan.items()
           if k not in ('schema_version', 'source_sha256', 'execution_path'))
assert not any((new / x).exists() for x in ('runs', 'authorization.json', 'batch-started.json'))
index, _ = cli.collect_exposure()
units = json.loads((new / plan['split']).read_text())['units']
targets = {u['target_fingerprint'] for u in units}
groups = {g for u in units for g in u['context_fingerprints']}
assert len(targets) == 2 and len(groups) == 6
assert not targets.intersection(index['holdout_target_fingerprints'])
assert not groups.intersection(index['holdout_context_fingerprints'])
# Check actual raw exposures separately from byte-identical unused draft aliases.
for source in index['owned_sources']:
    declared = json.loads((ROOT / source['path']).read_text())['targets']
    assert not targets.intersection(target_fingerprint(v) for v in declared.values())
    cfg = json.loads((ROOT / source['config_path']).read_text())
    exposed = {environment_fingerprint(p, cfg['initial']) for p in cfg['programs']}
    if 'study_path' in source:
        s = json.loads((ROOT / source['study_path']).read_text())
        exposed.add(environment_fingerprint('pulse', s['evaluation_initial']))
    assert not groups.intersection(exposed)
aliases = []
for source in index['prepared_sources']:
    q = ROOT / source['path']
    data = json.loads(q.read_text())
    split = json.loads((q.parent / data['split']).read_text())
    overlap = any(u['target_fingerprint'] in targets or groups.intersection(u['context_fingerprints'])
                  for u in split['units'])
    if overlap:
        assert source['split_sha256'] == plan['split_sha256']
        assert source['targets_sha256'] == plan['targets_sha256']
        aliases.append(source['path'])

pilot = ROOT / 'docs/verification/20261108_cloud_pilot_v1'
manifest = json.loads((pilot / 'manifest.json').read_text())
samples = defaultdict(list)
ledgers = []
for db_path in sorted((pilot / 'contract_fix_v3/runs').glob('*/requests.sqlite')):
    rel = str(db_path.relative_to(pilot))
    sha = contract.sha(db_path)
    assert manifest['files'][rel] == sha
    ledgers.append(dict(path=str(db_path.relative_to(ROOT)), sha256=sha))
    with sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True) as db:
        for context, state, usage, latency, reserve, response in db.execute(
            'SELECT context,state,usage,latency_ms,reservation,response FROM attempts'
        ):
            if context == 'retrieval':
                assert state == 'parsed' and usage is None
                local = json.loads(json.loads(response)['http_text'])
                assert local['embedding'] and 'prompt_eval_count' not in local
            samples[context].append((latency, json.loads(usage)['total_tokens'] if usage else 0,
                                     reserve if usage is None else 0, state))
assert len(ledgers) == 2 and len(samples['retrieval']) == 132
telemetry = {}
for context, values in samples.items():
    latency = sorted(row[0] for row in values)
    telemetry[context] = dict(attempts=len(values), mean_latency_ms=statistics.mean(latency),
        p95_latency_ms=latency[math.ceil(.95*len(latency))-1],
        mean_known_tokens=statistics.mean(r[1] for r in values),
        mean_unmetered_reservation=statistics.mean(r[2] for r in values),
        invalid_responses=sum(r[3] == 'invalid_response' for r in values))
fixture = json.loads((HERE / 'raw-content-review.json').read_text())
projections = []
for run in fixture['runs']:
    counts = run['contexts']
    projected = dict(arm=run['arm'], fixture_attempts=sum(counts.values()),
        projected_service_seconds=sum(count*telemetry[k]['mean_latency_ms']/1000 for k,count in counts.items()),
        sum_of_per_context_p95_seconds=sum(count*telemetry[k]['p95_latency_ms']/1000 for k,count in counts.items()),
        projected_known_plus_reserved_tokens=round(sum(count*(telemetry[k]['mean_known_tokens']+
            telemetry[k]['mean_unmetered_reservation']) for k,count in counts.items())))
    projections.append(projected)
result = dict(plan_sha256=contract.sha(path), raw_exposure_files=len(index['owned_sources']),
    prepared_aliases=aliases, raw_target_or_context_overlap=0, formal_overlap=0,
    unique_development_targets=2, unique_development_contexts=6,
    pilot_ledgers=ledgers, prior_local_vectors_missing_token_count=132, telemetry=telemetry,
    capacity_scenarios=projections, formal_N=None, real_calls_this_review=0,
    limitations=['Count-scaled two-pilot telemetry. This is neither a batch percentile nor a charge forecast.',
                 'Full-history prompts and current provider latency can be larger. The 1800 s watchdog and first-stop rule apply.',
                 'Two independent units support feasibility and accounting diagnostics. No variance or formal decision threshold is inferred.'])
atomic_json(HERE / 'plan-content-review.json', result)
print(json.dumps({k: result[k] for k in ('raw_exposure_files', 'prepared_aliases', 'capacity_scenarios')}))
