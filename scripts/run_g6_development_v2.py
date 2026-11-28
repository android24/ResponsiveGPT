"""G6 v2 finite zero-API development. No cloud or formal execution switch."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.dont_write_bytecode=True


def deny(*a,**k):raise AssertionError('G6 v2 is explicitly zero API')


def save(path,value):
    from responsivegpt.infrastructure.atomic_io import atomic_json
    atomic_json(path,value)


def run_one(path):
    from responsivegpt.application.g6_matched_controls_v2 import MatchedDevelopmentRunnerV2
    from responsivegpt.evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator
    from responsivegpt.evaluation.preference_development import FeasibleTargetEvaluator
    cfg=json.loads(path.read_text());targets=json.loads(Path(cfg['targets_path']).read_text())
    runner=MatchedDevelopmentRunnerV2(cfg['run_root'],cfg['execution'],targets,arm=cfg['arm'])
    try:
        summary=runner.run();rows=[dict(source_frame=frame,**row) for frame,row in runner.store.rows('outcome')]
        user=cfg['execution']['users'][0]
        with runner.session.committer.store.connection() as db:
            state=runner.session.committer.store.load(user,db)
            feedback=[dict(r) for r in db.execute('SELECT feedback_id,status,reason FROM feedback')]
        selected=[];native_biases=[]
        for frame,row in runner.store.rows('after_reactive'):
            decision=row['payload']['decision'];memory=decision.get('pattern_memory')
            if memory and memory['selected'] and decision.get('control_policy_source')!='native_control':
                selected.append(dict(frame=frame,policy_sha256=decision['pattern_policy_sha256'],
                    feedback_id=memory['selected']['feedback_id'],
                    selected_bias=decision['control_proposal']['longitudinal_bias_mps2'],
                    native_bias=decision['native_control_proposal']['longitudinal_bias_mps2']))
        result=dict(unit_id=cfg['unit_id'],arm=cfg['arm'],run_id=runner.owned.run_id,engineering_only=True,
            real_network_calls=0,summary=summary,
            fixed_window_metric=FixedWindowPreferenceEvaluator(targets,initial_gap_m=cfg['execution']['initial']['gap_m']).score_run(user,rows),
            v1_action_error_diagnostic=FeasibleTargetEvaluator(targets).score(user,[r['execution'] for r in rows],required_frames=600),
            final_profile=state.to_dict(),feedback_count=len(feedback),
            feedback_statuses=dict(Counter(r['status'] for r in feedback)),pattern_selections=selected)
        save(Path(cfg['run_root'])/'g6-result.json',result)
        return 0 if summary['technical_complete'] else 1
    finally:runner.close()


def prepare(output,jobs):
    from responsivegpt.application.g6_matched_controls_v2 import ARMS,VERSION
    from responsivegpt.domain.preference_state import content_hash
    output.mkdir(parents=True,exist_ok=False)
    gate=subprocess.run([sys.executable,'scripts/check_route_acceptance.py','--before','G6'],cwd=ROOT,capture_output=True,text=True)
    (output/'dependency-gate.json').write_text(gate.stdout)
    if gate.returncode:raise RuntimeError('G6 dependency failed; no execution')
    units=[('dev-01',(15.3,18.2,41.7),(2.7,1.,23.)),('dev-02',(18.4,20.3,56.2),(1.4,2.4,25.)),
           ('dev-03',(20.2,17.4,66.1),(3.1,.8,16.)),('dev-04',(12.3,15.1,33.4),(2.2,1.8,18.))]
    manifest=[];configs=[]
    for unit,initial,target in units:
        user='controlled-'+unit;tp=output/'evaluation-inputs'/(unit+'.json');tp.parent.mkdir(exist_ok=True)
        save(tp,{user:dict(zip(('following_margin_s','comfort_jerk_mps3','progress_speed_mps'),target))});tp.chmod(0o444)
        for arm in ARMS:
            slot=unit+'__'+arm;path=output/'configs'/(slot+'.json');path.parent.mkdir(exist_ok=True)
            execution=dict(max_frames=600,users=[user],programs=['constant','brake_recover'],
                initial=dict(zip(('ego_speed_mps','lead_speed_mps','gap_m','previous_accel_mps2'),(*initial,0.))),
                update_rule='risk_conditioned' if arm=='full' else 'transparent',
                reasoning_mode='structured' if arm=='full' else 'direct',feedback_program='P1',
                run_limits=dict(max_attempts=800,max_tokens=2000000,stop_on_unresolved=True))
            cfg=dict(version=VERSION,slot_id=slot,unit_id=unit,arm=arm,execution=execution,
                targets_path=str(tp.resolve()),run_root=str((output/'runs'/slot).resolve()))
            save(path,cfg);path.chmod(0o444);configs.append(path)
            manifest.append(dict(slot_id=slot,unit_id=unit,arm=arm,config_path=str(path.relative_to(ROOT)),
                config_sha256=content_hash(cfg),raw_path=str((output/'runs'/slot).relative_to(ROOT)),
                max_frames=600,max_feedback_opportunities=8,max_attempts=800,max_tokens=2000000,max_wall_seconds=900,
                status='PLANNED_ZERO_API'))
    with (output/'run-manifest.csv').open('x',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(manifest[0]));writer.writeheader();writer.writerows(manifest)
    save(output/'identity.json',dict(version=VERSION,scope='ZERO_API_ENGINEERING_ONLY',units=4,slots=20,
        same_exposed_units_as_v1=True,max_parent_concurrency=jobs,max_process_concurrency=jobs*2,
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for pattern in ('src/**/*.py','scripts/run_g6_development_v2.py') for p in sorted(ROOT.glob(pattern))},
        manifest_sha256=hashlib.sha256((output/'run-manifest.csv').read_bytes()).hexdigest(),
        formal_holdout_generated=False,paid_inference_authorized=False))
    (output/'identity.json').chmod(0o444)
    def launch(path):
        started=time.time();command=[sys.executable,'scripts/run_g6_development_v2.py','--run-one',str(path)]
        with (output/(path.stem+'.log')).open('x') as handle:
            try:
                r=subprocess.run(command,cwd=ROOT,stdout=handle,stderr=subprocess.STDOUT,timeout=900,
                    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
                status,code=('COMPLETED' if r.returncode==0 else 'FAILED'),r.returncode
            except subprocess.TimeoutExpired:status,code='INTERRUPTED_WALL_LIMIT',None
        return dict(slot_id=path.stem,command=command,status=status,exit_code=code,wall_elapsed_s=time.time()-started)
    results=[]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for f in as_completed([pool.submit(launch,p) for p in configs]):
            r=f.result();results.append(r);save(output/'run-status.json',dict(runs=results,planned=20,missing=20-len(results)))
            print(json.dumps(r),flush=True)
    return 0 if all(r['status']=='COMPLETED' for r in results) else 1


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output-dir',type=Path);p.add_argument('--run-one',type=Path)
    p.add_argument('--jobs',type=int,choices=(1,2),default=2);a=p.parse_args()
    socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    if bool(a.output_dir)==bool(a.run_one):p.error('One new output directory or prepared run config required')
    return run_one(a.run_one.resolve()) if a.run_one else prepare(a.output_dir.resolve(),a.jobs)


if __name__=='__main__':raise SystemExit(main())
