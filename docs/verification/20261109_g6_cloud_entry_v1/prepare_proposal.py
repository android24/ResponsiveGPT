"""Record early fixture exposure, then prepare a fresh explicit cloud namespace."""
import hashlib,json,socket,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
def deny(*a,**k):raise AssertionError('Preparation has no network permission')
socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
from scripts.prepare_g6_holdout import generate_units,environment_fingerprint
from responsivegpt.interface import g6_cloud_development as cli
from responsivegpt.infrastructure.atomic_io import atomic_json

def main():
    pool=json.loads((cli.POOL/'pool.json').read_text())
    old_seed='ResponsiveGPT|G6|representative-development-v1|20261109'
    units,rejected=generate_units(capacity=1,seed=old_seed,bounds=pool['initial_prior_bounds'],excluded_targets=set(),excluded_contexts=set())
    assert rejected==0;unit=units[0]
    packet=json.loads((HERE/'targeted-fixtures-02/preference/g6_cloud_actual_sdk_fixture_900.json').read_text())
    graph=packet['summary']['study_graph']
    assert graph['phases'][0]['context_groups']==unit['context_fingerprints'][:2]
    assert graph['evaluation_initial']==unit['evaluation_initial'] and graph['phases'][1]['context_groups']==unit['context_fingerprints'][2:]
    # The first two harness runs predated fixture-only namespace isolation. Their
    # full raw run directory was not retained; reconstruct only declared inputs
    # from the unchanged deterministic generator, NOT trajectories/model results.
    out=HERE/'early-declared-input-exposure';out.mkdir()
    atomic_json(out/'config.json',dict(initial=unit['adaptation_initial'],programs=['constant','brake_recover','pulse'],
        provenance='RECONSTRUCTED_DECLARED_INPUT_EXPOSURE_NOT_ORIGINAL_RAW_EXECUTION',seed=old_seed))
    atomic_json(out/'study.json',dict(evaluation_initial=unit['evaluation_initial']))
    (out/'evaluation').mkdir()
    atomic_json(out/'evaluation/targets.json',dict(targets={'controlled-dev-cloud-v1-0001':unit['simulated_target']},
        provenance='Same deterministic input used by targeted-01/02 before fixture-only namespace isolation; not a replacement raw execution artifact'))
    atomic_json(out/'provenance.json',dict(original_fixture_logs=['targeted-01.json','targeted-01.log','targeted-02.json','targeted-02.log'],
        original_full_raw_retained=False,reconstruction_scope='Declared deterministic inputs only; context graph matched to retained original capsule',
        source_generator_sha256=cli.contract.sha(ROOT/'scripts/prepare_g6_holdout.py'),target_fingerprint=unit['target_fingerprint'],context_fingerprints=unit['context_fingerprints']))
    # Sampling namespace is an explicit data-preparation parameter. This public
    # module variable is assigned openly here; validators, budgets and execution
    # functions remain unchanged. The exact value is written into the split.
    cli.SEED='ResponsiveGPT|G6|representative-cloud-development-v1|20261109'
    result=cli.prepare(ROOT/'docs/plans/20261109_g6_cloud_development_v1',units=2)
    result.update(preparation_command=sys.argv,explicit_sampling_namespace=cli.SEED,
        namespace_reason='Avoid inputs already used in early engineering fixtures; no real model outputs or feasibility filtering were used')
    atomic_json(HERE/'preparation-result.json',result)
    print(json.dumps(result))
if __name__=='__main__':main()
