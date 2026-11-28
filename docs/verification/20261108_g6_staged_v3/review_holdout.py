"""Audit unused pool against live declared exposures plus calibration controls."""
import gzip,hashlib,json,sys,subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];POOL=ROOT/'docs/plans/20261108_g6_holdout_pool_v1'
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from scripts.prepare_g6_holdout import collect_exposure,environment_fingerprint,target_fingerprint
from responsivegpt.domain.preference_state import PARAMETERS


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    manifest=json.loads((POOL/'manifest.json').read_text());pool=json.loads((POOL/'pool.json').read_text())
    assert sha(POOL/'manifest.json')=='174e21f207236f724325b9734c923b522bbbd08975c7800d31715913b1bb7cc2'
    for name,want in manifest['files'].items():assert sha(POOL/name)==want
    assert {str(p.relative_to(POOL)) for p in POOL.rglob('*') if p.is_file()}==set(manifest['files'])|{'manifest.json'}
    for name,want in pool['source_sha256'].items():assert sha(ROOT/name)==want
    assert pool['capacity']==256 and pool['formal_N'] is None and pool['executed_units']==pool['model_calls']==0
    targets,contexts,live=collect_exposure(HERE/'development/development-split.json')
    # rg's normal inventory omits ignored run outputs. Keep the original pool
    # index unchanged, but audit every local selected-task raw target explicitly.
    all_paths=subprocess.run(['rg','--files','--hidden','--no-ignore','docs/verification','-g','targets.json'],
        cwd=ROOT,capture_output=True,text=True,check=True).stdout.splitlines()
    complete_sources=[]
    for name in sorted(all_paths):
        target_path=ROOT/name;data=json.loads(target_path.read_text());config=target_path.parent.parent/'config.json'
        cfg=json.loads(config.read_text())
        targets.update(target_fingerprint(v) for v in data['targets'].values())
        contexts.update(environment_fingerprint(p,cfg['initial']) for p in cfg['programs'])
        source=dict(path=name,sha256=sha(target_path),config_path=str(config.relative_to(ROOT)),config_sha256=sha(config))
        study_path=config.parent/'study.json'
        if study_path.is_file():
            study=json.loads(study_path.read_text())
            contexts.add(environment_fingerprint('pulse',study['evaluation_initial']))
            source.update(study_path=str(study_path.relative_to(ROOT)),study_sha256=sha(study_path))
        complete_sources.append(source)
    original=json.loads((POOL/'exposure-index.json').read_text())
    for source in original['prior_sources']:
        assert sha(ROOT/source['path'])==source['sha256'] and sha(ROOT/source['config_path'])==source['config_sha256']
    supplemental=[]
    v1=ROOT/'docs/verification/20261108_g6_development_v1/metric-calibration.json'
    for case in json.loads(v1.read_text())['cases']:
        for key in ('first_target','second_target'):targets.add(target_fingerprint(case[key]))
        obs=case['executed']['observation']
        initial={k:obs[k] for k in ('ego_speed_mps','lead_speed_mps','gap_m','previous_accel_mps2')}
        contexts.add(environment_fingerprint('constant',initial))
    supplemental.append(dict(path=str(v1.relative_to(ROOT)),sha256=sha(v1),role='v1 independent numeric calibration targets and initial contexts'))
    v2=ROOT/'docs/verification/20261108_g6_development_v2/metric-calibration.json'
    for fixture in json.loads(v2.read_text())['fixtures']:
        base=fixture['base_target'];targets.add(target_fingerprint(base))
        for other in fixture['comparisons']:targets.add(target_fingerprint(dict(base,**{other['dimension']:other['target']})))
    raw=ROOT/'docs/verification/20261108_g6_development_v2/calibration-trajectories.jsonl.gz'
    with gzip.open(raw,'rt') as f:
        for line in f:
            item=json.loads(line);row=item['execution']
            if row['outcome']['before']['local_frame']==0:
                episode=int(item['episode_id'].split(':')[1]);initial={k:row['observation'][k] for k in ('ego_speed_mps','lead_speed_mps','gap_m','previous_accel_mps2')}
                contexts.add(environment_fingerprint(('constant','brake_recover')[episode],initial))
    supplemental.extend([dict(path=str(v2.relative_to(ROOT)),sha256=sha(v2),role='v2 quiet and observable calibration target controls'),
        dict(path=str(raw.relative_to(ROOT)),sha256=sha(raw),role='v2 actual calibration initial contexts')])
    complete_index=dict(scope='All local selected-task raw targets including ignored runs, W0/planned inputs and declared calibration controls',
        owned_sources=complete_sources,supplemental_calibration_sources=supplemental,
        target_fingerprints=sorted(targets),context_fingerprints=sorted(contexts),
        original_pool_index_not_rewritten=True,model_outcome_based_filter=False)
    (HERE/'exposure-index-complete.json').write_text(json.dumps(complete_index,ensure_ascii=False,indent=2)+'\n')
    candidate_targets=set();candidate_contexts=set()
    for entry in pool['ordered_units']:
        path=POOL/entry['path'];assert sha(path)==entry['sha256'];unit=json.loads(path.read_text())
        assert unit['executed'] is False and unit['model_outputs_observed'] is False
        z=target_fingerprint(unit['simulated_target']);assert z==unit['target_fingerprint']==entry['target_fingerprint']
        for dimension,value in unit['simulated_target'].items():assert PARAMETERS[dimension][0]<=value<=PARAMETERS[dimension][1]
        groups=[environment_fingerprint(p,unit['adaptation_initial']) for p in ('constant','brake_recover')]
        groups.append(environment_fingerprint('pulse',unit['evaluation_initial']))
        assert groups==unit['context_fingerprints']==entry['context_fingerprints'] and len(set(groups))==3
        assert z not in targets and z not in candidate_targets
        assert not(set(groups)&contexts) and not(set(groups)&candidate_contexts)
        candidate_targets.add(z);candidate_contexts.update(groups)
    assert len(candidate_targets)==256 and len(candidate_contexts)==768
    # Runtime data belongs only to the four exposed development targets/contexts.
    for path in (HERE/'development/configs').glob('*.json'):
        cfg=json.loads(path.read_text());data=json.loads(Path(cfg['targets_path']).read_text())
        assert all(target_fingerprint(v) not in candidate_targets for v in data.values())
        groups=[environment_fingerprint(p,cfg['execution']['initial']) for p in ('constant','brake_recover')]
        groups.append(environment_fingerprint('pulse',cfg['evaluation_initial']))
        assert not(set(groups)&candidate_contexts)
    result=dict(result='PASS_UNUSED_CANDIDATE_POOL_AND_SPLIT_INDEPENDENCE',pool_manifest_path=str((POOL/'manifest.json').relative_to(ROOT)),
        pool_manifest_sha256=sha(POOL/'manifest.json'),pool_members=len(manifest['files']),capacity=256,formal_N=None,
        distinct_target_vectors=256,distinct_context_groups=768,executed_formal_units=0,model_calls=0,
        generation_exposure_sources=len(original['prior_sources']),post_development_exposure_sources=len(live['prior_sources']),
        all_including_ignored_exposure_sources=len(complete_sources),
        complete_exposure_index_sha256=sha(HERE/'exposure-index-complete.json'),
        reviewed_exposed_target_vectors=len(targets),reviewed_exposed_context_groups=len(contexts),
        target_overlap=0,context_overlap=0,source_sha256=pool['source_sha256'],
        supplemental_calibration_sources=supplemental,
        exposure_supplement_note='Original generation index used normal rg, omitting ignored outputs. This immutable sidecar uses --hidden --no-ignore and adds calibration controls. All 256 candidates remain disjoint; pool bytes/seed/order were not regenerated or changed, and no model outputs were used to select them.',
        independence_basis=pool['independent_unit'],generalization_scope=pool['generalization_scope'],
        initial_prior_basis=original['initial_prior_basis'],initial_prior_bounds=pool['initial_prior_bounds'],
        prefix_selection_policy=pool['selection_policy'],formal_protocol_frozen=False,
        limitation='Sealed unused candidate universe and fixed prefix, not final N/model/run/budget manifest or scientific support.')
    (HERE/'holdout-independence-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('source_sha256','supplemental_calibration_sources','initial_prior_bounds','prefix_selection_policy','independence_basis','generalization_scope','exposure_supplement_note','initial_prior_basis','limitation')}))


if __name__=='__main__':main()
