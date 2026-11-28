"""Seal an unused candidate universe and prefix rule, not a formal sample size/run."""
import argparse,datetime,hashlib,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'));sys.dont_write_bytecode=True
from responsivegpt.domain.preference_state import PARAMETERS,content_hash
from responsivegpt.application.longitudinal_risk import context_group_id

VERSION='g6_unused_target_context_pool_v1'
CAPACITY=256  # storage/design capacity only, never a power-based sample size


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def target_fingerprint(values):
    if set(values)!=set(PARAMETERS):raise ValueError('Full three-coordinate target required')
    return content_hash({k:float(values[k]) for k in PARAMETERS})


def environment_fingerprint(program,initial):
    # Integer/float spelling, a seed or a renamed user cannot make a new group.
    return context_group_id(program,{k:float(v) for k,v in initial.items()})


def uniform(seed,index,label,low,high):
    u=int.from_bytes(hashlib.sha256(f'{seed}|{index}|{label}'.encode()).digest()[:8],'big')/2**64
    return round(low+(high-low)*u,6)


def collect_exposure(development_split):
    targets=set();contexts=set();sources=[]
    paths=subprocess.run(['rg','--files','docs/verification','-g','targets.json'],cwd=ROOT,text=True,capture_output=True,check=True).stdout.splitlines()
    for name in sorted(paths):
        path=ROOT/name;data=json.loads(path.read_text())
        for values in data['targets'].values():targets.add(target_fingerprint(values))
        config=path.parent.parent/'config.json'
        if not config.is_file():raise ValueError('Declared longitudinal run is missing its context config')
        cfg=json.loads(config.read_text())
        for program in cfg['programs']:contexts.add(environment_fingerprint(program,cfg['initial']))
        sources.append(dict(path=name,sha256=sha(path),config_path=str(config.relative_to(ROOT)),config_sha256=sha(config)))
    w0=ROOT/'docs/plans/20261028_execution/contracts/20261107_w0_v1/prior-exposure-manifest.json'
    for item in json.loads(w0.read_text())['development_instances']:
        initial=dict(item['initial']);initial['previous_accel_mps2']=initial.pop('a_prev_mps2')
        contexts.add(environment_fingerprint(item['program_id'],initial))
    targets.add(target_fingerprint({k:p[2] for k,p in PARAMETERS.items()}))
    data=json.loads(development_split.read_text());initials=[]
    for unit in data['units']:
        targets.add(unit['target_sha256'])
        for program in ('constant','brake_recover'):contexts.add(environment_fingerprint(program,unit['adaptation_initial']))
        contexts.add(environment_fingerprint('pulse',unit['evaluation_initial']))
        initials.extend([unit['adaptation_initial'],unit['evaluation_initial']])
    bounds={k:[min(float(i[k]) for i in initials),max(float(i[k]) for i in initials)] for k in initials[0]}
    return targets,contexts,dict(version=VERSION,prior_sources=sources,w0_manifest=dict(path=str(w0.relative_to(ROOT)),sha256=sha(w0)),
        planned_development_split=dict(path=str(development_split.relative_to(ROOT)),sha256=sha(development_split)),
        excluded_target_fingerprints=sorted(targets),excluded_context_fingerprints=sorted(contexts),
        initial_prior_bounds=bounds,initial_prior_basis='Coordinate envelope of all registered adaptation/evaluation inputs; no performance or feasibility filtering',
        limitations='Only generated longitudinal simulation. Legacy recordings remain development/excluded; no unseen-real-recording or unseen-program-family claim.')


def generate_units(*,capacity,seed,bounds,excluded_targets,excluded_contexts):
    used_targets=set(excluded_targets);used_contexts=set(excluded_contexts);units=[];rejections=0;index=0
    while len(units)<capacity:
        index+=1
        if index>capacity*100:raise RuntimeError('Cannot construct a disjoint finite pool')
        target={k:uniform(seed,index,'target:'+k,p[0],p[1]) for k,p in PARAMETERS.items()}
        initial={stage:{k:uniform(seed,index,stage+':'+k,*limits) for k,limits in bounds.items()} for stage in ('adaptation','evaluation')}
        zhash=target_fingerprint(target)
        groups=[environment_fingerprint(p,initial['adaptation']) for p in ('constant','brake_recover')]+[environment_fingerprint('pulse',initial['evaluation'])]
        if zhash in used_targets or any(g in used_contexts for g in groups) or len(set(groups))!=3:
            rejections+=1;continue
        unit_id='formal-candidate-'+str(len(units)+1).zfill(4)
        units.append(dict(unit_id=unit_id,simulated_target=target,target_fingerprint=zhash,
            adaptation_initial=initial['adaptation'],evaluation_initial=initial['evaluation'],
            adaptation_programs=['constant','brake_recover'],evaluation_program='pulse',
            context_fingerprints=groups,executed=False,model_outputs_observed=False))
        used_targets.add(zhash);used_contexts.update(groups)
    return units,rejections


def prepare(output,development_split):
    output.mkdir(parents=True,exist_ok=False)
    targets,contexts,exposure=collect_exposure(development_split)
    seed='ResponsiveGPT|G6|unused-holdout-v1|20261108'
    units,rejections=generate_units(capacity=CAPACITY,seed=seed,bounds=exposure['initial_prior_bounds'],excluded_targets=targets,excluded_contexts=contexts)
    (output/'units').mkdir()
    ordered=[]
    for unit in units:
        path=output/'units'/(unit['unit_id']+'.json');path.write_text(json.dumps(unit,ensure_ascii=False,indent=2)+'\n')
        ordered.append(dict(unit_id=unit['unit_id'],path=str(path.relative_to(output)),sha256=sha(path),
            target_fingerprint=unit['target_fingerprint'],context_fingerprints=unit['context_fingerprints']))
    (output/'exposure-index.json').write_text(json.dumps(exposure,ensure_ascii=False,indent=2)+'\n')
    pool=dict(version=VERSION,scope='SEALED_UNUSED_FORMAL_CANDIDATE_UNIVERSE_NOT_AN_EXECUTION_MANIFEST',
        seed=seed,capacity=CAPACITY,capacity_is_not_sample_size=True,formal_N=None,formal_protocol_frozen=False,
        selection_policy='First N ordered units identically for all methods. N must be frozen from independent development variance/precision before any formal execution. No reordering or replacement based on outcomes.',
        capacity_rule='If justified N exceeds capacity, do not run: version/review an unused extension before formal results exist.',
        independent_unit='one newly sampled three-dimensional simulated target plus adaptation/evaluation initial-state pair; all methods share the same unit',
        generalization_scope='new target/context instances inside registered input-coordinate envelope and known simulator program families; not new humans or real recordings',
        target_prior={k:[p[0],p[1]] for k,p in PARAMETERS.items()},initial_prior_bounds=exposure['initial_prior_bounds'],
        no_outcome_or_feasibility_filter=True,overlap_rejections_only=rejections,ordered_units=ordered,
        source_sha256={str(p.relative_to(ROOT)):sha(p) for p in [Path(__file__).resolve(),ROOT/'src/responsivegpt/domain/preference_state.py',ROOT/'src/responsivegpt/application/longitudinal_risk.py']},
        exposure_index_sha256=sha(output/'exposure-index.json'),executed_units=0,model_calls=0)
    (output/'pool.json').write_text(json.dumps(pool,ensure_ascii=False,indent=2)+'\n')
    (output/'README.md').write_text('# 未使用正式候选组合池\n\n256是封存容量，不是正式样本量；N尚未确定。按pool.json预定前缀规则选择，所有方法使用相同单位；不得按任何正式结果重排、换样或补成成功。\n\n目标、适配/评价初态独立于模型输出生成。初态分布只由已登记开发输入坐标包络确定，包含原开发低间距端点；目标覆盖W0三维范围。没有按可行性/效果筛样。当前零模型调用、零轨迹执行、零正式结果。\n\n本池不是执行manifest，现有开发入口拒绝其scope。正式N、具体模型/预算、run IDs与完整协议仍须G6冻结；当前不允许进入G7。范围只是在已知仿真程序族内的新目标/初态组合，不表示未见真人/真实recording或新程序族。\n')
    files={str(p.relative_to(output)):sha(p) for p in sorted(output.rglob('*')) if p.is_file()}
    manifest=dict(schema_version=VERSION+':manifest',status='SEALED_UNUSED',sealed_at=datetime.datetime.now().astimezone().isoformat(),
        files=files,file_count=len(files),capacity=CAPACITY,formal_N=None,model_calls=0,executed_units=0)
    mp=output/'manifest.json';mp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    for name,want in files.items():assert sha(output/name)==want
    for p in sorted(output.rglob('*'),key=lambda p:len(p.parts),reverse=True):p.chmod(0o444 if p.is_file() else 0o555)
    output.chmod(0o555)
    print(json.dumps(dict(result='SEALED_UNUSED_POOL',capacity=CAPACITY,formal_N=None,executed_units=0,
        excluded_target_count=len(targets),excluded_context_count=len(contexts),overlap_rejections=rejections,
        manifest_sha256=sha(mp),members=len(files))))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--development-split',type=Path,required=True);args=parser.parse_args()
    prepare(args.output_dir.resolve(),args.development_split.resolve())
