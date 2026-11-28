"""Prepare/execute a finite fresh zero-API adaptation→frozen evaluation study."""
import argparse,csv,hashlib,json,os,signal,socket,subprocess,sys,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'));sys.dont_write_bytecode=True


def deny(*a,**k):raise AssertionError('Staged G6 development is zero API')


def save(path,value):
    from responsivegpt.infrastructure.atomic_io import atomic_json
    atomic_json(path,value)


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_source(output):
    identity=json.loads((output/'identity.json').read_text())
    if identity['scope']!='ZERO_API_STAGED_DEVELOPMENT_ONLY':raise PermissionError('Not a development execution directory')
    for name,want in identity['source_sha256'].items():
        if sha(ROOT/name)!=want:raise PermissionError('Study code drift; do not reissue or relabel')
    if sha(output/'run-manifest.csv')!=identity['manifest_sha256']:raise PermissionError('Study manifest drift')
    return identity


def run_one(path):
    from responsivegpt.application.g6_staged import StagedDevelopmentRunner
    from responsivegpt.evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator
    from responsivegpt.evaluation.staged_preference import score_frozen_phase
    from responsivegpt.domain.preference_state import content_hash
    output=path.parent.parent;check_source(output)
    cfg=json.loads(path.read_text());slot=next(r for r in csv.DictReader((output/'run-manifest.csv').open()) if r['slot_id']==cfg['slot_id'])
    if content_hash(cfg)!=slot['config_sha256'] or sha(cfg['targets_path'])!=slot['targets_sha256']:
        raise PermissionError('Config/target input drift')
    targets=json.loads(Path(cfg['targets_path']).read_text())
    runner=StagedDevelopmentRunner(cfg['run_root'],cfg['execution'],targets,arm=cfg['arm'],evaluation_initial=cfg['evaluation_initial'])
    try:
        summary=runner.run();rows=[dict(source_frame=f,**r) for f,r in runner.store.rows('outcome')]
        user=cfg['execution']['users'][0]
        with runner.session.committer.store.connection() as db:
            state=runner.session.committer.store.load(user,db).to_dict()
            feedback=[dict(r) for r in db.execute('SELECT feedback_id,status FROM feedback ORDER BY feedback_id')]
        adaptation=FixedWindowPreferenceEvaluator(targets,initial_gap_m=cfg['execution']['initial']['gap_m']).score_run(user,[r for r in rows if r['source_frame']<600])
        evaluation=score_frozen_phase(user,rows,targets=targets,initial_gap_m=cfg['evaluation_initial']['gap_m'])
        result=dict(unit_id=cfg['unit_id'],arm=cfg['arm'],run_id=runner.owned.run_id,engineering_only=True,real_network_calls=0,
            summary=summary,adaptation_metric=adaptation,frozen_evaluation_metric=evaluation,final_profile=state,
            learning_feedback_count=len(feedback),freeze_capsule=runner.freeze_capsule)
        save(Path(cfg['run_root'])/'g6-staged-result.json',result)
        return 0 if summary['technical_complete'] else 1
    finally:runner.close()


def prepare(output):
    from responsivegpt.application.g6_staged import VERSION
    from responsivegpt.application.g6_matched_controls_v2 import ARMS
    from responsivegpt.application.longitudinal_risk import context_group_id
    from responsivegpt.domain.preference_state import content_hash
    output.mkdir(parents=True,exist_ok=False)
    gate=subprocess.run([sys.executable,'scripts/check_route_acceptance.py','--before','G6'],cwd=ROOT,capture_output=True,text=True)
    (output/'prepare-gate.json').write_text(gate.stdout)
    if gate.returncode:raise RuntimeError('G6 prerequisite failed')
    units=[('dev-01',(15.3,18.2,41.7),(2.7,1.,23.),(17.1,19.4,53.3)),
           ('dev-02',(18.4,20.3,56.2),(1.4,2.4,25.),(16.6,21.2,58.7)),
           ('dev-03',(20.2,17.4,66.1),(3.1,.8,16.),(18.9,16.8,62.5)),
           ('dev-04',(12.3,15.1,33.4),(2.2,1.8,18.),(13.7,17.3,45.6))]
    fields=('ego_speed_mps','lead_speed_mps','gap_m','previous_accel_mps2');manifest=[];split=[]
    for unit,initial,target,ev in units:
        user='controlled-'+unit;tp=output/'evaluation-inputs'/(unit+'.json');tp.parent.mkdir(exist_ok=True)
        save(tp,{user:dict(zip(('following_margin_s','comfort_jerk_mps3','progress_speed_mps'),target))});tp.chmod(0o444)
        initial=dict(zip(fields,(*initial,0.)));ev=dict(zip(fields,(*ev,0.)))
        split.append(dict(unit_id=unit,target_sha256=content_hash(json.loads(tp.read_text())[user]),
            adaptation_initial=initial,evaluation_initial=ev,
            adaptation_groups=[context_group_id(p,initial) for p in ('constant','brake_recover')],
            evaluation_groups=[context_group_id('pulse',ev)],role='DEVELOPMENT_EXPOSED_NOT_FORMAL_HOLDOUT'))
        for arm in ARMS:
            slot=unit+'__'+arm;p=output/'configs'/(slot+'.json');p.parent.mkdir(exist_ok=True)
            execution=dict(max_frames=900,users=[user],programs=['constant','brake_recover','pulse'],initial=initial,
                update_rule='risk_conditioned' if arm=='full' else 'transparent',reasoning_mode='structured' if arm=='full' else 'direct',
                feedback_program='P1',run_limits=dict(max_attempts=1200,max_tokens=3000000,stop_on_unresolved=True))
            cfg=dict(version=VERSION,slot_id=slot,unit_id=unit,arm=arm,execution=execution,evaluation_initial=ev,
                targets_path=str(tp.resolve()),run_root=str((output/'runs'/slot).resolve()))
            save(p,cfg);p.chmod(0o444)
            manifest.append(dict(slot_id=slot,unit_id=unit,arm=arm,config_path=str(p.relative_to(ROOT)),config_sha256=content_hash(cfg),
                targets_sha256=sha(tp),raw_path=str((output/'runs'/slot).relative_to(ROOT)),max_frames=900,
                adaptation_frames=600,frozen_frames=300,learning_feedback_limit=8,max_attempts=1200,max_tokens=3000000,max_wall_seconds=1200,
                status='PREPARED_ZERO_API_ONLY'))
    with (output/'run-manifest.csv').open('x',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(manifest[0]));writer.writeheader();writer.writerows(manifest)
    save(output/'development-split.json',dict(version=VERSION,units=split,independent_units=4,
        formal_holdout=False,frame_split=False,evaluation_targets_same_simulated_subject=True))
    save(output/'identity.json',dict(version=VERSION,scope='ZERO_API_STAGED_DEVELOPMENT_ONLY',units=4,slots=20,
        manifest_sha256=sha(output/'run-manifest.csv'),max_parent_concurrency=2,max_total_execution_processes=4,
        source_sha256={str(p.relative_to(ROOT)):sha(p) for pattern in ('src/**/*.py','scripts/run_g6_staged_v3.py') for p in sorted(ROOT.glob(pattern))},
        formal_N=None,formal_protocol_frozen=False,paid_inference_authorized=False))
    for name in ('run-manifest.csv','development-split.json','identity.json'):(output/name).chmod(0o444)
    print(json.dumps(dict(status='PREPARED_ONLY',slots=20,independent_development_units=4,run_manifest_sha256=sha(output/'run-manifest.csv'))))


def execute(output,jobs):
    check_source(output)
    if (output/'run-status.json').exists() or any((output/'runs').glob('*')):
        raise PermissionError('Study execution already exists; no resume, retry or budget reset')
    gate=subprocess.run([sys.executable,'scripts/check_route_acceptance.py','--before','G6'],cwd=ROOT,capture_output=True,text=True)
    (output/'execute-gate.json').write_text(gate.stdout)
    if gate.returncode:raise RuntimeError('G6 prerequisite failed')
    slots=list(csv.DictReader((output/'run-manifest.csv').open()))
    def launch(slot):
        started=time.time();command=[sys.executable,'scripts/run_g6_staged_v3.py','--run-one',str((ROOT/slot['config_path']).resolve())]
        with (output/(slot['slot_id']+'.log')).open('x') as log:
            process=subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,start_new_session=True,
                env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
            try:
                code=process.wait(timeout=int(slot['max_wall_seconds']));status='COMPLETED' if code==0 else 'FAILED'
            except subprocess.TimeoutExpired:
                os.killpg(process.pid,signal.SIGTERM)
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait()
                status='INTERRUPTED_WALL_LIMIT';code=None
        return dict(slot_id=slot['slot_id'],command=command,status=status,exit_code=code,wall_elapsed_s=time.time()-started)
    results=[]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for f in as_completed([pool.submit(launch,s) for s in slots]):
            r=f.result();results.append(r);save(output/'run-status.json',dict(runs=results,planned=20,missing=20-len(results)))
            print(json.dumps(r),flush=True)
    return 0 if all(r['status']=='COMPLETED' for r in results) else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--prepare',type=Path);group.add_argument('--execute-directory',type=Path);group.add_argument('--run-one',type=Path)
    p.add_argument('--jobs',type=int,choices=(1,2),default=2);a=p.parse_args()
    socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    if a.prepare:prepare(a.prepare.resolve());return 0
    return execute(a.execute_directory.resolve(),a.jobs) if a.execute_directory else run_one(a.run_one.resolve())


if __name__=='__main__':raise SystemExit(main())
