"""Validate calibration preparation, source and statistical design boundaries."""
from collections import Counter
from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
DRAFT=ROOT/'docs/plans/20261122_g6_calibration_v7'
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.interface import g6_cloud_development as cli
from scripts.prepare_g6_holdout import generate_units

def read(path):
    return json.loads(path.read_text())

path=DRAFT/'development-plan.json'
plan=contract.validate_plan(path)
split=read(DRAFT/plan['split'])
targets=read(DRAFT/plan['targets'])['targets_by_unit']
prior=read(DRAFT/plan['exposure_index'])
pool=read(ROOT/'docs/plans/20261108_g6_holdout_pool_v1/pool.json')
generated,rejections=generate_units(capacity=7,seed=contract.CALIBRATION_SEED,bounds=pool['initial_prior_bounds'],
    excluded_targets=set(prior['target_fingerprints'])|set(prior['holdout_target_fingerprints']),
    excluded_contexts=set(prior['context_fingerprints'])|set(prior['holdout_context_fingerprints']))
assert rejections==0
for expected,unit in zip(generated,split['units'],strict=True):
    assert expected['simulated_target']==targets[unit['unit_id']][unit['user_id']]
    assert expected['context_fingerprints']==unit['context_fingerprints']
    assert expected['adaptation_initial']==unit['adaptation_initial']
    assert expected['evaluation_initial']==unit['evaluation_initial']
fresh_index,_=cli.collect_exposure()
assert not set(fresh_index['target_fingerprints'])&set(fresh_index['holdout_target_fingerprints'])
assert not set(fresh_index['context_fingerprints'])&set(fresh_index['holdout_context_fingerprints'])
assert len(plan['slots'])==35 and Counter(s['unit_id'] for s in plan['slots'])=={u['unit_id']:5 for u in split['units']}
for slot in plan['slots']:
    assert slot['public_execution']['max_frames']==900 and slot['public_execution']['run_limits']['stop_on_unresolved']
    assert contract.execution_config(**slot['public_execution'])['inference_mode']=='offline_contract'
assert plan['binding']['chat_model']=='gpt-5.2' and plan['binding']['generation']['max_retries']==0
assert not any((DRAFT/name).exists() for name in ('authorization.json','runs','batch-started.json'))
command=[sys.executable,'scripts/run_g6_cloud_development.py','execute','--plan',str(path),
         '--authorization',str(DRAFT/'authorization-request.json')]
denied=subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
assert denied.returncode and 'Explicit approval must use the owned authorization.json' in denied.stderr
(HERE/'unapproved-run-denied.log').write_text(denied.stdout+denied.stderr)
assert not (DRAFT/'runs').exists() and not (DRAFT/'batch-started.json').exists()
rationale=read(HERE/'calibration-rationale.json')
assert rationale['independent_units']==7 and rationale['formal_n'] is None
assert rationale['design_grid'][5]['units']==7 and rationale['design_grid'][5]['marginal_95_sd_upper_multiplier']<2
sources=read(HERE/'safety-source-review.json')
assert sources['numeric_safety_margin_selected'] is None
assert all(row['supports_fixed_positive_margin'] is False for row in sources['sources'])
stats=read(HERE/'offline-final/result.json')
assert stats['success'] and stats['run']==612 and stats['blocked_socket_attempts']==0
for name,digest in stats['source_sha256'].items():
    assert contract.sha(ROOT/name)==digest
    destination=HERE/'source-snapshot'/name
    destination.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(ROOT/name,destination)
shutil.copyfile(HERE/'calibration-rationale.json',DRAFT/'calibration-design.json')
files={member.name:contract.sha(member) for member in DRAFT.iterdir() if member.is_file()}
(DRAFT/'preparation-manifest.json').write_text(json.dumps(dict(status='SEALED_PREPARATION_ONLY',model_calls=0,
    plan_sha256=contract.sha(path),files=files,file_count=len(files)),ensure_ascii=False,indent=2)+'\n')
prepared=HERE/'prepared-inputs'
shutil.copytree(DRAFT,prepared)
for member in DRAFT.iterdir():member.chmod(0o444)
draft=read(HERE/'formal-protocol-draft-v2.json')
assert draft['formal_protocol_frozen'] is False and draft['formal_N'] is None and draft['executable'] is False
draft['fields']['source_data_kb_metric_hashes']['value']['application']=plan['source_sha256']
draft['fields']['source_data_kb_metric_hashes']['reason']='v7 application source locked, candidate formal configs remain pending.'
(HERE/'formal-protocol-draft-v2.json').write_text(json.dumps(draft,ensure_ascii=False,indent=2)+'\n')
result=dict(status='PASS_PREPARATION_AND_SCOPE',plan_sha256=contract.sha(path),
    preparation_manifest_sha256=contract.sha(DRAFT/'preparation-manifest.json'),
    slots=35,independent_units=7,budgets=plan['budgets'],seed=contract.CALIBRATION_SEED,
    generation_rejections=0,formal_target_overlap=0,formal_context_overlap=0,
    current_exposed_targets=len(fresh_index['target_fingerprints']),
    current_exposed_contexts=len(fresh_index['context_fingerprints']),
    real_model_calls=0,unauthorized_execution_exit_code=denied.returncode)
(HERE/'plan-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(result))
